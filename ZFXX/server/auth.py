import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import urllib.parse
import urllib.request
import urllib.error
import pyotp
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select, update

from . import db as d

PERMISSIONS = {"review", "qualify", "grant", "model"}

def fail(status, message):
    raise HTTPException(status_code=status, detail=message)

def clean(value, limit, label, required=True):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        fail(422, f"请检查{label}，最多 {limit} 个字符。")
    return value.strip()

def phone_number(value):
    if not isinstance(value, str):
        fail(422, "手机号格式错误。")
    result = re.sub(r"[ -]", "", value.strip())
    result = re.sub(r"^(?:\+86|0086)", "", result)
    if not re.fullmatch(r"1[3-9][0-9]{9}", result):
        fail(422, "请输入中国大陆手机号。")
    return result

def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()

def sealed_hash(value):
    return hmac.new(d.key.encode() if isinstance(d.key,str) else d.key,
                    value.encode(), hashlib.sha256).hexdigest()

def agreement():
    try:
        body = (d.ROOT / "agreement.txt").read_text("utf-8-sig").strip()
        privacy = (d.ROOT / "privacy.txt").read_text("utf-8-sig").strip()
    except OSError:
        fail(503,"协议与隐私政策文件尚未部署。")
    version=os.getenv("ZFXX_AGREEMENT_VERSION","V1.4")
    draft=not body or not privacy or any(mark in body+privacy for mark in ("〔","〕","审议稿"))
    if d.PROD and (draft or os.getenv("ZFXX_LEGAL_APPROVED")!="yes" or not os.getenv("ZFXX_CONTACT","").strip()):
        return dict(version=version,text="",privacy="",published=False,contact=os.getenv("ZFXX_CONTACT",""),hash="",agreementHash="",privacyHash="")
    contact=os.getenv("ZFXX_CONTACT","").strip()
    if not d.PROD and draft:
        version=version+"-test.1"
        body=(d.ROOT/"test-agreement.txt").read_text("utf-8").strip()
        privacy=(d.ROOT/"test-privacy.txt").read_text("utf-8").strip()
        contact=contact or "请联系邀请您试用的测试负责人。"
    return dict(version=version,text=body,privacy=privacy,published=True,
                contact=contact,hash=sha(body+"\n"+privacy),
                agreementHash=sha(body),privacyHash=sha(privacy))

def check_agreement(body):
    doc = agreement()
    if body.get("accepted") is not True:
        fail(403,"请本人阅读并主动同意协议。")
    if body.get("agreementVersion") != doc["version"]:
        fail(409,"协议版本已更新，请重新阅读。")
    if not doc["text"] or not doc["privacy"] or (d.PROD and (
        os.getenv("ZFXX_LEGAL_APPROVED") != "yes" or not os.getenv("ZFXX_CONTACT") or
        any(ch in doc["text"]+doc["privacy"] for ch in "〔〕"))):
        fail(503,"运营方尚未发布正式协议与隐私政策。")
    return doc

def chief_phone():
    """The single chief administrator is whoever holds the phone number in the deployment configuration."""
    value=os.getenv("ZFXX_SUPER_ADMIN_PHONE","").strip()
    if not value:
        return ""
    digits=re.sub(r"^(?:\+86|0086)","",re.sub(r"[ -]","",value))
    if not re.fullmatch(r"1[3-9][0-9]{9}",digits):
        raise RuntimeError("ZFXX_SUPER_ADMIN_PHONE 须为一个中国大陆手机号。")
    return digits

def is_chief(m):
    phone=chief_phone()
    return bool(phone and m and m.phone==phone and m.mfa)

def sync_chief(c):
    """Give the configured chief every permission. The account needs an authenticator from the operator console first."""
    phone=chief_phone()
    if phone:
        c.execute(update(d.members).where(d.members.c.phone==phone,d.members.c.mfa!=b"").values(
            role="admin",permissions=" ".join(sorted(PERMISSIONS))))

def public_member(m):
    return dict(id=m.id, name=m.name, role=m.role, permissions=m.permissions.split(), chief=is_chief(m),
                qualified=bool(m.qualified and m.cycle_end>d.now()), points=m.points,
                agreementVersion=m.agreement_version, cycleEndsAt=m.cycle_end,
                representative=m.representative, organization=m.organization,
                cycleStatus="active" if m.cycle_end>d.now() else "renewal")

