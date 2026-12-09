"""Run python -m server.test_phone in the same isolated setup as test_backend."""
import concurrent.futures
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete,func,select,update

from . import test_backend as fixture
from . import phone

d=fixture.d
auth=fixture.auth


class PhoneLogin(unittest.TestCase):
    setUpClass=classmethod(fixture.BackendIntegration.setUpClass.__func__)
    tearDownClass=classmethod(fixture.BackendIntegration.tearDownClass.__func__)
    roster=fixture.BackendIntegration.roster

    def setUp(self):
        self.client=TestClient(fixture.app)
        self.addCleanup(self.client.close)
        self.inbox={}
        sender=patch.object(phone,"sms_sender",return_value=self.inbox.__setitem__)
        sender.start()
        self.addCleanup(sender.stop)
        self.head={"X-ZFXX-Client":"web","Origin":"http://testserver"}

    def post(self,path,body,headers=None,status=200):
        r=self.client.post("/api/"+path,json=body,headers=self.head if headers is None else headers)
        self.assertEqual(r.status_code,status,r.text)
        return r

    def base(self,**kwargs):
        mid,raw=self.roster(**kwargs)
        return mid,{k:raw[k] for k in ("phone","accepted","agreementVersion","totp")}

    def sent(self,body,headers=None):
        sent=self.post("auth/phone/send",body,headers).json()
        self.assertEqual(set(sent),{"challengeId","expiresIn","resendAfter"})
        self.assertEqual((sent["expiresIn"],sent["resendAfter"]),(300,60))
        return dict(body,challengeId=sent["challengeId"],code=self.inbox.get(body["phone"],"000000"))

    def test_sms_first_cookie_then_wechat_same_activation(self):
        mid,body=self.base()
        self.post("auth/phone/send",body,{"X-ZFXX-Client":"web","Origin":"https://elsewhere.invalid"},403)
        self.post("auth/phone/send",dict(body,accepted=False),status=403)
        self.post("auth/phone/send",dict(body,agreementVersion="obsolete"),status=409)
        login=self.sent(body)
        response=self.post("auth/phone/login",dict(login,client="android"))
        self.assertIn("HttpOnly",response.headers["set-cookie"])
        self.assertIn("SameSite=strict",response.headers["set-cookie"])
        self.assertEqual(response.json()["user"]["id"],mid)
        self.assertNotIn("token",response.json())
        self.assertEqual(self.client.get("/api/me").json()["points"],100)
        self.assertIn("Android",self.client.get("/api/sessions").json()["items"][0]["label"])
        self.post("auth/phone/login",login,status=410)
        with patch.object(auth,"wechat",return_value=(body["phone"],"wx-"+mid)):
            wx=self.post("auth/wechat",dict(body,code=d.uid(),phoneCode=d.uid()),
                         {"X-ZFXX-Client":"wechat","Origin":self.head["Origin"]}).json()
        self.assertEqual(wx["user"],response.json()["user"])
        wx_head={"Authorization":"Bearer "+wx["token"],"Origin":self.head["Origin"]}
        sessions=self.client.get("/api/sessions",headers=wx_head).json()["items"]
        self.assertEqual(len(sessions),2)
        handle=next(x["id"] for x in sessions if not x["current"])
        self.post("sessions/"+handle+"/revoke",{},wx_head)
        self.assertEqual(self.client.get("/api/me").status_code,401)
        history=self.client.get("/api/agreements/mine",headers=wx_head).json()["items"]
        self.assertEqual([x["method"] for x in history],["sms"])
        self.assertEqual(len(self.client.get("/api/ledger",headers=wx_head).json()["items"]),1)

    def test_wechat_first_sms_and_admin_mfa(self):
        mid,body=self.base(role="admin",permissions="qualify")
        with patch.object(auth,"wechat",return_value=(body["phone"],"wx-"+mid)),d.engine.connect() as c:
            m=d.current_member(c,mid)
            import pyotp
            seed=d.cipher.decrypt(m.mfa).decode()
            self.post("auth/wechat",dict(body,code=d.uid(),phoneCode=d.uid(),
                      totp=pyotp.TOTP(seed).at((d.now()//30-1)*30)),{})
        login=self.sent(body)
        self.post("auth/phone/login",dict(login,totp=""),status=403)
        self.post("auth/phone/login",dict(login,totp="wrong"),status=403)
        result=self.post("auth/phone/login",dict(login,totp=pyotp.TOTP(seed).now())).json()["user"]
        self.assertEqual((result["id"],result["points"]),(mid,100))
        self.assertTrue(self.client.get("/api/admin/members").is_success)
        self.post("auth/logout",{})
        self.assertEqual(self.client.get("/api/me").status_code,401)

    def test_expiration_resend_attempts_and_disable(self):
        mid,body=self.base()
        first=self.sent(body)
        self.post("auth/phone/send",body,status=429)
        wrong="000000" if first["code"]!="000000" else "999999"
        for _ in range(phone.ATTEMPTS):
            self.post("auth/phone/login",dict(first,code=wrong),status=403)
        self.post("auth/phone/login",first,status=410)
        def clear_cooldown():
            with d.transaction() as c:
                key=auth.sealed_hash("rate:sms-cooldown:"+auth.sealed_hash("sms-destination:"+body["phone"]))
                c.execute(delete(d.limits).where(d.limits.c.id==key))
        clear_cooldown()
        second=self.sent(body)
        self.assertNotEqual(first["challengeId"],second["challengeId"])
        self.post("auth/phone/login",first,status=410)
        with d.transaction() as c:
            c.execute(update(d.otps).where(d.otps.c.member_id==mid).values(expires=d.now()-1))
        self.post("auth/phone/login",second,status=410)
        clear_cooldown()
        third=self.sent(body)
        with d.transaction() as c:
            c.execute(update(d.members).where(d.members.c.id==mid).values(active=False))
        self.post("auth/phone/login",third,status=410)
        with d.transaction() as c:
            c.execute(delete(d.otps).where(d.otps.c.member_id==mid))
            c.execute(update(d.members).where(d.members.c.id==mid).values(active=True))
        self.post("auth/phone/login",third,status=410)

    def test_unlisted_inactive_and_provider_down(self):
        mid,body=self.base()
        with d.transaction() as c:
            c.execute(update(d.members).where(d.members.c.id==mid).values(active=False))
        for number in (body["phone"],"19912340001"):
            decoy=self.sent(dict(body,phone=number))
            self.assertNotIn(number,self.inbox)
            self.post("auth/phone/login",decoy,status=403)
        _,active=self.base()
        def reject(*args):
            auth.fail(503,"短信服务暂不可用。")
        with patch.object(phone,"sms_sender",return_value=reject):
            self.post("auth/phone/send",active,status=503)
        with d.engine.connect() as c:
            self.assertFalse(c.scalar(select(d.phone_challenges.c.sent)
                         .where(d.phone_challenges.c.phone_hash==auth.sealed_hash("sms-destination:"+active["phone"]))))

    def test_unlisted_numbers_do_not_use_daily_budget(self):
        _,member=self.base()
        with d.transaction() as c:
            c.execute(delete(d.limits).where(d.limits.c.id==auth.sealed_hash("rate:sms-send-total")))
        with patch.dict(os.environ,{"ZFXX_SMS_DAILY_LIMIT":"1"}):
            for index in range(3):
                self.sent(dict(member,phone=f"1887766{index:04d}"))
            self.sent(member)
            self.assertIn(member["phone"],self.inbox)
            _,other=self.base()
            self.post("auth/phone/send",other,status=429)

    def test_guesses_without_the_challenge_do_not_lock_the_owner_out(self):
        _,member=self.base()
        real=self.sent(member)
        for _ in range(31):
            self.post("auth/phone/login",dict(real,challengeId=d.uid(),code="000000"),status=410)
        self.post("auth/phone/login",real)

    def test_combined_wechat_binding_conflict_and_phone_only(self):
        mid,body=self.base()
        wx={"X-ZFXX-Client":"wechat"}
        combined=self.sent(body,wx)
        with patch.object(auth,"wechat",return_value=(None,"combined-"+mid)):
            session=self.post("auth/phone/login",dict(combined,wechatCode=d.uid()),wx).json()
            again=self.post("auth/wechat",dict(body,code=d.uid()),wx).json()
        self.assertEqual(again["user"],session["user"])
        wx_token=dict(wx,Authorization="Bearer "+session["token"])
        device=self.post("auth/wechat/request",body,{"X-ZFXX-Client":"android"}).json()
        self.post("auth/wechat/inspect",dict(displayCode=device["displayCode"]),wx_token)
        other,otherbody=self.base()
        login=self.sent(otherbody,wx)
        with patch.object(auth,"wechat",return_value=(None,"combined-"+mid)):
            self.post("auth/phone/login",dict(login,wechatCode=d.uid()),wx,403)
        sms=self.post("auth/phone/login",login,wx).json()
        self.assertEqual(sms["user"]["id"],other)
        sms_token=dict(wx,Authorization="Bearer "+sms["token"])
        self.post("auth/wechat/inspect",dict(displayCode=device["displayCode"]),sms_token,403)
        with d.transaction() as c:
            c.execute(update(d.members).where(d.members.c.id==other).values(phone="19912340002"))
        self.assertEqual(self.client.get("/api/me",headers=sms_token).status_code,401)

    def test_concurrent_redemption_and_activation(self):
        mid,body=self.base()
        native={"X-ZFXX-Client":"ios"}
        login=self.sent(body,native)
        with patch.object(auth,"wechat",return_value=(body["phone"],"race-"+mid)):
            def attempt(n):
                wx=n==2
                r=self.client.post("/api/auth/"+("wechat" if wx else "phone/login"),
                    headers={"X-ZFXX-Client":"wechat"} if wx else native,
                    json=dict(body,code=d.uid(),phoneCode=d.uid()) if wx else login)
                return r.status_code
            with concurrent.futures.ThreadPoolExecutor() as pool:
                self.assertEqual(sorted(pool.map(attempt,range(3))),[200,200,410])
        with d.engine.connect() as c:
            self.assertEqual(d.current_member(c,mid).points,100)
            self.assertEqual(c.scalar(select(func.count()).select_from(d.consents).where(d.consents.c.member_id==mid)),1)


class ProviderContract(unittest.TestCase):
    def test_config_transport_and_recipient(self):
        env={"ZFXX_SMS_"+k:v for k,v in dict(SECRET_ID="fixture-id",SECRET_KEY="fixture-secret",
            APP_ID="1400000000",TEMPLATE_ID="123",SIGN_NAME="虚构测试").items()}
        env["ZFXX_SMS_PROVIDER"]="tencent"
        with patch.dict(os.environ,{"ZFXX_SMS_SECRET_KEY":""}):
            with self.assertRaises(HTTPException) as exc:
                phone.sms_sender()
            self.assertEqual(exc.exception.status_code,503)
        with patch.dict(os.environ,env),patch.object(phone.sms_client,"SmsClient") as sdk:
            result=SimpleNamespace(Code="Ok",PhoneNumber="+8619900000001")
            sdk.return_value.SendSms.return_value=SimpleNamespace(SendStatusSet=[result])
            send=phone.sms_sender()
            send("19900000001","012345")
            payload=sdk.return_value.SendSms.call_args.args[0]
            self.assertEqual(payload.PhoneNumberSet,["+8619900000001"])
            self.assertEqual(payload.TemplateParamSet,["012345"])
            self.assertEqual((payload.SmsSdkAppId,payload.SignName,payload.TemplateId),
                             ("1400000000","虚构测试","123"))
            self.assertEqual(sdk.call_args.args[2].httpProfile.endpoint,"sms.tencentcloudapi.com")
            result.Code="FailedOperation"
            with self.assertRaises(HTTPException):
                send("19900000001","012345")
            result.Code,result.PhoneNumber="Ok","+8619900000002"
            with self.assertRaises(HTTPException):
                send("19900000001","012345")

    def test_custom_gateway_requires_explicit_choice_and_positive_ack(self):
        import json
        import httpx
        env={"ZFXX_SMS_GATEWAY_URL":"https://sms.example.test/v2/dispatch",
             "ZFXX_SMS_GATEWAY_TOKEN":"fixture-bearer","ZFXX_SMS_PROVIDER":"https-gateway"}
        with patch.dict(os.environ,dict(env,ZFXX_SMS_PROVIDER="")):
            with self.assertRaises(HTTPException):
                phone.sms_sender()
        for url in ("http://sms.example.test/sms","https://127.0.0.1/sms","https://localhost/s",
                    "https://user:pass@sms.example.test/s","https://sms.example.test/s?token=abc"):
            with patch.dict(os.environ,dict(env,ZFXX_SMS_GATEWAY_URL=url)),self.assertRaises(HTTPException):
                phone.sms_sender()
        status,data=200,b'{"accepted":true}'
        requests=[]
        def handle(_,request):
            requests.append(request)
            return httpx.Response(status,content=data,headers={"Location":"https://elsewhere.invalid/"})
        with patch.dict(os.environ,env),patch.object(httpx.HTTPTransport,"handle_request",handle):
            send=phone.sms_sender()
            send("19900000001","012345")
            request=requests[-1]
            self.assertEqual((str(request.url),request.method,request.headers["authorization"]),
                             (env["ZFXX_SMS_GATEWAY_URL"],"POST","Bearer fixture-bearer"))
            self.assertEqual(json.loads(request.content),
                dict(phone="+8619900000001",code="012345",expiresIn=300,purpose="member-login"))
            for status,data in ((302,b'{}'),(500,b'{"accepted":true}'),(200,b'{"accepted":false}'),
                                (200,b'{"accepted":1}'),(200,b''),(200,b' '*8193)):
                before=len(requests)
                with self.assertRaises(HTTPException) as exc:
                    send("19900000001","012345")
                self.assertEqual(exc.exception.status_code,503)
                self.assertEqual(len(requests),before+1)
if __name__=="__main__":
    unittest.main(verbosity=2)
