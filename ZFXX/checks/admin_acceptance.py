"""Exercise the operator console in Edge against an isolated local database and test providers."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]

def run(folder):
    import pyotp
    import uvicorn
    from fastapi.testclient import TestClient
    from sqlalchemy import update
    from server import admin, auth, db as d, gateway, phone
    from server.app import app
    from checks.handset import fixtures

    assert d.SQLITE and Path(d.engine.url.database).resolve().parent == folder
    mailbox = {}
    phone.sms_sender = lambda: lambda number, code: mailbox.update({number:code})
    def model(base,key,name,messages):
        if base!=fixtures.PROVIDER or key!=fixtures.MODEL_KEY or name not in fixtures.MODELS:
            auth.fail(502,'隔离测试模型拒绝候选配置。')
        return fixtures.chat(base,key,name,messages)
    gateway.completion = admin.completion = model
    with TestClient(app) as bootstrap:
        fixtures.seed()
        # Two ordinary members cover renewal and enterprise-rights separation.
        def add(name,number,representative=False):
            cmd=[sys.executable,'-m','server.cli','member-add','--phone',number,'--name',name,'--organization','虚构测试单位']
            if representative:cmd.append('--representative')
            subprocess.run(cmd,check=True,cwd=ROOT,stdout=subprocess.DEVNULL)
        add('到期名单样本','19900008504');add('企业授权代表样本','19900008505',True)
        consent={'accepted':True,'agreementVersion':bootstrap.get('/api/agreement').json()['version']}
        def login(number):
            client=TestClient(app,headers={'X-ZFXX-Client':'web','Origin':'http://testserver'})
            with d.engine.connect() as c:
                m=c.execute(d.members.select().where(d.members.c.phone==number)).mappings().one()
            otp=pyotp.TOTP(d.cipher.decrypt(m.mfa).decode()).now() if m.permissions else ''
            r=client.post('/api/auth/phone/send',json=dict(consent,phone=number));r.raise_for_status()
            r=client.post('/api/auth/phone/login',json=dict(consent,phone=number,challengeId=r.json()['challengeId'],code=mailbox[number],totp=otp));r.raise_for_status()
            return client,m.id
        users={}; ids={}; clients={}
        for key,end in [('member',1),('first',2),('second',3),('expired',4),('rep',5)]:
            client,mid=login('1990000850'+str(end));clients[key]=client;ids[key]=mid;users[key]=client.cookies['zfxx_session']
        with d.transaction() as c:c.execute(update(d.members).where(d.members.c.id==ids['expired']).values(cycle_end=d.now()-60))
        def add_asset(title, **extra):
            data=dict(title=title,type='资料',content='\n'.join('第%d行，核对布料规格与工艺规范。'%i for i in range(37)),consent=True,summary='独立运营验证摘要',source='内部虚构权属凭证',rightsHolder='测试权利人');data.update(extra)
            r=clients['member'].post('/api/assets',json=data);r.raise_for_status();return r.json()['id']
        general=add_asset('多页运维资料');enterprise=add_asset('企业代表双层验收',enterprise=True,representativeId=ids['rep'],designatedIds=[ids['member']]);
        for target in ['first','second']:
            assert clients['first'].post('/api/admin/members/'+ids[target]+'/status',json={'action':'disable'}).status_code==403
        assert clients['member'].get('/api/admin/published').status_code==403
        assert clients['member'].post('/api/assets/'+enterprise+'/confirm',json={'confirmed':True,'revision':1}).status_code==403
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='warning',access_log=False)); thread=threading.Thread(target=server.run,daemon=True);thread.start()
        try:
            for _ in range(120):
                if server.started:break
                time.sleep(.05)
            assert server.started
            testenv=dict(os.environ,QA_SITE='http://127.0.0.1:'+str(port),QA_ACCOUNTS=json.dumps(users),QA_IDS=json.dumps(ids),QA_ENTERPRISE=enterprise)
            subprocess.run(['node',str(ROOT/'checks/admin_acceptance.cjs')],env=testenv,cwd=ROOT,check=True,timeout=180)
            with d.engine.connect() as c:
                assert d.current_member(c,ids['member']).points==117
                assert d.current_member(c,ids['expired']).renewal_ready
                assert c.execute(d.assets.select().where(d.assets.c.id==general)).mappings().one().status=='withdrawn'
                assert c.execute(d.returns.select()).mappings().one().reason=='补全企业版本与授权起始日期'
            for client in clients.values():client.close()
        finally:
            server.should_exit=True;thread.join(12)
    d.engine.dispose()

if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    with tempfile.TemporaryDirectory(prefix='zfxx-admin-edge-') as path:
        for key in tuple(os.environ):
            if key.startswith('ZFXX_') and key not in ('ZFXX_BROWSER','ZFXX_TESSERACT','ZFXX_ANTIWORD','ZFXX_FONT'):del os.environ[key]
        os.environ.update(ZFXX_ENV='local',ZFXX_DATA_DIR=path,ZFXX_PROVIDER_NAME='USB 本地摘录样例',ZFXX_PROVIDER_URL='https://handset-fixture.invalid/v1')
        sys.path.insert(0,str(ROOT));run(Path(path).resolve())