def token_digest(req):
    value=req.headers.get("authorization","")
    if not value and req.cookies.get("zfxx_session"):
        return sha(req.cookies["zfxx_session"])
    if not value.startswith("Bearer ") or len(value)>200:
        fail(401,"请先登录。")
    return sha(value[7:])

def member(c, req, permission=None, qualified=False, lock=False):
    token=one_session(c, token_digest(req))
    if not token or token.expires<=d.now():
        fail(401,"会话已失效，请重新登录。")
    m=d.current_member(c,token.member_id,lock)
    doc=agreement()
    if not m or not m.active or m.agreement_hash!=doc["hash"] or token.agreement_hash!=doc["hash"] or m.agreement_version!=doc["version"]:
        fail(401,"成员资格或协议已更新，请重新登录。")
    if c.scalar(select(d.phone_proofs.c.phone_hash).where(d.phone_proofs.c.session_id==token.id)) != phone_anchor(m):
        binding_proof(c,token.id,m)
    if m.permissions and not token.mfa:
        fail(401,"管理操作须重新完成双因素认证。")
    if permission and (permission not in m.permissions.split() or not token.mfa):
        fail(403,"当前账户没有此项管理权限。")
    if qualified and not public_member(m)["qualified"]:
        fail(403,"请先取得当前周期的共享资格。")
    return m

def one_session(c, digest):
    return d.one(c,select(d.sessions).where(d.sessions.c.id==digest))

def manage_session_limit(c,member_id):
    cap=max(1,min(20,int(os.getenv("ZFXX_MAX_SESSIONS","5"))))
    c.execute(delete(d.sessions).where(d.sessions.c.member_id==member_id,d.sessions.c.expires<=d.now()))
    # Member row is locked by login. Newer ceremonies displace the oldest device.
    old=list(c.scalars(select(d.sessions.c.id).where(d.sessions.c.member_id==member_id)
            .order_by(d.sessions.c.expires.desc(),d.sessions.c.id.desc()).offset(cap-1)))
    if old:
        c.execute(delete(d.sessions).where(d.sessions.c.id.in_(old)))

def points(c, member_id, delta, reason, reference):
    if not d.insert_once(c,d.ledger,dict(id=d.uid(), member_id=member_id,delta=delta,
            reason=reason,reference=reference,created=d.now()),["reference"]):
        return False
    result=c.execute(update(d.members).where(d.members.c.id==member_id,
        d.members.c.points+delta>=0).values(points=d.members.c.points+delta))
    if result.rowcount!=1:
        fail(409,"积分不足。")
    return True

def limit(key, max_count, seconds):
    key=sealed_hash("rate:"+key)
    stamp=d.now()
    with d.transaction() as c:
        d.insert_once(c,d.limits,dict(id=key,count=0,until=stamp+seconds),["id"])
        item=d.one(c,select(d.limits).where(d.limits.c.id==key).with_for_update())
        count=1 if item.until<=stamp else item["count"]+1
        until=stamp+seconds if item.until<=stamp else item.until
        if count>max_count:
            fail(429,"操作过于频繁，请稍后重试。")
        c.execute(update(d.limits).where(d.limits.c.id==key).values(count=count,until=until))

LABELS={"web":"网页","wechat":"微信小程序","ios":"iOS","android":"Android"}
def configured_appid():
    appid=os.getenv("ZFXX_WECHAT_APPID","").strip()
    if not appid:
        fail(503,"运营方尚未配置微信小程序。")
    return appid

def ip(req):
    return req.client.host if req.client else "unknown"

def phone_anchor(m):
    return sealed_hash("sms-member:"+m.id+":"+m.phone)

def binding_proof(c,session_id,m):
    row=d.one(c,select(d.proofs.c.channel,d.bindings.c.id,d.bindings.c.identity_hash)
        .join(d.bindings,d.bindings.c.id==d.proofs.c.binding_id).where(
        d.proofs.c.session_id==session_id,d.bindings.c.member_id==m.id,
        d.bindings.c.appid==os.getenv("ZFXX_WECHAT_APPID",""),
        d.proofs.c.anchor_hash==d.bindings.c.identity_hash))
    if not row:
        if c.scalar(select(d.phone_proofs.c.phone_hash).where(d.phone_proofs.c.session_id==session_id))==phone_anchor(m):
            fail(403,"确认其他设备须先在小程序验证并绑定微信身份。")
        fail(401,"微信绑定凭证已失效，请通过小程序重新验证。")
    return row

