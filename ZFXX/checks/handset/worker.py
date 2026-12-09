"""Only invoked through the isolated launcher. This module has no import-time test hooks."""
from contextlib import asynccontextmanager
from pathlib import Path
import os
import sys

HERE=Path(__file__).resolve().parent
HOST="127.0.0.1"
PORT=8587

def check_isolation():
    from .__main__ import PROFILE,TAG
    root=Path(os.environ.get("ZFXX_DATA_DIR","")).absolute()
    expected="sqlite:///"+(root/"usb-fixture.sqlite3").as_posix()
    if (os.environ.get("ZFXX_ENV")!="handset-isolated" or os.environ.get("ZFXX_DATABASE_URL")!=expected or
        os.environ.get("ZFXX_WECHAT_APPID")!=PROFILE or "ZFXX_MASTER_KEY" in os.environ or
        not (root/TAG).is_file() or (root/TAG).read_text("ascii")!=PROFILE):
        raise RuntimeError("拒绝使用非联调环境。请从 python -m checks.handset 启动。")
    if any(x.startswith("server.") for x in sys.modules):
        raise RuntimeError("必须从未导入正式服务的新进程启动。")

def block_outbound(event,args):
    if event=="socket.connect":
        raise PermissionError("USB 联调只接受入站请求，不能主动连接本机或外部服务。")
    if event=="socket.getaddrinfo" and args[0] not in {"localhost","127.0.0.1","::1",None}:
        raise PermissionError("USB 联调禁止外部 DNS 查询。")

