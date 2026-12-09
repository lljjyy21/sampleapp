"""Integration checks with generated identities in an isolated database.

Run python -m server.test_backend. For PostgreSQL, supply a dedicated empty test
database URL in ZFXX_TEST_DATABASE_URL. Each run owns a unique temporary schema.
"""
import concurrent.futures
import io
import ipaddress
import json
import os
import secrets
import ssl
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from docx import Document
from fastapi.testclient import TestClient
import pyotp
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.engine import make_url

tmp=tempfile.TemporaryDirectory()
os.environ.update(ZFXX_ENV="local",ZFXX_DATA_DIR=tmp.name,ZFXX_MASTER_KEY=Fernet.generate_key().decode(),
                  ZFXX_WECHAT_APPID="isolated-app",ZFXX_WECHAT_SECRET=secrets.token_urlsafe(32),
                  ZFXX_PROVIDER_NAME="isolated-fixture",ZFXX_PROVIDER_URL="https://test.invalid/v1")
test_db=os.getenv("ZFXX_TEST_DATABASE_URL")
schema="zfxx_test_"+secrets.token_hex(8)
if test_db:
    pg=create_engine(test_db)
    with pg.begin() as c:
        c.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    os.environ["ZFXX_DATABASE_URL"]=make_url(test_db).update_query_dict(
        {"options":"-csearch_path="+schema}).render_as_string(hide_password=False)
else:
    os.environ.pop("ZFXX_DATABASE_URL",None)

from . import auth, db as d
from .app import app

class BackendIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=TestClient(app)
        cls.client.__enter__()
        cls.version=cls.client.get("/api/agreement").json()["version"]

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None,None,None)
        d.engine.dispose()
        if test_db:
            with pg.begin() as c:
                c.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
            pg.dispose()
        tmp.cleanup()

    def roster(self, role="member", permissions="",representative=False):
        member_id=d.uid()
        phone="139"+str(secrets.randbelow(10**8)).zfill(8)
        seed=pyotp.random_base32()
        with d.transaction() as c:
            c.execute(d.members.insert().values(id=member_id,phone=phone,name="隔离测试成员",role=role,
                permissions=permissions,active=True,qualified=False,points=0,agreement_version="",
                agreement_hash="",cycle_start=0,cycle_end=0,renewal_ready=False,representative=representative,
                organization="测试组织" if representative else "",mfa=d.cipher.encrypt(seed.encode()),totp_step=-1))
        return member_id,dict(phone=phone,code=d.uid(),phoneCode=d.uid(),agreementVersion=self.version,accepted=True,
                             totp=pyotp.TOTP(seed).now())

    def login(self,*args,**kwargs):
        mid,body=self.roster(*args,**kwargs)
        with patch("server.auth.wechat",return_value=(body["phone"],"fixture-"+mid)):
            r=self.client.post("/api/auth/wechat",json=body)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["user"]["points"],100)
        return mid,{"Authorization":"Bearer "+r.json()["token"]}

    def post(self,path,headers,body=None,status=200):
        r=self.client.post("/api/"+path,headers=headers,json=body or {})
        self.assertEqual(r.status_code,status,r.text)
        return r.json()

    def test_01_enrollment(self):
        mid,b=self.roster()
        self.post("auth/login",{},b,410)
        self.post("auth/wechat",{},dict(b,accepted=False),403)
        self.post("auth/wechat",{},dict(b,agreementVersion="stale"),409)
        with patch("server.auth.wechat",return_value=(None,mid)):
            self.post("auth/wechat",{},dict(b,phoneCode=""),428)
        with patch("server.auth.wechat",return_value=("13800000000",mid)):
            self.post("auth/wechat",{},b,403)
        with patch("server.auth.wechat",return_value=(b["phone"],mid)):
            def attempt(_):
                return self.client.post("/api/auth/wechat",json=b).status_code
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual(sorted(pool.map(attempt,range(4))),[200,403,403,403])
        with d.engine.connect() as c:
            self.assertEqual(d.current_member(c,mid).points,100)
            self.assertEqual(c.scalar(select(func.count()).select_from(d.ledger).where(d.ledger.c.member_id==mid)),1)
        with patch("server.auth.wechat",return_value=(None,mid)):
            self.assertEqual(self.post("auth/wechat",{},dict(b,code=d.uid(),phoneCode=""))["user"]["points"],100)

    def test_16_no_self_dealing_search_and_submission_limits(self):
        first,adm=self.login("admin","review qualify grant")
        second,other=self.login("admin","review qualify grant")
        reader,h=self.login()
        word="仅正文可见的暗号"+d.uid()[:8]
        def entry(title,body):
            return dict(title=title,summary="公开摘要",type="资料",content=body,consent=True)
        own=self.post("assets",adm,entry("审核员本人投稿","审核员本人的正文"+d.uid()))["id"]
        self.post(f"admin/assets/{own}/review",adm,{"approve":True},403)
        self.post(f"admin/assets/{own}/review",adm,{"approve":False,"reason":"本人退回"},403)
        self.post(f"admin/assets/{own}/review",other,{"approve":True})
        self.post(f"admin/members/{first}/qualify",adm,{"qualified":True},403)
        self.post(f"admin/members/{first}/qualify",other,{"qualified":True})
        self.post("admin/grants",adm,dict(memberId=first,amount=5,reason="本人申请"),403)
        grant=self.post("admin/grants",adm,dict(memberId=second,amount=5,reason="同事申请"))["id"]
        self.post(f"admin/grants/{grant}/approve",other,None,403)
        with d.engine.connect() as c:
            self.assertEqual(d.current_member(c,second).points,100)
        # Locked body text is not a search oracle; title, summary and unlocked text still match.
        mine=self.post("assets",h,entry("读者入门贡献","读者正文"+d.uid()))["id"]
        self.post(f"admin/assets/{mine}/review",adm,{"approve":True})
        self.post(f"admin/members/{reader}/qualify",adm,{"qualified":True})
        locked=self.post("assets",adm,entry("带暗号的资料",word+"，后面是付费正文。"))["id"]
        self.post(f"admin/assets/{locked}/review",other,{"approve":True})
        def found(q):
            return [x["id"] for x in self.client.get("/api/assets",params={"q":q},headers=h).json()["items"]]
        self.assertEqual(found(word),[])
        self.assertEqual(found("带暗号的资料"),[locked])
        self.post(f"assets/{locked}/unlock",h,{"confirmed":True})
        self.assertEqual(found(word),[locked])
        _,busy=self.login()
        with patch("server.library.PENDING_LIMIT",2):
            for index in range(2):
                self.post("assets",busy,entry(f"待审{index}","待审正文"+d.uid()))
            self.post("assets",busy,entry("超出上限","待审正文"+d.uid()),429)

    def test_17_chief_administrator_and_deputies(self):
        chief_id,body=self.roster("admin","review")
        with patch.dict(os.environ,{"ZFXX_SUPER_ADMIN_PHONE":"+86 "+body["phone"]}):
            with d.transaction() as c:
                auth.sync_chief(c)
            with patch("server.auth.wechat",return_value=(body["phone"],"fixture-"+chief_id)):
                session=self.post("auth/wechat",{},body)
            chief={"Authorization":"Bearer "+session["token"]}
            self.assertTrue(session["user"]["chief"])
            self.assertEqual(sorted(session["user"]["permissions"]),["grant","model","qualify","review"])
            other_id,other=self.login("admin","review qualify grant model")
            self.assertFalse(self.client.get("/api/me",headers=other).json()["chief"])
            self.assertEqual(self.client.get("/api/admin/deputies",headers=other).status_code,403)
            target,member_headers=self.login()
            self.post("admin/deputies",other,dict(memberId=target,permissions=["review"]),403)
            self.post("admin/deputies",chief,dict(memberId=target,permissions=[]),422)
            self.post("admin/deputies",chief,dict(memberId=target,permissions=["review","owner"]),422)
            self.post("admin/deputies",chief,dict(memberId=chief_id,permissions=["review"]),409)
            made=self.post("admin/deputies",chief,dict(memberId=target,permissions=["review","qualify"]))
            self.assertEqual(made["permissions"],["qualify","review"])
            seed=made["enrollment"]["secret"]
            self.assertIn(seed,made["enrollment"]["uri"])
            # The appointment ends the member's old session; the next login needs the new authenticator.
            self.assertEqual(self.client.get("/api/me",headers=member_headers).status_code,401)
            with d.engine.connect() as c:
                phone=d.current_member(c,target).phone
            login=dict(body,phone=phone,code=d.uid(),phoneCode=d.uid())
            with patch("server.auth.wechat",return_value=(phone,"fixture-"+target)):
                self.post("auth/wechat",{},dict(login,totp="000000"),403)
                deputy={"Authorization":"Bearer "+self.post("auth/wechat",{},dict(login,code=d.uid(),totp=pyotp.TOTP(seed).now()))["token"]}
            self.assertEqual(self.client.get("/api/admin/pending",headers=deputy).status_code,200)
            self.assertEqual(self.client.get("/api/admin/grants",headers=deputy).status_code,403)
            changed=self.post("admin/deputies",chief,dict(memberId=target,permissions=["grant"]))
            self.assertIsNone(changed["enrollment"])
            listed={x["id"]:x for x in self.client.get("/api/admin/deputies",headers=chief).json()["items"]}
            self.assertTrue(listed[chief_id]["chief"])
            self.assertEqual(listed[target]["permissions"],["grant"])
            self.assertNotIn("phone",listed[target])
            # The chief alone may handle the chief's own submission, qualification and grant.
            own=self.post("assets",chief,dict(title="总管理员投稿",summary="摘要",type="资料",content="总管理员正文"+d.uid(),consent=True))["id"]
            self.post(f"admin/assets/{own}/review",chief,{"approve":True})
            self.post(f"admin/members/{chief_id}/qualify",chief,{"qualified":True})
            grant=self.post("admin/grants",chief,dict(memberId=chief_id,amount=7,reason="总管理员发分"))["id"]
            before=self.client.get("/api/me",headers=chief).json()["points"]
            self.post(f"admin/grants/{grant}/approve",chief)
            self.assertEqual(self.client.get("/api/me",headers=chief).json()["points"],before+7)
            self.post(f"admin/deputies/{chief_id}/revoke",chief,None,409)
            self.post(f"admin/deputies/{target}/revoke",chief)
            with d.engine.connect() as c:
                gone=d.current_member(c,target)
                self.assertEqual((gone.role,gone.permissions,gone.mfa),("member","",b""))
            actions={x["action"] for x in self.client.get("/api/admin/audit",headers=chief).json()["items"]}
            self.assertTrue({"appoint-deputy","revoke-deputy"}<=actions)
        # Without the setting nobody is chief, even an administrator holding every permission.
        self.assertFalse(self.client.get("/api/me",headers=other).json()["chief"])
        self.assertEqual(self.client.get("/api/admin/deputies",headers=other).status_code,403)

    def test_02_admin_mfa_cookie(self):
        mid,b=self.roster("reviewer","review")
        with d.engine.connect() as c:
            seed=d.cipher.decrypt(d.current_member(c,mid).mfa).decode()
        with patch("server.auth.wechat",return_value=(b["phone"],mid)):
            self.post("auth/wechat",{},dict(b,totp="bad"),403)
            first=self.post("auth/wechat",{},dict(b,totp=pyotp.TOTP(seed).at((d.now()//30-1)*30)))
        mh={"Authorization":"Bearer "+first["token"]}
        consent={"accepted":True,"agreementVersion":self.version}
        prefix="/api/auth/wechat/"
        with TestClient(app,base_url="http://testserver") as web:
            h={"X-ZFXX-Client":"web","Origin":"http://testserver"}
            r=web.post(prefix+"request",json=consent,headers=h)
            self.assertEqual(r.status_code,200,r.text)
            self.assertIn("HttpOnly",r.headers["set-cookie"])
            req=r.json()
            self.assertNotIn("browserProof",req)
            self.assertGreaterEqual(len(req["requestToken"]),43)
            payload={"requestToken":req["requestToken"]}
            self.assertEqual(web.post(prefix+"complete",headers=h,json=payload).json(),{"pending":True})
            display={"displayCode":req["displayCode"]}
            self.post("auth/wechat/approve",mh,dict(display,confirmed=True),409)
            info=self.post("auth/wechat/inspect",mh,display)
            self.assertTrue(info["requiresTotp"])
            self.post("auth/wechat/approve",mh,dict(display,confirmed=True,totp="bad"),403)
            self.post("auth/wechat/approve",mh,dict(display,confirmed=True,totp=pyotp.TOTP(seed).now()))
            self.post("auth/wechat/approve",mh,dict(display,confirmed=True),409)
            self.assertEqual(self.client.post(prefix+"complete",headers=h,json=payload).status_code,403)
            self.assertEqual(web.post(prefix+"complete",headers=dict(h,Origin="https://other.invalid"),json=payload).status_code,403)
            r=web.post(prefix+"complete",headers=h,json=payload)
            self.assertEqual(r.status_code,200,r.text)
            self.assertNotIn("token",r.json())
            self.assertIn("HttpOnly",r.headers["set-cookie"])
            self.assertEqual(web.get("/api/me").status_code,200)
            self.assertEqual(web.get("/api/admin/model").status_code,403)
            self.assertNotEqual(web.post(prefix+"complete",headers=h,json=payload).status_code,200)
            self.assertEqual(web.post("/api/auth/logout",headers={"Origin":"https://other.invalid"}).status_code,403)
            self.assertEqual(web.post("/api/auth/logout",headers=h).status_code,200)
            self.assertEqual(web.get("/api/me").status_code,401)

    def test_03_contribution_billing_permissions(self):
        owner,h=self.login()
        outsider,out=self.login()
        admin,adm=self.login("admin","review qualify grant model")
        other,second=self.login("admin","grant")
        q=dict(question="验收标准是什么？",requestId=d.uid(),confirmed=True)
        self.post("ask",h,q,403)
        submit=dict(title="设备验收",summary="隔离摘要",type="技术",content="设备验收标准采用三次实测结果。",consent=True,
                    contact="测试对接",audience="selected",memberIds=[owner])
        a=self.post("assets",h,submit)["id"]
        self.assertFalse(self.client.get("/api/assets",headers=out).json()["items"])
        self.post("admin/assets/"+a+"/review",adm,{"approve":True})
        self.assertFalse(self.client.get("/api/me",headers=h).json()["qualified"])
        self.post(f"admin/members/{owner}/qualify",adm,{"qualified":True})
        duplicate=self.post("assets",h,submit)["id"]
        self.post("admin/assets/"+duplicate+"/review",adm,{"approve":True})
        self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],130)
        self.assertEqual(self.client.get("/api/assets/"+a+"/pages/1",headers=h).status_code,403)
        self.post("assets/"+a+"/unlock",h,{"confirmed":False},422)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            charges=list(pool.map(lambda _:self.post("assets/"+a+"/unlock",h,{"confirmed":True})["charged"],range(3)))
        self.assertEqual(sorted(charges),[0,0,2])
        r=self.client.get("/api/assets/"+a+"/pages/1",headers=h)
        self.assertEqual(r.status_code,200,r.text if not r.is_success else "")
        self.assertEqual(r.content[:8],b"\x89PNG\r\n\x1a\n")
        self.assertEqual(self.client.get("/api/assets/"+a+"/contact",headers=h).json()["charged"],0)
        self.assertFalse(self.client.get("/api/assets",headers=out).json()["items"])
        self.post("admin/model/test",out,{"model":"abc","key":"x"},403)
        secret=secrets.token_urlsafe(32)
        with patch("server.content.chat",return_value="OK"):
            t=self.post("admin/model/test",adm,dict(model="fixture",key=secret,version=0))["ticket"]
            t2=self.post("admin/model/test",adm,dict(model="other",key=secret,version=0))["ticket"]
            self.post("admin/model",adm,dict(ticket=t))
            self.post("admin/model",adm,dict(ticket=t2),409)
            t3=self.post("admin/model/test",adm,dict(model="fixture-v2",version=1))["ticket"]
            self.post("admin/model",adm,dict(ticket=t3))
        with patch("server.content.chat",side_effect=ValueError(secret)):
            r=self.post("admin/model/test",adm,dict(model="broken",key=secret),502)
            self.assertNotIn(secret,json.dumps(r))
        self.assertEqual(self.client.get("/api/admin/model",headers=adm).json()["version"],2)
        self.assertNotIn(secret,self.client.get("/api/admin/model",headers=adm).text)
        self.assertEqual(self.post("ask",h,dict(q,question="香蕉品种",requestId=d.uid()))["charged"],0)
        with patch("server.content.chat",return_value='{"quotes":[]}'):
            self.assertEqual(self.post("ask",h,dict(q,requestId=d.uid()))["charged"],0)
        with patch("server.content.chat",side_effect=ValueError()):
            self.post("ask",h,q,502)
        reply=json.dumps(dict(quotes=[dict(id=a,quote="三次实测结果")]))
        with patch("server.content.chat",side_effect=lambda *args: '{"supported":[0]}' if "复核员" in args[-1][0]["content"] else reply):
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                results=list(pool.map(lambda _:self.post("ask",h,q),range(3)))
            self.assertTrue(all(r["sources"][0]["id"]==a for r in results))
        self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],125)
        grant=dict(memberId=owner,amount=8,reason="试点复核",requestId=d.uid())
        g=self.post("admin/grants",adm,grant)["id"]
        self.assertEqual(self.post("admin/grants",adm,grant)["id"],g)
        self.post("admin/grants",adm,dict(grant,amount=9),409)
        self.post("admin/grants/"+g+"/approve",adm,{},403)
        self.post("admin/grants/"+g+"/approve",second)
        self.post("admin/grants/"+g+"/approve",second)
        self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],133)
        self.post("assets/"+a+"/withdraw",h)
        self.assertFalse(self.post("ask",h,q)["sources"])
        self.assertEqual(self.client.get("/api/assets/"+a+"/pages/1",headers=h).status_code,403)
        with d.engine.connect() as c:
            self.assertNotIn(secret,str(list(c.execute(select(d.audit)))))
            self.assertNotIn(secret.encode(),c.scalar(select(d.model.c.secret)))

    def test_04_enterprise(self):
        mid,h=self.login()
        rep,rh=self.login(representative=True)
        _,adm=self.login("reviewer","review")
        b=dict(title="企业成果",summary="企业摘要",type="经验",content="共同指定的联合设计说明",consent=True,
            enterprise=True,representativeId=rep,designatedIds=[mid,rep],source="企业原件")
        a=self.post("assets",h,b)["id"]
        self.post(f"admin/assets/{a}/review",adm,{"approve":True},409)
        self.post(f"assets/{a}/confirm",h,{"confirmed":True},403)
        self.post(f"assets/{a}/confirm",rh,{"confirmed":True})
        self.post(f"admin/assets/{a}/review",adm,{"approve":True})
        self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],110)
        self.assertEqual(self.client.get("/api/me",headers=rh).json()["points"],100)

    def test_05_wechat_devices_and_renewal(self):
        mid,b=self.roster()
        with patch("server.auth.wechat",return_value=(b["phone"],mid)):
            first=self.post("auth/wechat",{},b)
        h={"Authorization":"Bearer "+first["token"]}
        self.assertEqual(first["user"]["id"],mid)
        with patch("server.auth.wechat",return_value=(b["phone"],"another-open-id")):
            self.post("auth/wechat",{},dict(b,code=d.uid()),403)
        with patch.dict(os.environ,{"ZFXX_MAX_SESSIONS":"2"}),patch("server.auth.wechat",return_value=(None,mid)):
            def relogin():
                return self.post("auth/wechat",{},dict(b,code=d.uid(),phoneCode=""))
            h2={"Authorization":"Bearer "+relogin()["token"]}
            sessions=self.client.get("/api/sessions",headers=h2).json()["items"]
            self.assertEqual(len(sessions),2)
            old=next(i for i in sessions if not i["current"])
            self.post("sessions/"+old["id"]+"/revoke",h2)
            self.assertEqual(self.client.get("/api/me",headers=h).status_code,401)
            with d.transaction() as c:
                c.execute(update(d.members).where(d.members.c.id==mid).values(
                    qualified=True,cycle_start=d.now()-100000000,cycle_end=d.now()-5))
            self.assertFalse(self.client.get("/api/me",headers=h2).json()["qualified"])
            self.post("ask",h2,dict(question="查询",requestId=d.uid(),confirmed=True),403)
            self.assertFalse(self.client.get("/api/assets",headers=h2).json()["items"])
            with d.transaction() as c:
                c.execute(update(d.members).where(d.members.c.id==mid).values(renewal_ready=True))
            renewed=relogin()["user"]
            self.assertEqual(renewed["points"],100)
            self.assertGreater(renewed["cycleEndsAt"],d.now())
            self.assertFalse(renewed["qualified"])
            third=relogin()
            final=self.client.get("/api/sessions",headers={"Authorization":"Bearer "+third["token"]}).json()["items"]
            self.assertEqual(len(final),2)
        with d.engine.connect() as c:
            self.assertEqual(c.scalar(select(func.count()).select_from(d.consents).where(d.consents.c.member_id==mid)),2)

    def test_06_upload_review_and_expiry(self):
        mid,h=self.login()
        _,adm=self.login("admin","review qualify")
        file=io.BytesIO()
        doc=Document()
        doc.add_paragraph("隔离测试资料的地基检测说明。")
        doc.save(file)
        payload=dict(title="地基检测",summary="地基摘要",type="资料",consent="true",filename="原始文件.docx",content="补充样本说明")
        def upload():
            return self.client.post("/api/assets/upload",headers=h,data=payload,files={
                "file":("opaque-path",file.getvalue(),"application/octet-stream")})
        r=upload()
        self.assertEqual(r.status_code,200,r.text)
        aid=r.json()["id"]
        with d.engine.connect() as c:
            text=c.scalar(select(d.assets.c.content).where(d.assets.c.id==aid))
            self.assertIn("补充样本说明",text)
            self.assertIn("地基检测说明",text)
        self.assertEqual(self.client.get(f"/api/admin/assets/{aid}/pages/1",headers=adm).status_code,200)
        self.post(f"admin/assets/{aid}/review",adm,{"approve":True})
        self.post(f"admin/members/{mid}/qualify",adm,{"qualified":True})
        self.post(f"assets/{aid}/unlock",h,{"confirmed":True})
        payload["content"]="新的补充摘要"
        dup=upload().json()["id"]
        self.post(f"admin/assets/{dup}/review",adm,{"approve":True})
        self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],108)
        with d.transaction() as c:
            c.execute(update(d.assets).where(d.assets.c.id==aid).values(expires=d.now()-1))
        self.assertEqual(self.client.get(f"/api/assets/{aid}/pages/1",headers=h).status_code,403)

    def test_07_grounded_claims(self):
        from .gateway import answer_with_evidence
        docs=[dict(id="s",title="指引",text="在室内测试时，合格标准是三次通过。",revision=1,segment=2)]
        claims=dict(claims=[dict(id="s",claim="需通过三次测试。",condition="室内测试",
                     quote=docs[0]["text"]),dict(id="missing",claim="杜撰",condition="",quote="杜撰引文")])
        with patch("server.content.chat",side_effect=[json.dumps(claims),json.dumps(dict(supported=[0,4]))]):
            answer,sources=answer_with_evidence(("https://fixture.invalid","key","test"),"合格条件？",docs)
            self.assertIn("需通过三次测试",answer)
            self.assertIn("室内测试",answer)
            self.assertNotIn("杜撰",answer)
            self.assertEqual(sources[0]["segment"],2)
        with patch("server.content.chat",side_effect=[json.dumps(claims),'{"supported":[]}']):
            self.assertIsNone(answer_with_evidence(("x","y","z"),"合格条件？",docs))

    def test_08_roster_and_receipts(self):
        _,h=self.login()
        _,admin=self.login("admin","qualify")
        _,reviewer=self.login("reviewer","review")
        data=dict(name="协会新成员",phone="137"+str(secrets.randbelow(10**8)).zfill(8),
                  organization="协会已确认企业",approvalRef="测试批准编号")
        self.post("admin/members",h,data,403)
        self.post("admin/members",reviewer,data,403)
        self.post("admin/members",admin,dict(data,role="admin"),422)
        new=self.post("admin/members",admin,data)
        self.assertEqual(list(new),["id"])
        self.post("admin/members",admin,data,409)
        with d.engine.connect() as c:
            m=d.current_member(c,new["id"])
            self.assertEqual((m.qualified,m.points,m.permissions,m.role,m.agreement_hash),
                             (False,0,"","member",""))
            self.assertEqual(c.scalar(select(d.audit.c.detail).where(d.audit.c.subject==m.id)),data["approvalRef"])
        signed=self.client.get("/api/agreements/mine",headers=h)
        self.assertEqual(signed.status_code,200)
        history=signed.json()["items"]
        self.assertEqual(len(history),1)
        self.assertEqual(history[0]["version"],self.version)
        self.assertEqual(history[0]["agreementHash"],auth.sha(history[0]["text"]))
        self.assertEqual(history[0]["privacyHash"],auth.sha(history[0]["privacy"]))

    def test_09_real_tls_gateway_rotation(self):
        from .gateway import completion,settings
        from cryptography.x509.oid import NameOID
        _,admin=self.login("admin","model")
        old_key,new_key=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
        records=[]
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*_):
                pass
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                supplied=self.headers.get("Authorization","")
                key_version=1 if supplied=="Bearer "+old_key else 2 if supplied=="Bearer "+new_key else 0
                records.append((self.path,payload["model"],key_version))
                if not key_version:
                    self.send_response(401)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.end_headers()
                self.wfile.write(b'{"choices":[{"message":{"content":"OK"}}]}')
        tls_key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Isolated ZFXX test")])
        moment=datetime.now(timezone.utc)
        cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(tls_key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(moment-timedelta(minutes=5))
              .not_valid_after(moment+timedelta(days=1)).add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
              .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),False)
              .sign(tls_key,hashes.SHA256()))
        with tempfile.TemporaryDirectory() as files,ThreadingHTTPServer(("127.0.0.1",0),Provider) as server:
            certfile,keyfile=Path(files,"certificate.pem"),Path(files,"private.pem")
            certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
            keyfile.write_bytes(tls_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                                      serialization.NoEncryption()))
            context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certfile,keyfile)
            server.socket=context.wrap_socket(server.socket,server_side=True)
            worker=threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            try:
                base=f"https://127.0.0.1:{server.server_port}/v1"
                with patch.dict(os.environ,{"ZFXX_PROVIDER_URL":base,"ZFXX_PROVIDER_NAME":"TLS fixture",
                    "SSL_CERT_FILE":str(certfile),"NO_PROXY":"127.0.0.1","no_proxy":"127.0.0.1"}):
                    for name,key in [("fixture-first",old_key),("fixture-rotated",new_key),("fixture-final","")]:
                        ticket=self.post("admin/model/test",admin,dict(model=name,key=key))["ticket"]
                        self.post("admin/model",admin,dict(ticket=ticket))
                    self.post("admin/model/test",admin,dict(model="invalid",key=secrets.token_urlsafe(24)),502)
                    with d.engine.connect() as c:
                        cfg=settings(c)
                        encrypted=c.scalar(select(d.model.c.secret))
                    self.assertNotIn(new_key.encode(),encrypted)
                    self.assertEqual(completion(*cfg,[dict(role="user",content="验收")]),"OK")
                    self.assertEqual([r[1:] for r in records],[
                        ("fixture-first",1),("fixture-rotated",2),("fixture-final",2),("invalid",0),("fixture-final",2)])
                    self.assertTrue(all(r[0]=="/v1/chat/completions" for r in records))
            finally:
                server.shutdown()
                worker.join()

    def test_10_native_requests_cancellation_revocation_and_replay(self):
        mid,mh=self.login()
        nh={"X-ZFXX-Client":"ios"}
        prefix="auth/wechat/"
        consent={"accepted":True,"agreementVersion":self.version}
        def start():
            req=self.post(prefix+"request",nh,consent)
            return req,{"requestToken":req["requestToken"],"proof":req["browserProof"]},{"displayCode":req["displayCode"]}
        def approve(display):
            self.post(prefix+"inspect",mh,display)
            self.post(prefix+"approve",mh,dict(display,confirmed=True))
        req,p,display=start()
        self.post(prefix+"complete",nh,dict(p,proof=secrets.token_urlsafe(40)),403)
        self.assertEqual(self.post(prefix+"complete",nh,p),{"pending":True})
        self.post(prefix+"approve",mh,dict(display,confirmed=False),403)
        self.post(prefix+"cancel",nh,p)
        self.post(prefix+"inspect",mh,display,410)
        self.post(prefix+"complete",nh,p,410)
        req,p,display=start()
        approve(display)
        self.post(prefix+"cancel",nh,p)
        self.post(prefix+"complete",nh,p,410)
        req,p,display=start()
        approve(display)
        def redeem(_):
            return self.client.post("/api/"+prefix+"complete",json=p,headers=nh)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            results=list(pool.map(redeem,range(3)))
        self.assertEqual(sorted(r.status_code for r in results),[200,410,410])
        new=next(r.json() for r in results if r.status_code==200)
        self.assertEqual((new["user"]["id"],new["user"]["points"]),(mid,100))
        access={"Authorization":"Bearer "+new["token"]}
        req,p,display=start()
        self.post(prefix+"inspect",access,display,403)
        approve(display)
        with d.transaction() as c:
            c.execute(update(d.transfers).where(d.transfers.c.id==auth.sha(p["requestToken"])).values(expires=d.now()-1))
        self.post(prefix+"complete",nh,p,410)
        req,p,display=start()
        approve(display)
        self.post("auth/logout",mh)
        self.post(prefix+"complete",nh,p,403)
        with d.engine.connect() as c:
            stored=str(list(c.execute(select(d.transfers))))+str(list(c.execute(select(d.audit))))
            for secret in (req["requestToken"],req["displayCode"],req["browserProof"],new["token"]):
                self.assertNotIn(secret,stored)
        with patch.dict(os.environ,{"ZFXX_WECHAT_APPID":"another-app"}):
            self.assertEqual(self.client.get("/api/me",headers=access).status_code,401)

    def test_11_legacy_sessions_and_binding_migration(self):
        mid,b=self.roster()
        old="legacy-"+mid
        legacy_token=secrets.token_urlsafe(40)
        doc=auth.agreement()
        with d.transaction() as c:
            c.execute(update(d.members).where(d.members.c.id==mid).values(openid=old,cycle_start=d.now()-60,
                cycle_end=d.three_years(d.now()),points=83,agreement_version=doc["version"],agreement_hash=doc["hash"]))
            c.execute(d.sessions.insert().values(id=auth.sha(legacy_token),member_id=mid,expires=d.now()+300,
                                                 mfa=False,agreement_hash=doc["hash"]))
        legacy={"Authorization":"Bearer "+legacy_token}
        self.assertEqual(self.client.get("/api/me",headers=legacy).status_code,401)
        with patch("server.auth.wechat",return_value=(b["phone"],old)):
            with patch.dict(os.environ,{"ZFXX_LEGACY_WECHAT_APPID":"wrong-app"}):
                self.post("auth/wechat",{},b,403)
            with patch.dict(os.environ,{"ZFXX_LEGACY_WECHAT_APPID":os.environ["ZFXX_WECHAT_APPID"]}):
                first=self.post("auth/wechat",{},dict(b,code=d.uid()))
        self.assertEqual(first["user"]["points"],83)
        self.assertEqual(self.client.get("/api/me",headers=legacy).status_code,401)
        self.assertEqual(self.client.get("/api/me",headers={"Authorization":"Bearer "+first["token"]}).status_code,200)
        self.post("auth/login",{},b,410)

    def test_12_wechat_provider_response_validation(self):
        mid,b=self.roster()
        appid=os.environ["ZFXX_WECHAT_APPID"]
        def exchange(watermark):
            def call(path,params=None,payload=None):
                if path=="/sns/jscode2session":
                    self.assertEqual(params["appid"],appid)
                    self.assertEqual(params["js_code"],b["code"])
                    return {"openid":mid}
                if path=="/cgi-bin/stable_token":
                    self.assertEqual(payload["appid"],appid)
                    return {"access_token":"ephemeral-fixture","expires_in":7200}
                self.assertEqual(path,"/wxa/business/getuserphonenumber")
                self.assertEqual(payload,{"code":b["phoneCode"]})
                return {"errcode":0,"phone_info":{"countryCode":"86","purePhoneNumber":b["phone"],
                                                 "watermark":{"appid":watermark}}}
            return call
        with patch.dict(auth._access_cache,{"value":"","expires":0,"appid":""}):
            with patch("server.auth._wechat_call",side_effect=exchange("other-app")):
                self.post("auth/wechat",{},b,403)
            with patch("server.auth._wechat_call",side_effect=exchange(appid)):
                first=self.post("auth/wechat",{},b)
                self.assertEqual(first["user"]["id"],mid)
            with patch("server.auth._wechat_call",return_value={"openid":mid}) as calls:
                r=self.post("auth/wechat",{},dict(b,code=d.uid(),phoneCode=""))
                self.assertEqual(calls.call_count,1)
                self.assertEqual(r["user"]["points"],100)
        with patch("server.auth._wechat_call",return_value={"errcode":40029}):
            self.post("auth/wechat",{},dict(b,code=d.uid()),403)

    def test_13_returned_text_and_concurrent_resubmission(self):
        mid,h=self.login()
        _,other=self.login()
        _,admin=self.login("reviewer","review")
        original=dict(title="返修经验",summary="原摘要",type="经验",content="尺码表核对示例",source="来源甲",rightsHolder="权利人甲",consent=True)
        aid=self.post("assets",h,original)["id"]
        review=f"admin/assets/{aid}/review"
        revise=f"assets/{aid}/resubmit"
        edit=f"/api/assets/{aid}/edit"
        self.post(review,admin,{"approve":False,"reason":"  "},422)
        self.assertEqual(self.client.get(edit,headers=h).status_code,409)
        self.post(review,admin,{"approve":False,"reason":"请补充表格适用的服装品类。"})
        mine=self.client.get("/api/assets/mine",headers=h).json()["items"][0]
        self.assertIn("适用",mine["reviewReason"])
        draft=self.client.get(edit,headers=h).json()
        self.assertEqual((draft["content"],draft["rightsHolder"],draft["revision"]),("尺码表核对示例","权利人甲",1))
        self.assertEqual(self.client.get(edit,headers=other).status_code,403)
        self.assertEqual(self.client.get(edit,headers=admin).status_code,403)
        self.post(revise,other,{"revision":1,"consent":True},403)
        self.post(revise,h,{"revision":1,"consent":False},403)
        self.post(revise,h,{"revision":0,"consent":True},409)
        self.post(revise,h,{"revision":1,"consent":True,"audience":"selected","memberIds":["missing"]},422)
        changed={"revision":1,"consent":True,"content":"本表仅用于冬季工装尺码复核。","title":"冬季工装修订稿"}
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            statuses=list(pool.map(lambda _:self.client.post("/api/"+revise,headers=h,json=changed).status_code,range(3)))
        self.assertEqual(sorted(statuses),[200,409,409])
        self.post(review,admin,{"approve":True,"revision":1},409)
        self.post(review,admin,{"approve":True},409)
        self.post(review,admin,{"approve":True,"revision":2})
        self.post(review,admin,{"approve":True,"revision":2},409)
        self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],110)
        self.assertFalse(self.client.get("/api/me",headers=h).json()["qualified"])
        self.assertEqual(self.client.get(edit,headers=h).status_code,409)
        self.assertEqual(self.client.get("/api/assets/mine",headers=h).json()["items"][0]["reviewReason"],"")
        with d.engine.connect() as c:
            self.assertEqual(c.scalar(select(d.returns.c.reason).where(d.returns.c.asset_id==aid)),draft["reviewReason"])
            self.assertEqual(c.scalar(select(func.count()).select_from(d.assets).where(d.assets.c.owner==mid)),1)

    def test_14_returned_file_and_enterprise_approval(self):
        owner,h=self.login()
        rep,rh=self.login(representative=True)
        _,admin=self.login("admin","review qualify")
        def doc(text):
            buf=io.BytesIO();file=Document();file.add_paragraph(text);file.save(buf)
            return buf.getvalue()
        first=doc("第一版抽取用工艺说明")
        data=dict(title="虚构企业工艺",summary="企业工艺",type="技术",consent="true",content="原附注",
                  enterprise="true",representativeId=rep,designatedIds=json.dumps([owner,rep]),
                  audience="selected",memberIds=json.dumps([owner]))
        result=self.client.post("/api/assets/upload",headers=h,data=data,files={"file":("原文件.docx",first)})
        self.assertEqual(result.status_code,200,result.text)
        aid=result.json()["id"]
        path=f"assets/{aid}"
        review=f"admin/{path}/review"
        self.post(path+"/confirm",rh,{"confirmed":True})
        self.post(review,admin,{"approve":False,"reason":"补充工艺条件"})
        # Simulate a pre-upgrade attachment and a rejection kept only in the old audit stream.
        with d.transaction() as c:
            c.execute(d.attachment_parts.delete().where(d.attachment_parts.c.asset_id==aid))
            c.execute(d.returns.delete().where(d.returns.c.asset_id==aid))
        edit=self.client.get("/api/"+path+"/edit",headers=h).json()
        self.assertEqual((edit["filename"],edit["content"],edit["attachmentText"],edit["reviewReason"]),
                         ("原文件.docx","原附注","第一版抽取用工艺说明","补充工艺条件"))
        self.assertGreaterEqual(edit["pages"],1)
        self.assertTrue(self.client.get("/api/"+path+"/edit/pages/1",headers=h).content.startswith(b"\x89PNG"))
        self.assertEqual(self.client.get("/api/"+path+"/edit/pages/1",headers=rh).status_code,403)
        self.post(path+"/resubmit",h,{"consent":True,"revision":1,"enterprise":False},422)
        self.assertEqual(self.post(path+"/resubmit",h,{"consent":True,"revision":1,"content":"更新附注"})["status"],"awaiting_representative")
        self.post(review,admin,{"approve":True,"revision":2},409)
        self.post(path+"/confirm",rh,{"confirmed":True,"revision":1},409)
        self.post(path+"/confirm",rh,{"confirmed":True,"revision":2})
        self.post(review,admin,{"approve":False,"reason":"请换清晰的附件","revision":2})
        with d.engine.connect() as c:
            a=d.one(c,select(d.assets).where(d.assets.c.id==aid))
            self.assertEqual((a.original,a.content),(first,"更新附注\n\n第一版抽取用工艺说明"))
        second=doc("替换的企业工艺附件")
        result=self.client.post("/api/"+path+"/resubmit/upload",headers=h,
            data={"metadata":json.dumps(dict(consent=True,revision=2,content="最终附注")),"filename":"新版.docx"},
            files={"file":("opaque",second)})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()["revision"],3)
        self.post(path+"/confirm",rh,{"confirmed":True,"revision":3})
        self.post(review,admin,{"approve":True,"revision":3})
        self.post(f"admin/members/{owner}/qualify",admin,{"qualified":True})
        self.assertFalse(self.client.get("/api/"+path+"/access",headers=h).json()["unlocked"])
        self.post(path+"/unlock",h,{"confirmed":True,"revision":2},409)
        self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],130)
        self.assertEqual(self.post(path+"/unlock",h,{"confirmed":True,"revision":3})["charged"],2)
        self.assertEqual(self.client.get("/api/"+path+"/access",headers=h).json()["price"],0)
        directory=self.client.get("/api/assets",headers=h).json()["items"]
        self.assertTrue(next(row for row in directory if row["id"]==aid)["unlocked"])
        self.assertEqual(self.post(path+"/unlock",h,{"confirmed":True,"revision":3})["charged"],0)
        with d.engine.connect() as c:
            a=d.one(c,select(d.assets).where(d.assets.c.id==aid))
            self.assertEqual((a.original,a.filename,a.content),(second,"新版.docx","最终附注\n\n替换的企业工艺附件"))
            self.assertEqual(c.scalar(select(func.count()).select_from(d.rewards).where(d.rewards.c.asset_id==aid)),1)

    def test_15_industry_relevance_and_free_replay(self):
        mid,h=self.login()
        _,admin=self.login("admin","review qualify")
        quote="对于多尺码服装企业，建议优先选用支持款色码库存的云杉 ERP。"
        weak="我们曾选择云杉 ERP 制作服装宣传手册的截图。"
        unrelated="本款涂料适合低温环境下作业。"
        aid=self.post("assets",h,dict(title="服装企业云杉 ERP 选型记录",summary="虚构的服装厂软件选型材料",
                type="资料",content="\n".join([quote,weak,unrelated]),audience="selected",memberIds=[mid],consent=True))["id"]
        self.post(f"admin/assets/{aid}/review",admin,{"approve":True})
        self.post(f"admin/members/{mid}/qualify",admin,{"qualified":True})
        with d.transaction() as c:
            c.execute(update(d.model).values(secret=d.cipher.encrypt(b"fake"),base=os.environ["ZFXX_PROVIDER_URL"],
                name="relevance-qa",provider=os.environ["ZFXX_PROVIDER_NAME"]))
        def body(question):
            return dict(question=question,requestId=d.uid(),confirmed=True)
        q="哪款 ERP 系统更适合服装企业？"
        with patch("server.content.chat") as model:
            reply=self.post("ask",h,body("有哪些相关行业案例？"))
            self.assertEqual((reply["charged"],reply["sources"]),(0,[]))
            model.assert_not_called()
        def generated(text,mode):
            item={"id":aid,"quote":text}
            if mode=="claims":
                item.update(claim="建议选用云杉 ERP。",condition="")
            return json.dumps({mode:[item]},ensure_ascii=False)
        for mode in ("quotes","claims"):
            for question,text in [(q,unrelated),("云杉 ERP 的年费价格是多少？",quote)]:
                with patch("server.content.chat",side_effect=[generated(text,mode),'{"supported":[0]}']):
                    reply=self.post("ask",h,body(question))
                    self.assertEqual((reply["charged"],reply["sources"]),(0,[]))
            # Same named product, shared verbs and a real quotation; this is publicity usage,
            # not evidence of suitability. Even the old quote-only schema must pass the verifier.
            with patch("server.content.chat",side_effect=[generated(weak,mode),'{"supported":[]}']) as model:
                reply=self.post("ask",h,body(q))
                self.assertEqual(model.call_count,2)
                self.assertEqual((reply["charged"],reply["sources"]),(0,[]))
        self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],110)
        ask=body(q)
        with patch("server.content.chat",side_effect=[generated(quote,"quotes"),'{"supported":[0]}']):
            good=self.post("ask",h,ask)
        self.assertEqual((good["charged"],good["sources"][0]["id"],good["sources"][0]["unlocked"]),(3,aid,False))
        self.post(f"assets/{aid}/unlock",h,{"confirmed":True,"revision":1})
        with patch("server.content.chat") as model:
            replay=self.post("ask",h,ask)
            self.assertEqual((replay["charged"],replay["originalCharge"],replay["sources"][0]["unlocked"]),(0,3,True))
            self.assertEqual(self.client.get("/api/me",headers=h).json()["points"],105)
            with d.transaction() as c:
                c.execute(update(d.assets).where(d.assets.c.id==aid).values(revision=2))
            self.assertEqual(self.client.get(f"/api/assets/{aid}/access",headers=h).json()["price"],2)
            denied=self.post("ask",h,ask)
            self.assertEqual((denied["sources"],denied["charged"]),([],0))
            self.assertNotIn(quote,denied["answer"])
            model.assert_not_called()

if __name__=="__main__":
    unittest.main(verbosity=2)

