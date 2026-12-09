"""Roster-bound SMS challenges. Only the provider adapter sees the generated OTP."""
import hmac
import json
import os
import re
import secrets
from urllib.parse import urlsplit

import httpx

from fastapi import APIRouter, Request
from sqlalchemy import delete, select, update
from tencentcloud.common.credential import Credential
from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
from tencentcloud.common.profile.client_profile import ClientProfile
from tencentcloud.common.profile.http_profile import HttpProfile
from tencentcloud.sms.v20210111 import models, sms_client

from . import auth, db as d

router = APIRouter(prefix="/api/auth/phone")
LIFETIME = 300
RESEND = 60
ATTEMPTS = 5


def sms_sender():
    provider = os.getenv("ZFXX_SMS_PROVIDER","").strip()
    if provider=="https-gateway":
        return gateway_sender()
    if provider=="tencent":
        return tencent_sender()
    auth.fail(503,"运营方尚未配置短信登录，请联系协会或选择微信登录。")


def gateway_sender():
    url = os.getenv("ZFXX_SMS_GATEWAY_URL","").strip()
    token = os.getenv("ZFXX_SMS_GATEWAY_TOKEN","").strip()
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        port = parsed.port
        labels = host.split(".")
        valid_host = (len(labels)>=2 and len(host)<=253 and not labels[-1].isdigit()
            and labels[-1] not in {"localhost","local"} and
            all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",label) for label in labels))
        valid = (url.isascii() and not any(ord(ch)<=32 or ch in "\\#" for ch in url)
            and parsed.scheme=="https" and valid_host and parsed.username is None and
            not parsed.query and port!=0 and re.fullmatch("[!-~]{1,4096}",token))
    except ValueError:
        valid = False
    if not valid:
        auth.fail(503,"运营方尚未配置有效的 HTTPS 短信网关域名和认证凭据。")

    def send(number,code):
        payload = dict(phone="+86"+number,code=code,expiresIn=LIFETIME,purpose="member-login")
        try:
            with httpx.Client(follow_redirects=False,trust_env=False,timeout=8) as client:
                with client.stream("POST",url,headers={"Authorization":"Bearer "+token},json=payload) as reply:
                    if reply.is_success:
                        data = bytearray()
                        for part in reply.iter_bytes(chunk_size=8192):
                            data.extend(part)
                            if len(data)>8192:
                                break
                        if len(data)<=8192:
                            ack = json.loads(data)
                            if isinstance(ack,dict) and ack.get("accepted") is True:
                                return
        except (httpx.HTTPError,ValueError,RecursionError):
            pass
        auth.fail(503,"短信网关暂时未能受理，请稍后重试。")
    return send


def tencent_sender():
    settings = {k: os.getenv("ZFXX_SMS_"+k, "").strip() for k in
                ("SECRET_ID","SECRET_KEY","APP_ID","TEMPLATE_ID","SIGN_NAME")}
    if not all(settings.values()):
        auth.fail(503, "运营方尚未配置短信登录，请联系协会或选择微信登录。")
    http = HttpProfile()
    http.endpoint = "sms.tencentcloudapi.com"
    http.reqTimeout = 8
    profile = ClientProfile(httpProfile=http)
    credential = Credential(settings["SECRET_ID"], settings["SECRET_KEY"])
    client = sms_client.SmsClient(credential, os.getenv("ZFXX_SMS_REGION", "ap-guangzhou"), profile)

    def send(phone, code):
        request = models.SendSmsRequest()
        request.PhoneNumberSet = ["+86"+phone]
        request.SmsSdkAppId = settings["APP_ID"]
        request.SignName = settings["SIGN_NAME"]
        request.TemplateId = settings["TEMPLATE_ID"]
        request.TemplateParamSet = [code]
        try:
            response = client.SendSms(request)
        except (TencentCloudSDKException, OSError):
            auth.fail(503, "短信服务暂时未能受理，请稍后重试。")
        result = response.SendStatusSet or []
        if len(result) != 1 or result[0].Code != "Ok" or result[0].PhoneNumber != "+86"+phone:
            auth.fail(503, "短信服务暂时未能受理，请稍后重试。")
    return send


def channel(req):
    tag = req.headers.get("x-zfxx-client","")
    if tag not in auth.LABELS:
        auth.fail(422, "请选择当前登录设备渠道。")
    return tag


def otp_hash(challenge, phone, code):
    return auth.sealed_hash("sms-code:"+challenge+":"+phone+":"+code)


@router.post("/send")
def send_code(body:dict, req:Request):
    tag = channel(req)
    doc = auth.check_agreement(body)
    number = auth.phone_number(body.get("phone"))
    sender = sms_sender()
    phone_hash = auth.sealed_hash("sms-destination:"+number)
    auth.limit("sms-send-ip:"+auth.ip(req), 30, 600)
    auth.limit("sms-cooldown:"+phone_hash, 1, RESEND)
    auth.limit("sms-send-day:"+phone_hash, 8, 86400)
    challenge = secrets.token_urlsafe(32)
    challenge_hash = auth.sha(challenge)
    code = f"{secrets.randbelow(1000000):06d}"
    expires = d.now()+LIFETIME
    with d.transaction() as c:
        c.execute(delete(d.phone_decoys).where(d.phone_decoys.c.expires<=d.now()))
        c.execute(delete(d.phone_decoys).where(d.phone_decoys.c.phone_hash==phone_hash))
        m = d.one(c,select(d.members).where(d.members.c.phone==number).with_for_update())
        eligible = bool(m and m.active)
        if eligible:
            c.execute(delete(d.otps).where(d.otps.c.member_id==m.id))
            c.execute(d.otps.insert().values(member_id=m.id,digest=otp_hash(challenge,number,code),
                                             expires=expires,attempts=0))
            c.execute(d.phone_challenges.insert().values(id=challenge_hash,member_id=m.id,
                phone_hash=phone_hash,agreement_version=doc["version"],agreement_hash=doc["hash"],
                channel=tag,sent=False))
        else:
            # Match the public response and guess limit without contacting an unlisted phone.
            c.execute(d.phone_decoys.insert().values(id=challenge_hash,phone_hash=phone_hash,
                                                     expires=expires,attempts=0,channel=tag))
    if eligible:
        # Requests for unlisted numbers send nothing, so they must not be able to use up this budget.
        auth.limit("sms-send-total", int(os.getenv("ZFXX_SMS_DAILY_LIMIT","1000")), 86400)
        sender(number,code)
        with d.transaction() as c:
            # Acquire the same member lock used for replacement and redemption.
            d.current_member(c,m.id,True)
            marked=c.execute(update(d.phone_challenges).where(d.phone_challenges.c.id==challenge_hash)
                             .values(sent=True))
            if marked.rowcount:
                c.execute(update(d.otps).where(d.otps.c.member_id==m.id).values(expires=d.now()+LIFETIME))
    return {"challengeId":challenge,"expiresIn":LIFETIME,"resendAfter":RESEND}


def expired():
    auth.fail(410, "短信验证码已失效，请重新获取。")


def live_challenge(c, challenge_hash, number, tag, doc):
    owner = c.scalar(select(d.phone_challenges.c.member_id).where(d.phone_challenges.c.id==challenge_hash))
    if not owner:
        expired()
    m = d.current_member(c,owner,True)
    row = d.one(c,select(d.phone_challenges,d.otps.c.attempts,d.otps.c.expires,d.otps.c.digest)
                .join(d.otps,d.otps.c.member_id==d.phone_challenges.c.member_id)
                .where(d.phone_challenges.c.id==challenge_hash))
    if not (m and m.active and m.phone==number and row and row.sent and row.channel==tag and
            row.expires>d.now() and hmac.compare_digest(row.phone_hash,auth.sealed_hash("sms-destination:"+number))):
        expired()
    if row.agreement_version!=doc["version"] or row.agreement_hash!=doc["hash"]:
        auth.fail(409,"协议已更新，请重新确认并获取验证码。")
    return m,row


def check_attempt(challenge, number, code, tag, doc):
    challenge_hash = auth.sha(challenge)
    with d.transaction() as c:
        decoy = d.one(c,select(d.phone_decoys).where(d.phone_decoys.c.id==challenge_hash).with_for_update())
        if decoy:
            if (decoy.expires<=d.now() or decoy.attempts>=ATTEMPTS or decoy.channel!=tag or
                decoy.phone_hash!=auth.sealed_hash("sms-destination:"+number)):
                expired()
            c.execute(update(d.phone_decoys).where(d.phone_decoys.c.id==challenge_hash)
                      .values(attempts=decoy.attempts+1))
            matches = False
        else:
            m,row = live_challenge(c,challenge_hash,number,tag,doc)
            if row.attempts>=ATTEMPTS:
                expired()
            c.execute(update(d.otps).where(d.otps.c.member_id==m.id).values(attempts=row.attempts+1))
            matches = hmac.compare_digest(row.digest, otp_hash(challenge,number,code))
    if not matches:
        auth.fail(403, "短信验证码错误，请检查后重试。")


@router.post("/login")
def login(body:dict, req:Request):
    tag = channel(req)
    doc = auth.check_agreement(body)
    number = auth.phone_number(body.get("phone"))
    challenge = auth.clean(body.get("challengeId"),128,"短信验证请求")
    code = body.get("code")
    if not isinstance(code,str) or not re.fullmatch("[0-9]{6}",code):
        auth.fail(422,"请输入六位短信验证码。")
    wx_code = auth.clean(body.get("wechatCode",""),255,"微信登录凭据",False)
    if wx_code and tag!="wechat":
        auth.fail(422,"请在微信小程序验证微信身份。")
    auth.limit("sms-login-ip:"+auth.ip(req),120,300)
    # Keyed by the challenge so that guesses made without it cannot lock the number's owner out.
    auth.limit("sms-login-challenge:"+auth.sha(challenge),30,300)
    check_attempt(challenge,number,code,tag,doc)
    if wx_code:
        appid = auth.configured_appid()
        _,openid = auth.wechat(wx_code,"")
    with d.transaction() as c:
        # A resend, a concurrent redemption, a roster update or a revocation may happen during WeChat I/O.
        m,row = live_challenge(c,auth.sha(challenge),number,tag,doc)
        binding = None
        if wx_code:
            auth.consume_wechat_code(c,appid,wx_code)
            anchor = auth.sealed_hash("wx-identity:"+appid+":"+openid)
            owner = c.scalar(select(d.bindings.c.member_id).where(d.bindings.c.identity_hash==anchor))
            if owner and owner!=m.id:
                auth.fail(403,"此微信身份已绑定其他会员，请联系协会核查。")
            binding = auth.attach_wechat(c,m,appid,openid,anchor)
        mfa = auth.verify_mfa(c,m,body.get("totp"))
        m = auth.activate(c,m,doc,"sms-wechat" if binding else "sms")
        name = auth.LABELS[tag]
        if tag=="web" and body.get("client") in ("android","ios"):
            name = auth.LABELS[body["client"]]+" 网页"
        result = auth.issue_session(c,m,doc,binding,tag,mfa,label=name+" · 短信验证")
        c.execute(delete(d.otps).where(d.otps.c.member_id==m.id))
    return auth.web_session_response(result,req) if tag=="web" else result
