from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException
from starlette.concurrency import run_in_threadpool

from . import admin, auth, content, db as d, feedback, gateway, library, phone, wechat_transfer

@asynccontextmanager
async def lifespan(app):
    d.init()
    with d.transaction() as c:
        auth.sync_chief(c)
    yield

app=FastAPI(title="浙服新享",docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)

@app.exception_handler(HTTPException)
async def http_error(request,exc):
    if request.url.path.startswith("/api/admin/model"):
        await run_in_threadpool(gateway.audit_config_failure,request,exc.status_code)
    return JSONResponse({"error":exc.detail},status_code=exc.status_code)

@app.exception_handler(RequestValidationError)
async def invalid(request,exc):
    return JSONResponse({"error":"请求字段、文件或页码格式有误。"},status_code=422)

@app.exception_handler(IntegrityError)
async def conflict(request,exc):
    return JSONResponse({"error":"数据已更新，请刷新后重试。"},status_code=409)

@app.exception_handler(content.Busy)
async def busy(request,exc):
    return JSONResponse({"error":"图文服务繁忙，请稍后重试。"},status_code=503,headers={"Retry-After":"3"})

@app.exception_handler(Exception)
async def unexpected(request,exc):
    return JSONResponse({"error":"服务暂时无法完成请求。"},status_code=500)

class RequestBounds:
    def __init__(self,app):
        self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["method"] in {"GET","HEAD","OPTIONS"}:
            return await self.app(scope,receive,send)
        path=scope["path"]
        upload=path=="/api/assets/upload" or (path.startswith("/api/assets/") and path.endswith("/resubmit/upload"))
        limit=11*1024*1024 if upload else 3*1024*1024
        chunks=bytearray()
        while True:
            event=await receive()
            if event["type"]=="http.disconnect":
                return
            chunks.extend(event.get("body",b""))
            if len(chunks)>limit:
                message="文件或上传信息过大，每份文件最多 10 MiB，请压缩或拆分后提交。" if upload else "请求内容超过大小限制。"
                return await JSONResponse({"error":message},413)(scope,receive,send)
            if not event.get("more_body"):
                break
        sent=False
        async def buffered():
            nonlocal sent
            if sent:
                return await receive()
            sent=True
            return {"type":"http.request","body":bytes(chunks),"more_body":False}
        return await self.app(scope,buffered,send)

app.add_middleware(RequestBounds)

@app.middleware("http")
async def headers_and_origin(req:Request,call_next):
    is_web=req.headers.get("x-zfxx-client")=="web"
    if req.url.path.startswith("/api/") and req.method not in {"GET","HEAD","OPTIONS"}:
        if req.cookies.get("zfxx_session") or req.cookies.get(wechat_transfer.COOKIE) or is_web:
            origin=req.headers.get("origin","")
            if origin!=f"{req.url.scheme}://{req.url.netloc}":
                return JSONResponse({"error":"浏览器请求来源无效。"},403)
        if d.PROD and req.url.scheme!="https":
            return JSONResponse({"error":"生产接口须通过 HTTPS 访问。"},403)
    response=await call_next(req)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="same-origin"
    response.headers["X-Frame-Options"]="DENY"
    if req.url.path.startswith("/api/"):
        response.headers["Cache-Control"]="no-store"
    return response

@app.get("/api/health")
def health():
    with d.engine.connect() as c:
        c.execute(text("SELECT 1"))
    return {"status":"ok"}

@app.get("/api/agreement")
def agreement():
    return auth.agreement()

@app.post("/api/auth/login")
def login():
    auth.fail(410,"旧登录入口已停用，请使用短信验证码或微信登录。")

@app.post("/api/auth/wechat")
def wechat(body:dict,req:Request):
    if req.headers.get("x-zfxx-client","wechat")!="wechat":
        auth.fail(403,"请在小程序验证微信身份，或发起跨设备登录。")
    return auth.login(body,req)

