"""One-time cross-device authorizations issued by an actively bound mini program."""
import hmac
import os
import re
import secrets

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select, update

from . import auth, db as d

router=APIRouter(prefix="/api/auth/wechat")
ALPHABET="ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
COOKIE="zfxx_wechat_proof"
COOKIE_PATH="/api/auth/wechat"
LIFETIME=300

def channel(req):
    tag=req.headers.get("x-zfxx-client","")
    if tag not in ("web","ios","android"):
        auth.fail(422,"请选择当前登录设备渠道。")
    return tag

def safety_doc(row):
    doc=auth.check_agreement({"accepted":True,"agreementVersion":row.agreement_version})
    if row.agreement_hash!=doc["hash"] or row.appid!=auth.configured_appid():
        auth.fail(409,"登录期间协议或微信应用已更新，请重新发起。")
    return doc

def secure_cookie(req):
    return d.PROD or req.url.scheme=="https"

def label(req,tag):
    if tag!="web":
        return auth.LABELS[tag]
    agent=req.headers.get("user-agent","").lower()
    for marker,platform in (("windows","Windows"),("android","Android"),("iphone","iPhone"),
                            ("ipad","iPad"),("macintosh","Mac"),("linux","Linux")):
        if marker in agent:
            return f"{platform} 网页"
    return "网页"

@router.post("/request")
def start(body:dict,req:Request):
    tag=channel(req)
    doc=auth.check_agreement(body)
    appid=auth.configured_appid()
    if not os.getenv("ZFXX_WECHAT_SECRET"):
        auth.fail(503,"运营方尚未配置微信小程序凭据。")
    auth.limit("wx-device-new:"+auth.ip(req),30,300)
    token=secrets.token_urlsafe(40)
    proof=secrets.token_urlsafe(40)
    client_label=label(req,tag)
    stamp=d.now()
    with d.transaction() as c:
        c.execute(delete(d.transfers).where(d.transfers.c.expires<=stamp))
        for _ in range(4):
            display="".join(secrets.choice(ALPHABET) for _ in range(8))
            created=d.insert_once(c,d.transfers,dict(id=auth.sha(token),display_hash=auth.sealed_hash("wx-display:"+display),
                proof_hash=auth.sha(proof),channel=tag,label=client_label,agreement_version=doc["version"],
                agreement_hash=doc["hash"],appid=appid,created=stamp,expires=stamp+LIFETIME,status="pending",mfa=False),
                ["display_hash"])
            if created:
                break
        else:
            auth.fail(503,"登录请求繁忙，请重试。")
    payload=dict(displayCode=display,requestToken=token,expiresIn=LIFETIME,clientLabel=client_label)
    if tag!="web":
        return dict(**payload,browserProof=proof)
    response=JSONResponse(payload)
    response.set_cookie(COOKIE,proof,httponly=True,samesite="strict",secure=secure_cookie(req),
                        path=COOKIE_PATH,max_age=LIFETIME)
    return response

def mini(c,req,lock=False):
    if not req.headers.get("authorization","").startswith("Bearer "):
        auth.fail(401,"请在已绑定的微信小程序中确认。")
    m=auth.member(c,req,lock=lock)
    sid=auth.token_digest(req)
    b=auth.binding_proof(c,sid,m)
    if b.channel!="wechat":
        auth.fail(403,"仅已完成微信身份验证的小程序会话可授权其他设备。")
    return m,sid,b

def lookup(c,body):
    display=auth.clean(body.get("displayCode"),30,"设备确认码").upper()
    display=re.sub(r"[\s-]","",display)
    if len(display)!=8 or any(ch not in ALPHABET for ch in display):
        auth.fail(422,"请输入设备上显示的八位确认码。")
    row=d.one(c,select(d.transfers).where(d.transfers.c.display_hash==auth.sealed_hash("wx-display:"+display)).with_for_update())
    if not row:
        auth.fail(404,"设备确认码无效或已过期。")
    if row.expires<=d.now() or row.status in {"consumed","cancelled"}:
        auth.fail(410,"设备请求已失效，请重新发起。")
    if row.status!="pending":
        auth.fail(409,"此设备请求已被确认。")
    safety_doc(row)
    return row,display

def limit_mini(req):
    # Authenticate before charging the member bucket. Invalid bearer strings cannot create unlimited buckets.
    auth.limit("wx-inspect-ip:"+auth.ip(req),120,300)
    with d.engine.connect() as c:
        m,_,_=mini(c,req)
    auth.limit("wx-inspect-member:"+m.id,30,300)