def verify_mfa(c,m,entered):
    if not m.permissions:
        return False
    step=d.now()//30
    valid=[]
    if isinstance(entered,str) and re.fullmatch(r"\d{6}",entered) and m.mfa:
        otp=pyotp.TOTP(d.cipher.decrypt(m.mfa).decode())
        valid=[s for s in (step-1,step,step+1) if s>m.totp_step and hmac.compare_digest(entered,otp.at(s*30))]
    if not valid:
        fail(403,"管理账户须提供有效且未使用的动态口令；请等待认证器刷新后重试。")
    c.execute(update(d.members).where(d.members.c.id==m.id).values(totp_step=max(valid)))
    return True

def issue_session(c,m,doc,binding,channel,mfa,label=None):
    raw=secrets.token_urlsafe(40)
    sid=sha(raw)
    manage_session_limit(c,m.id)
    c.execute(d.sessions.insert().values(id=sid,member_id=m.id,mfa=mfa,
                agreement_hash=doc["hash"],expires=d.now()+(7200 if m.permissions else 86400)))
    c.execute(d.devices.insert().values(id=d.uid(),session_id=sid,label=label or LABELS[channel],created=d.now()))
    if binding is None:
        c.execute(d.phone_proofs.insert().values(session_id=sid,phone_hash=phone_anchor(m)))
    else:
        c.execute(d.proofs.insert().values(session_id=sid,binding_id=binding.id,anchor_hash=binding.identity_hash,channel=channel))
    return dict(token=raw,user=public_member(m))

def web_session_response(result,req):
    response=JSONResponse({"user":result["user"]})
    response.set_cookie("zfxx_session",result["token"],httponly=True,samesite="strict",
                        secure=d.PROD or req.url.scheme=="https",path="/api",
                        max_age=7200 if result["user"]["permissions"] else 86400)
    return response

def consume_wechat_code(c,appid,code):
    stamp=d.now()
    c.execute(delete(d.codes_used).where(d.codes_used.c.expires<=stamp))
    if not d.insert_once(c,d.codes_used,dict(id=sealed_hash("wx-code:"+appid+":"+code),expires=stamp+600),["id"]):
        fail(403,"微信登录凭据已使用，请重新登录。")

def attach_wechat(c,m,appid,openid,anchor):
    binding=d.one(c,select(d.bindings).where(d.bindings.c.member_id==m.id))
    if binding and (binding.identity_hash!=anchor or binding.appid!=appid):
        fail(403,"此会员已有不同的微信绑定，请联系协会。")
    if not binding:
        if m.openid and (m.openid!=openid or os.getenv("ZFXX_LEGACY_WECHAT_APPID")!=appid):
            fail(403,"旧版微信身份需由协会核验原小程序 AppID 后迁移。")
        legacy_owner=d.one(c,select(d.members.c.id).where(d.members.c.openid==openid))
        if legacy_owner and legacy_owner.id!=m.id:
            fail(403,"此微信身份已关联另一实名成员。")
        c.execute(d.bindings.insert().values(id=d.uid(),member_id=m.id,appid=appid,identity_hash=anchor,created=d.now()))
        binding=d.one(c,select(d.bindings).where(d.bindings.c.member_id==m.id))
        d.audit_event(c,m.id,"bind-wechat",m.id)
    return binding

def activate(c,m,doc,method):
    values={}
    first=not m.cycle_start
    renew=bool(m.cycle_end<=d.now() and m.renewal_ready)
    auth_ref=d.audit_event(c,m.id,"identity-verified",m.id,method)
    if first or renew or m.agreement_hash!=doc["hash"] or m.agreement_version!=doc["version"]:
        d.insert_once(c,d.legal_versions,dict(version=doc["version"],digest=doc["hash"],
            body=doc["text"],privacy=doc["privacy"],created=d.now()),["version"])
        version_hash=c.scalar(select(d.legal_versions.c.digest).where(
                              d.legal_versions.c.version==doc["version"]))
        if version_hash!=doc["hash"]:
            fail(409,"协议正文已变更，运营方须发布新版本。")
        d.insert_once(c,d.legal_digests,dict(version=doc["version"],body_hash=doc["agreementHash"],
                                             privacy_hash=doc["privacyHash"]),["version"])
        values.update(agreement_version=doc["version"],agreement_hash=doc["hash"])
        stamp=d.now()
        c.execute(d.consents.insert().values(id=d.uid(),member_id=m.id,version=doc["version"],
            digest=doc["hash"],method=method,created=stamp,auth_ref=auth_ref))
        if first or renew:
            values.update(cycle_start=stamp,cycle_end=d.three_years(stamp),
                          renewal_ready=False,qualified=False)
    if first:
        points(c,m.id,100,"首次开通赠分","activation:"+m.id)
    if values:
        c.execute(update(d.members).where(d.members.c.id==m.id).values(**values))
    return d.current_member(c,m.id)

