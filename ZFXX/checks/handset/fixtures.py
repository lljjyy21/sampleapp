"""Synthetic identities and deterministic local upstreams. No outbound provider is contacted."""
import json
import secrets
import threading

IDENTITIES={
    "member":("19900008501","虚构会员 · 林一","member"),
    "admin-a":("19900008502","虚构管理员 · 周甲","admin"),
    "admin-b":("19900008503","虚构管理员 · 陈乙","admin"),
}
MODEL_KEY="USB-TEST-ONLY"
MODELS={"usb-evidence-v1","usb-evidence-v2"}
PROVIDER="https://handset-fixture.invalid/v1"
TITLE="虚构样例：晨星材料的室内验收"
SUMMARY="供手机联调使用的虚构验收标准。"
QUOTE="晨星材料的室内验收须连续完成三次测量。"
QUESTION="晨星材料的室内验收需要几次测量？"
CONTENT=QUOTE+"\n适用条件为室温和干燥表面。此资料和名称仅供本地联调。"
issued={}
lock=threading.RLock()

def issue(identity):
    code,phone_code=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
    with lock:
        issued[code]=(phone_code,identity)
    return code,phone_code

def wechat(code,phone_code):
    from server import auth
    with lock:
        record=issued.pop(code,None)
    if not record or not secrets.compare_digest(record[0],phone_code):
        auth.fail(403,"USB 联调只接受本页生成的一次性虚构身份凭据。")
    identity=record[1]
    return IDENTITIES[identity][0],"usb-isolated-"+identity

def chat(base_url,key,model,messages):
    if base_url!=PROVIDER or key!=MODEL_KEY or model not in MODELS:
        raise ValueError("仅接受联调配置")
    if len(messages)==1 and messages[0]["content"]=="连接测试。请回复 OK。":
        return "OK"
    if "内部内容审核助手" in messages[0]["content"]:
        return "联调规则提示：请人工核对虚构资料的来源、受众、权属与有效期。"
    data=json.loads(messages[-1]["content"])
    if "items" in data:
        q=data.get("question","")
        on_topic="晨星" in q and "验收" in q and any(w in q for w in ("几次","多少次","次数","三次"))
        return json.dumps({"supported":[i for i,item in enumerate(data["items"]) if on_topic and item.get("quote")==QUOTE]})
    if "evidence" in data and "晨星" in data.get("question","") and "验收" in data["question"]:
        for item in data["evidence"]:
            if QUOTE in item["text"]:
                return json.dumps({"quotes":[{"id":item["id"],"quote":QUOTE}]},ensure_ascii=False)
    return '{"quotes":[]}'

def seed():
    from server import db as d
    import pyotp
    from sqlalchemy import select,update
    with d.transaction() as c:
        for identity,(phone,name,role) in IDENTITIES.items():
            admin=role=="admin"
            d.insert_once(c,d.members,dict(id="usb-fixture-"+identity,phone=phone,name=name,role=role,
                permissions="grant model qualify review" if admin else "",active=True,qualified=False,
                points=0,agreement_version="",agreement_hash="",cycle_start=0,cycle_end=0,renewal_ready=False,
                representative=False,organization="虚构测试单位",mfa=d.cipher.encrypt(pyotp.random_base32().encode()) if admin else b"",
                totp_step=-1),["phone"])
        row=d.one(c,select(d.model).where(d.model.c.id=="current"))
        if row.version==0:
            c.execute(update(d.model).where(d.model.c.id=="current").values(
                provider="USB 本地摘录样例",base=PROVIDER,name="usb-evidence-v1",
                secret=d.cipher.encrypt(MODEL_KEY.encode()),version=1,updated=d.now()))
            d.audit_event(c,"fixture","initialize-local-test-provider")

def otp_for(m,login=False):
    from server import auth,db as d
    import pyotp
    if not m.permissions:
        return ""
    current=d.now()//30
    # Leave the current counter unused for the separate authorization whenever possible.
    counter=max(m.totp_step+1,current-1 if login else current)
    if counter>current+1:
        wait=max(1,(counter-1)*30-d.now())
        auth.fail(429,f"认证器口令已使用，请等 {wait} 秒再获取。")
    return pyotp.TOTP(d.cipher.decrypt(m.mfa).decode()).at(counter*30)