@app.post("/api/auth/logout")
def logout(req:Request):
    if req.headers.get("authorization") or req.cookies.get("zfxx_session"):
        digest=auth.token_digest(req)
        with d.transaction() as c:
            c.execute(delete(d.sessions).where(d.sessions.c.id==digest))
    response=JSONResponse({"ok":True})
    response.delete_cookie("zfxx_session",path="/api",httponly=True,samesite="strict",secure=d.PROD or req.url.scheme=="https")
    return response

@app.get("/api/me")
def me(req:Request):
    with d.engine.connect() as c:
        return auth.public_member(auth.member(c,req))

@app.get("/api/agreements/mine")
def agreement_history(req:Request):
    with d.engine.connect() as c:
        m=auth.member(c,req)
        rows=c.execute(select(d.consents,d.legal_versions.c.body,d.legal_versions.c.privacy)
            .outerjoin(d.legal_versions,(d.legal_versions.c.version==d.consents.c.version)&
                                         (d.legal_versions.c.digest==d.consents.c.digest))
            .where(d.consents.c.member_id==m.id).order_by(d.consents.c.created.desc())).mappings()
        return {"items":[dict(id=r.id,version=r.version,hash=r.digest,signedAt=r.created,
            method=r.method,authRef=r.auth_ref,text=r.body or "",privacy=r.privacy or "",
            agreementHash=auth.sha(r.body) if r.body else None,
            privacyHash=auth.sha(r.privacy) if r.privacy else None) for r in rows]}

@app.get("/api/ledger")
def ledger(req:Request):
    with d.engine.connect() as c:
        m=auth.member(c,req)
        rows=c.execute(select(d.ledger).where(d.ledger.c.member_id==m.id)
                       .order_by(d.ledger.c.created.desc(),d.ledger.c.id)).mappings()
        return {"items":[dict(delta=row.delta,reason=row.reason,createdAt=row.created,id=row.id)
                         for row in rows]}

@app.get("/api/sessions")
def sessions(req:Request):
    with d.transaction() as c:
        m=auth.member(c,req,lock=True)
        rows=c.execute(select(d.sessions,d.devices.c.id.label("device_id"),
            d.devices.c.label,d.devices.c.created)
            .outerjoin(d.devices,d.devices.c.session_id==d.sessions.c.id)
            .where(d.sessions.c.member_id==m.id,d.sessions.c.expires>d.now(),
                   select(d.proofs.c.session_id).where(d.proofs.c.session_id==d.sessions.c.id).exists() |
                   select(d.phone_proofs.c.session_id).where(d.phone_proofs.c.session_id==d.sessions.c.id).exists())
            .order_by(d.sessions.c.expires.desc())).mappings().all()
        items=[]
        current=auth.token_digest(req)
        for row in rows:
            handle=row.device_id
            created=row.created or row.expires-(7200 if row.mfa else 86400)
            label=row.label or "会员客户端"
            if not handle:
                handle=d.uid()
                c.execute(d.devices.insert().values(id=handle,session_id=row.id,label=label,created=created))
            items.append(dict(id=handle,label=label,current=row.id==current,createdAt=created,expiresAt=row.expires))
        return {"items":items}

@app.post("/api/sessions/{handle}/revoke")
def revoke_session(handle:str,req:Request):
    with d.transaction() as c:
        m=auth.member(c,req,lock=True)
        session_id=c.scalar(select(d.devices.c.session_id).join(d.sessions,
            d.sessions.c.id==d.devices.c.session_id).where(d.devices.c.id==handle,d.sessions.c.member_id==m.id))
        if not session_id:
            auth.fail(404,"未找到本人设备会话。")
        c.execute(delete(d.sessions).where(d.sessions.c.id==session_id))
        d.audit_event(c,m.id,"revoke-device",handle)
        return {"revoked":True}

app.include_router(library.router)
app.include_router(wechat_transfer.router)
app.include_router(phone.router)
app.include_router(feedback.router)
app.include_router(gateway.router)
app.include_router(admin.router)
web=d.ROOT.parent/"web"
if web.is_dir():
    app.mount("/",StaticFiles(directory=web,html=True),name="web")