def login(body,req):
    doc=check_agreement(body)
    appid=configured_appid()
    code=clean(body.get("code"),255,"微信登录凭据")
    phone_code=clean(body.get("phoneCode","") or "",255,"微信手机号授权",False)
    limit("wx-login-ip:"+ip(req),90,300)
    phone,openid=wechat(code,phone_code)
    anchor=sealed_hash("wx-identity:"+appid+":"+openid)
    limit("wx-login-account:"+anchor,20,300)
    method="wechat"
    with d.transaction() as c:
        known=d.one(c,select(d.bindings.c.member_id).where(d.bindings.c.identity_hash==anchor))
        if known:
            m=d.current_member(c,known.member_id,True)
            if phone and m.phone!=phone:
                fail(403,"微信授权手机号与实名名单不匹配。")
        elif not phone:
            fail(428,"首次绑定须由本人在小程序授权协会名单内的手机号。")
        else:
            m=d.one(c,select(d.members).where(d.members.c.phone==phone).with_for_update())
        if not m or not m.active:
            fail(403,"身份验证失败或不在协会有效名单中。")
        consume_wechat_code(c,appid,code)
        binding=attach_wechat(c,m,appid,openid,anchor)
        mfa=verify_mfa(c,m,body.get("totp"))
        m=activate(c,m,doc,method)
        return issue_session(c,m,doc,binding,"wechat",mfa)

_access_lock=threading.Lock()
_access_cache={"value":"","expires":0,"appid":""}
class _NoWechatRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def _wechat_call(path,params=None,payload=None):
    # Provider-mandated secret query parameters must never reach request logging or redirected hosts.
    url="https://api.weixin.qq.com"+path
    if params:
        url+="?"+urllib.parse.urlencode(params)
    body=json.dumps(payload).encode() if payload is not None else None
    request=urllib.request.Request(url,data=body,headers={"Content-Type":"application/json"})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoWechatRedirect())
    try:
        with opener.open(request,timeout=10) as result:
            raw=result.read(65537)
        if len(raw)>65536:
            raise ValueError()
        decoded=json.loads(raw)
        if not isinstance(decoded,dict):
            raise ValueError()
        return decoded
    except urllib.error.HTTPError as exc:
        exc.close()
        fail(503,"微信服务暂不可用，请稍后重试。")
    except (OSError,ValueError):
        fail(503,"微信服务暂不可用，请稍后重试。")
def wechat(login_code, phone_code):
    appid=os.getenv("ZFXX_WECHAT_APPID")
    secret=os.getenv("ZFXX_WECHAT_SECRET")
    if not appid or not secret:
        fail(503,"运营方尚未配置正式微信小程序凭据。")
    identity=_wechat_call("/sns/jscode2session",params={"appid":appid,"secret":secret,
                          "js_code":login_code,"grant_type":"authorization_code"})
    openid=identity.get("openid")
    if identity.get("errcode",0)!=0 or not isinstance(openid,str) or not 1<=len(openid)<=128:
        fail(403,"微信登录凭据无效，请重新授权。")
    if not phone_code:
        return None,openid
    with _access_lock:
        if _access_cache["expires"]<=d.now() or _access_cache["appid"]!=appid:
            result=_wechat_call("/cgi-bin/stable_token",payload={"grant_type":"client_credential",
                                "appid":appid,"secret":secret})
            if not result.get("access_token") or not isinstance(result["access_token"],str) or type(result.get("expires_in"))!=int:
                fail(503,"微信服务认证失败，请联系运营方。")
            _access_cache.update(value=result["access_token"],appid=appid,
                                 expires=d.now()+result["expires_in"]-180)
        access=_access_cache["value"]
    result=_wechat_call("/wxa/business/getuserphonenumber",params={"access_token":access},payload={"code":phone_code})
    info=result.get("phone_info") or {}
    if (result.get("errcode")!=0 or not isinstance(info,dict) or
        not isinstance(info.get("watermark"),dict) or info["watermark"].get("appid")!=appid or
        str(info.get("countryCode"))!="86"):
        fail(403,"微信手机号核验失败，请重新授权。")
    return phone_number(info.get("purePhoneNumber")),openid

