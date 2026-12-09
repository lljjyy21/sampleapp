"""Isolated browser/business flow test. Start at project root with Node + Playwright available."""
import os, subprocess, sys, time, socket, tempfile, secrets
from pathlib import Path
from urllib.request import urlopen
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from docx import Document
import pyotp

ROOT = Path(__file__).resolve().parents[1]
def main():
    env = dict(os.environ, PYTHONUTF8="1", ZFXX_ENV="local", ZFXX_WECHAT_APPID="fixture-mini", ZFXX_WECHAT_SECRET="fixture-only",
               ZFXX_PROVIDER_URL="https://browser-fixture.invalid/v1",ZFXX_PROVIDER_NAME="浏览器测试模型")
    pg = None
    schema = "zfxx_browser_" + secrets.token_hex(8)
    proc = None
    with tempfile.TemporaryDirectory() as tmp:
        env["ZFXX_DATA_DIR"] = tmp
        dburl = env.pop("ZFXX_DATABASE_URL", "")
        if dburl:
            url = make_url(dburl)
            if url.host not in ("localhost","127.0.0.1"):
                raise ValueError("Browser test uses a local test instance only.")
            pg = create_engine(url)
            with pg.begin() as c:
                c.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
            env["ZFXX_DATABASE_URL"] = url.update_query_dict({"options":"-csearch_path="+schema}).render_as_string(hide_password=False)
        def cli(*a):
            return subprocess.check_output([sys.executable,"-m","server.cli",*a],cwd=ROOT,env=env,text=True,encoding="utf8")
        try:
            cli("member-add","--phone","13811110001","--name","测试成员")
            cli("member-add","--phone","13811110003","--name","草稿隔离成员")
            cli("member-add","--phone","13811110005","--name","短信首次开通会员")
            enrollment = cli("member-add","--phone","13811110002","--name","审核人员","--role","admin")
            secret = pyotp.parse_uri(next(x for x in enrollment.splitlines() if x.startswith("otpauth://")))
            # Seed verified mini-program sessions using fixtures at the provider boundary.
            # The browser and all confirmation endpoints use the regular HTTP server below.
            fixture = """
import json,os,secrets
from unittest.mock import patch
from fastapi.testclient import TestClient
from server.app import app
with TestClient(app) as client:
    version=client.get('/api/agreement').json()['version']
    tokens=[]
    for i,phone in enumerate(['13811110001','13811110002','13811110003']):
        body=dict(code=secrets.token_hex(16),phoneCode=secrets.token_hex(16),accepted=True,agreementVersion=version)
        if i==1: body['totp']=os.environ['QA_FIRST_TOTP']
        with patch('server.db.now',return_value=int(os.environ['QA_SEED_TIME'])), patch('server.auth.wechat',return_value=(phone,'test-openid-'+str(i))):
            response=client.post('/api/auth/wechat',json=body)
        response.raise_for_status();tokens.append(response.json()['token'])
    print(json.dumps(tokens))
"""
            import json
            # Reserve the previous time step for the isolated seed login. Use its timestamp
            # in the child too so interpreter startup cannot consume a validity window.
            seed_time = int(time.time()) - 30
            seed_env = dict(env, QA_SEED_TIME=str(seed_time), QA_FIRST_TOTP=secret.at(seed_time))
            member_token,admin_token,alt_token=json.loads(subprocess.check_output([sys.executable,'-c',fixture],env=seed_env,cwd=ROOT,text=True))
            doc = Document();doc.add_paragraph("联调资料用于验证会员可以在线查看标有会员水印的页面。")
            path = Path(tmp,"fixture.docx");doc.save(path)
            revised = Document();revised.add_paragraph("第3版独立附件增加了批次与验收日期。")
            replacement = Path(tmp,"updated.docx");revised.save(replacement)
            with socket.socket() as s:
                s.bind(("127.0.0.1",0));port = s.getsockname()[1]
            site = f"http://127.0.0.1:{port}"
            # Only this temporary QA process has the synthetic SMS transport.
            env["QA_SMS_INBOX"] = str(Path(tmp,"test-sms"))
            fixture_server = """
import json,os,sys,uvicorn
from pathlib import Path
from server import content,phone
from server.app import app
def receive(number,code):
    if number not in {'13811110001','13811110005'}: raise ValueError('Unknown fixture phone')
    Path(os.environ['QA_SMS_INBOX']+number[-2:]).write_text(code,encoding='ascii')
phone.sms_sender=lambda:receive
def respond(base,key,model,messages):
    assert (base,key,model)==('https://browser-fixture.invalid/v1','browser-key','fixture-excerpt')
    if len(messages)==1: return 'OK'
    payload=json.loads(messages[-1]['content'])
    quote='第3版独立附件增加了批次与验收日期。'
    if 'items' in payload:
        return json.dumps({'supported':[i for i,x in enumerate(payload['items']) if x.get('quote')==quote]})
    return json.dumps({'quotes':[{'id':x['id'],'quote':quote} for x in payload.get('evidence',[]) if quote in x['text']]},ensure_ascii=False)
content.chat=respond
uvicorn.run(app,host='127.0.0.1',port=int(sys.argv[1]),access_log=False)
"""
            proc = subprocess.Popen([sys.executable,"-c",fixture_server,str(port)],cwd=ROOT,env=env)
            for i in range(60):
                if proc.poll() is not None: raise RuntimeError("Test service failed to start")
                try:
                    with urlopen(site+"/api/health",timeout=2) as resp: resp.read()
                    break
                except OSError: time.sleep(.2)
            env.update(QA_SITE=site,QA_FILE=str(path),QA_REPLACEMENT=str(replacement),QA_MEMBER_TOKEN=member_token,QA_ADMIN_TOKEN=admin_token,QA_ALT_TOKEN=alt_token,QA_TOTP=secret.now())
            subprocess.run([env.get("ZFXX_NODE","node"),str(ROOT/"checks"/"browser.cjs")],env=env,cwd=ROOT,check=True,timeout=150)
            subprocess.run([sys.executable,"-c","""
import os
from pathlib import Path
from sqlalchemy import select
from server import db
with db.engine.connect() as c:
    item=c.execute(select(db.assets).where(db.assets.c.filename=='updated.docx')).one()
    assert (item.status,item.revision,item.filename)==('published',3,'updated.docx')
    assert item.original==Path(os.environ['QA_REPLACEMENT']).read_bytes()
    assert '批次与验收日期' in item.content
    assert '标有会员水印' not in item.content
"""],env=env,cwd=ROOT,check=True)
        finally:
            if proc: proc.terminate(); proc.wait(timeout=12)
            if pg:
                with pg.begin() as c: c.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
                pg.dispose()
if __name__=="__main__": main()