def build_app():
    check_isolation()
    from fastapi import FastAPI,HTTPException,Request
    from fastapi.responses import FileResponse,HTMLResponse,JSONResponse
    from starlette.exceptions import HTTPException as StarletteException
    from server import auth,content,db as d,phone,wechat_transfer
    from server.app import app as main
    from . import fixtures as f

    auth.wechat=f.wechat
    content.chat=f.chat
    mini_tokens={}
    mailbox={}

    def deliver_fixture(number,code):
        if number not in {member[0] for member in f.IDENTITIES.values()}:
            auth.fail(403,"仅使用已登记的虚构手机号。")
        with f.lock:
            mailbox[number]=(code,d.now()+phone.LIFETIME)
    phone.sms_sender=lambda: deliver_fixture

    @asynccontextmanager
    async def lifespan(app):
        # Install after asyncio creates its private Windows wake-up socket pair.
        sys.addaudithook(block_outbound)
        async with main.router.lifespan_context(main):
            f.seed()
            yield

    app=FastAPI(title="USB 真机隔离联调",openapi_url=None,docs_url=None,redoc_url=None,lifespan=lifespan)

    @app.exception_handler(StarletteException)
    async def errors(req,exc):
        return JSONResponse({"error":str(exc.detail)},status_code=exc.status_code)

    @app.middleware("http")
    async def locality(req:Request,next_handler):
        allowed_hosts={"127.0.0.1:8587","localhost:8587"}
        origin=req.headers.get("origin")
        if not req.client or req.client.host not in {"127.0.0.1","::1"} or req.headers.get("host") not in allowed_hosts:
            return JSONResponse({"error":"仅限本机 USB 回环连接。"},403)
        if req.method not in {"GET","HEAD"} and origin!="http://"+req.headers["host"]:
            return JSONResponse({"error":"请求来源与联调页面不一致。"},403)
        if req.method=="POST" and req.url.path=="/api/admin/members":
            return JSONResponse({"error":"USB 联调名单固定为三个虚构身份。"},403)
        if req.url.path=="/api/admin/model/test" and req.method=="POST":
            try:
                body=await req.json()
                if not isinstance(body,dict) or body.get("key","") not in {"",f.MODEL_KEY} or body.get("model") not in f.MODELS:
                    return JSONResponse({"error":"此处只可使用页面说明中的虚构模型与联调密钥。"},422)
            except (ValueError,TypeError):
                return JSONResponse({"error":"请求格式有误。"},422)
        response=await next_handler(req)
        response.headers["Cache-Control"]="no-store"
        response.headers["X-Frame-Options"]="SAMEORIGIN" if req.url.path=="/__handset/inbox" else "DENY"
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Referrer-Policy"]="no-referrer"
        return response

    @app.get("/")
    def start():
        return FileResponse(HERE/"index.html",media_type="text/html")

    @app.get("/__handset/lab.js")
    def script():
        return FileResponse(HERE/"lab.js",media_type="application/javascript")

    @app.get("/__handset/status")
    def status():
        return {"mode":"handset-test"}

    @app.get("/__handset/inbox")
    def inbox():
        rows=[]
        with f.lock,d.engine.connect() as c:
            for identity,(number,name,role) in f.IDENTITIES.items():
                code,expires=mailbox.get(number,("",0))
                otp=""
                m=d.current_member(c,"usb-fixture-"+identity)
                if role=="admin" and m:
                    try:
                        otp=" · 虚构认证器 "+f.otp_for(m)
                    except HTTPException:
                        otp=" · 等待认证器刷新"
                message="短信 "+code if expires>d.now() else "暂无有效短信"
                rows.append(f"<p>{name}<br>{number} · {message}{otp}</p>")
        return HTMLResponse('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{font:1rem/1.6 system-ui;color:#163d30}p{border-top:1px solid #ddd}</style><h3>本机虚构短信收件箱</h3>仅限 USB 联调。刷新可查看本次进程受理的测试短信。'
                            + "".join(rows)+'<a href="/__handset/inbox">刷新收件箱</a></html>')

    @app.get("/__handset/sample")
    def sample():
        return dict(title=f.TITLE,summary=f.SUMMARY,type="资料",content=f.CONTENT,question=f.QUESTION)

    @app.get("/index.html")
    def normal_site():
        original=(d.ROOT.parent/"web"/"index.html").read_text("utf-8-sig")
        banner='<aside style="padding:.5rem 1rem;background:#fff3d7;color:#362600;text-align:center;font:15px system-ui"><strong>USB 虚构数据联调</strong> · <a href="/">切换身份或提交样例</a><details><summary>查看虚构短信与动态口令</summary><iframe style="border:0;width:100%;height:19em" title="虚构短信收件箱" src="/__handset/inbox" loading="lazy"></iframe></details></aside>'
        return HTMLResponse(original.replace("<body>","<body>"+banner,1))

    def as_mini(req,token):
        replacement=[(k,v) for k,v in req.scope["headers"] if k not in (b"authorization",b"cookie")]
        replacement.append((b"authorization",("Bearer "+token).encode("ascii")))
        return Request(dict(req.scope,headers=replacement))

    @app.post("/__handset/mini")
    def synthetic_identity(req:Request,body:dict):
        auth.check_agreement(body)
        identity=body.get("identity")
        if not isinstance(identity,str) or identity not in f.IDENTITIES or body.get("trial") is not True:
            auth.fail(403,"请主动勾选仅使用虚构数据并选择联调身份。")
        mid="usb-fixture-"+identity
        with f.lock:
            token=mini_tokens.get(identity)
            if token:
                try:
                    with d.engine.connect() as c:
                        m,_,_=wechat_transfer.mini(c,as_mini(req,token))
                        if m.id==mid and not m.renewal_ready:
                            return {"token":token,"user":auth.public_member(m)}
                except HTTPException:
                    pass
            with d.engine.connect() as c:
                m=d.current_member(c,mid)
                totp=f.otp_for(m,login=True)
            code,phone_code=f.issue(identity)
            try:
                result=auth.login(dict(accepted=True,agreementVersion=body["agreementVersion"],code=code,
                                       phoneCode=phone_code,totp=totp),req)
            finally:
                f.issued.pop(code,None)
            mini_tokens[identity]=result["token"]
            return result

    @app.get("/__handset/otp")
    def demo_authenticator(req:Request):
        with d.engine.connect() as c:
            m,_,_=wechat_transfer.mini(c,req)
            if m.role!="admin":
                auth.fail(403,"动态口令仅供测试管理员使用。")
            return {"totp":f.otp_for(m)}

    app.mount("/",main)
    return app

def main():
    if sys.argv[1:] not in (["--self-test"],["--serve"]):
        raise SystemExit("请运行 python -m checks.handset")
    app=build_app()
    if sys.argv[1]=="--self-test":
        import asyncio
        from .verify import run
        asyncio.run(run(app))
    else:
        import uvicorn
        uvicorn.run(app,host=HOST,port=PORT,proxy_headers=False,access_log=False,log_level="info")

if __name__=="__main__":
    main()