@router.post("/inspect")
def inspect(body:dict,req:Request):
    limit_mini(req)
    with d.transaction() as c:
        m,sid,_=mini(c,req)
        row,display=lookup(c,body)
        d.insert_once(c,d.inspections,dict(request_id=row.id,session_id=sid),["request_id","session_id"])
        return dict(clientLabel=row.label,client=row.channel,displayCode=display,createdAt=row.created,
                    expiresAt=row.expires,agreementVersion=row.agreement_version,requiresTotp=bool(m.permissions),
                    verificationText="仅在您正在操作的设备上核对相同确认码后批准登录。")

@router.post("/approve")
def approve(body:dict,req:Request):
    if body.get("confirmed") is not True:
        auth.fail(403,"须由本人核对设备并明确确认登录。")
    limit_mini(req)
    with d.transaction() as c:
        row,_=lookup(c,body)
        m,sid,b=mini(c,req,True)
        if not d.one(c,select(d.inspections).where(d.inspections.c.request_id==row.id,d.inspections.c.session_id==sid)):
            auth.fail(409,"请先在本次小程序会话查看设备请求。")
        mfa=auth.verify_mfa(c,m,body.get("totp"))
        c.execute(update(d.transfers).where(d.transfers.c.id==row.id).values(
            member_id=m.id,binding_id=b.id,source_session=sid,status="approved",mfa=mfa))
        d.audit_event(c,m.id,"approve-device-login",detail=row.channel)
        return {"approved":True}

def initiating_proof(body,req):
    tag=channel(req)
    token=auth.clean(body.get("requestToken"),128,"登录请求凭据")
    proof=req.cookies.get(COOKIE,"") if tag=="web" else body.get("proof","")
    if not isinstance(proof,str) or not 40<=len(proof)<=128:
        auth.fail(403,"请使用发起登录的原设备完成确认。")
    auth.limit("wx-device-poll:"+auth.ip(req),1500,300)
    return tag,auth.sha(token),auth.sha(proof)

def owned_request(c,tag,token_hash,proof_hash):
    row=d.one(c,select(d.transfers).where(d.transfers.c.id==token_hash).with_for_update())
    if not row or row.channel!=tag or not hmac.compare_digest(row.proof_hash,proof_hash):
        auth.fail(403,"登录凭据与当前设备不匹配。")
    if row.expires<=d.now() or row.status in {"consumed","cancelled"}:
        auth.fail(410,"设备请求已失效，请重新发起。")
    return row

@router.post("/cancel")
def cancel(body:dict,req:Request):
    tag,token_hash,proof_hash=initiating_proof(body,req)
    with d.transaction() as c:
        row=owned_request(c,tag,token_hash,proof_hash)
        c.execute(update(d.transfers).where(d.transfers.c.id==row.id).values(status="cancelled"))
    response=JSONResponse({"cancelled":True})
    if tag=="web":
        response.delete_cookie(COOKIE,path=COOKIE_PATH,secure=secure_cookie(req),httponly=True,samesite="strict")
    return response

@router.post("/complete")
def complete(body:dict,req:Request):
    tag,token_hash,proof_hash=initiating_proof(body,req)
    with d.transaction() as c:
        row=owned_request(c,tag,token_hash,proof_hash)
        doc=safety_doc(row)
        if row.status=="pending":
            return {"pending":True}
        if row.status!="approved":
            auth.fail(410,"设备请求已取消。")
        m=d.current_member(c,row.member_id,True)
        s=d.one(c,select(d.sessions).where(d.sessions.c.id==row.source_session).with_for_update())
        if (not m or not m.active or not s or s.member_id!=m.id or s.expires<=d.now() or
            s.agreement_hash!=doc["hash"] or m.agreement_hash!=doc["hash"] or m.agreement_version!=doc["version"] or
            (m.permissions and (not s.mfa or not row.mfa))):
            auth.fail(403,"小程序授权状态已变更，请重新核验。")
        binding=auth.binding_proof(c,s.id,m)
        if binding.channel!="wechat" or binding.id!=row.binding_id:
            auth.fail(403,"微信绑定已变更，请重新确认。")
        result=auth.issue_session(c,m,doc,binding,tag,row.mfa)
        c.execute(update(d.transfers).where(d.transfers.c.id==row.id).values(status="consumed"))
        d.audit_event(c,m.id,"complete-device-login",detail=tag)
    if tag!="web":
        return result
    response=auth.web_session_response(result,req)
    response.delete_cookie(COOKIE,path=COOKIE_PATH,secure=secure_cookie(req),httponly=True,samesite="strict")
    return response

