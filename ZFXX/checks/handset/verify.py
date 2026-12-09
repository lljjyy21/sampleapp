"""ASGI integration exercises the ordinary API under the isolated app."""
import os
import socket
from pathlib import Path

import httpx

async def run(app):
    from server import db as d
    from . import fixtures as f
    assert d.SQLITE and d.engine.url.database.endswith("usb-fixture.sqlite3")
    assert Path(d.engine.url.database).resolve().parent==Path(os.environ["ZFXX_DATA_DIR"]).resolve()
    assert os.environ.get("ZFXX_MASTER_KEY") is None
    base="http://127.0.0.1:8587"
    origin={"Origin":base,"X-ZFXX-Client":"web"}
    transport=httpx.ASGITransport(app=app,client=("127.0.0.1",51234))
    async with app.router.lifespan_context(app),httpx.AsyncClient(transport=transport,base_url=base,headers=origin) as web:
        with socket.socket() as probe:
            try:
                probe.connect(("127.0.0.1",9))
            except PermissionError:
                pass
            else:
                raise AssertionError("联调进程可主动连接本机服务")
        async def get(path,extra=None):
            r=await web.get(path,headers=extra)
            assert r.status_code==200,(path,r.text)
            return r.json()
        async def post(path,body,token=None,status=200):
            headers={"Authorization":"Bearer "+token,"X-ZFXX-Client":"wechat"} if token else {}
            r=await web.post(path,json=body,headers=headers)
            assert r.status_code==status,(path,r.status_code,r.text)
            return r.json()
        assert await get("/__handset/status")=={"mode":"handset-test"}
        assert (await web.get("/",headers={"Host":"attacker.invalid"})).status_code==403
        assert (await web.post("/__handset/mini",json={},headers={"Origin":"https://elsewhere.invalid"})).status_code==403
        assert "USB 真机联调" in (await web.get("/")).text
        assert "USB 虚构数据联调" in (await web.get("/index.html")).text
        assert not (await web.get("/api/me")).is_success
        consent=dict(accepted=True,agreementVersion=(await get("/api/agreement"))["version"])
        await post("/__handset/mini",dict(consent,identity="member",trial=False),status=403)
        await post("/__handset/mini",dict(consent,accepted=False,identity="member",trial=True),status=403)
        with d.engine.connect() as c:
            assert all(row.points==0 for row in c.execute(d.members.select()).mappings())
        async def enter(identity):
            mini=await post("/__handset/mini",dict(consent,identity=identity,trial=True))
            challenge=await post("/api/auth/wechat/request",consent)
            display={"displayCode":challenge["displayCode"]}
            info=await post("/api/auth/wechat/inspect",display,mini["token"])
            approve=dict(display,confirmed=True)
            if info["requiresTotp"]:
                approve["totp"]=(await get("/__handset/otp",{"Authorization":"Bearer "+mini["token"],"X-ZFXX-Client":"wechat"}))["totp"]
            await post("/api/auth/wechat/approve",approve,mini["token"])
            session=await post("/api/auth/wechat/complete",{"requestToken":challenge["requestToken"]})
            assert "token" not in session and (await get("/api/me"))["id"]==mini["user"]["id"]
            return mini["user"]["id"]
        phone_body=dict(accepted=True,agreementVersion=consent["agreementVersion"],phone=f.IDENTITIES["member"][0])
        challenge=await post("/api/auth/phone/send",phone_body)
        import re
        inbox=await web.get("/__handset/inbox")
        code=re.search(r"短信 ([0-9]{6})",inbox.text).group(1)
        sms=await post("/api/auth/phone/login",dict(phone_body,challengeId=challenge["challengeId"],code=code))
        assert sms["user"]["id"]=="usb-fixture-member" and sms["user"]["points"]==100 and "token" not in sms
        mid=await enter("member")
        assert (await get("/api/me"))["points"]==100
        assert not (await web.get("/api/admin/model")).is_success
        aid=(await post("/api/assets",dict(title=f.TITLE,summary=f.SUMMARY,type="资料",content=f.CONTENT,consent=True)))["id"]
        await enter("admin-a")
        settings=await get("/api/admin/model")
        candidate=dict(model="usb-evidence-v2",key=f.MODEL_KEY,version=settings["version"])
        ticket=await post("/api/admin/model/test",candidate)
        await post("/api/admin/model",{"ticket":ticket["ticket"]})
        assert (await get("/api/admin/model"))["model"]==candidate["model"]
        await post("/api/admin/assets/"+aid+"/review",{"approve":True})
        await post("/api/admin/members/"+mid+"/qualify",{"qualified":True})
        gid=(await post("/api/admin/grants",dict(memberId=mid,amount=9,reason="虚构复核")))["id"]
        await post("/api/admin/grants/"+gid+"/approve",{},status=403)
        await enter("admin-b")
        await post("/api/admin/grants/"+gid+"/approve",{})
        await enter("member")
        assert (await get("/api/me"))["points"]==119
        result=await post("/api/ask",dict(question=f.QUESTION,requestId=d.uid(),confirmed=True))
        assert result["charged"]==3 and result["sources"][0]["id"]==aid and f.QUOTE in result["answer"]
        assert (await post("/api/ask",dict(question="月球火山岩年龄",requestId=d.uid(),confirmed=True)))["charged"]==0
        assert (await get("/api/me"))["points"]==116
        assert sum(i["delta"]==100 for i in (await get("/api/ledger"))["items"])==1
        assert (await web.post("/api/admin/members",json={})).status_code==403
        print("PASS · 回环地址及 Origin、三角色、真实跨设备流程与动态口令、仅一次赠分、资料审批、资格审批、双人复核、带来源问答与扣费。")
