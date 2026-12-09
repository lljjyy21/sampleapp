"""Run an authenticated directory workload with synthetic rows in a disposable PostgreSQL schema."""
import concurrent.futures
import os
import secrets
import statistics
import tempfile
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

def main():
    url=make_url(os.environ["ZFXX_TEST_DATABASE_URL"])
    if url.host not in ("127.0.0.1","localhost"): raise ValueError("Use a local dedicated database.")
    schema="zfxx_perf_"+secrets.token_hex(8)
    pg=create_engine(url)
    with pg.begin() as c: c.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(ZFXX_ENV="local",ZFXX_DATA_DIR=tmp,ZFXX_DATABASE_URL=url.update_query_dict({"options":"-csearch_path="+schema}).render_as_string(hide_password=False))
            os.environ["ZFXX_WECHAT_APPID"]="directory-load-fixture"
            from server import auth,db as d
            from server.app import app
            with TestClient(app) as client:
                terms=auth.agreement();now=d.now();tokens=[secrets.token_hex(32) for _ in range(500)]
                with d.transaction() as c:
                    c.execute(d.members.insert(),[dict(id=f"qa-{i}",phone=f"139{i:08}",name="合成负载成员",role="member",permissions="",active=True,qualified=True,points=100,agreement_version=terms["version"],agreement_hash=terms["hash"],cycle_start=now,cycle_end=d.three_years(now),renewal_ready=False,representative=False,organization="",mfa=b"",totp_step=-1) for i in range(500)])
                    c.execute(d.sessions.insert(),[dict(id=auth.sha(t),member_id=f"qa-{i}",expires=now+3600,mfa=False,agreement_hash=terms["hash"]) for i,t in enumerate(tokens)])
                    anchors=[auth.sealed_hash("wx-identity:directory-load-fixture:"+str(i)) for i in range(500)]
                    c.execute(d.bindings.insert(),[dict(id=f"bind-{i}",member_id=f"qa-{i}",appid="directory-load-fixture",identity_hash=a,created=now) for i,a in enumerate(anchors)])
                    c.execute(d.proofs.insert(),[dict(session_id=auth.sha(t),binding_id=f"bind-{i}",anchor_hash=anchors[i],channel="wechat") for i,t in enumerate(tokens)])
                    for start in range(0,10000,250):
                        c.execute(d.assets.insert(),[dict(id=f"fixture-{i}",owner=f"qa-{i%500}",title=f"项目验收记录{i}",summary=f"范围{i%100}规定。",kind="资料",content="本条是测试元数据。",fingerprint=f"{i:064x}",created=now,status="published",source="QA",rights_holder="QA",contact="",audience="members",expires=d.three_years(now),enterprise=False,organization="",representative=None,rep_confirmed=0,review_notes="",auth_version=terms["version"],revision=1,filename="",original=b"") for i in range(start,start+250)])
                start_gate=threading.Barrier(100)
                def run(i):
                    start_gate.wait(timeout=25);t=time.monotonic()
                    r=client.get("/api/assets",params={"q":f"范围{i}规定"},headers={"Authorization":"Bearer "+tokens[i]})
                    assert r.status_code==200 and len(r.json()["items"])==100
                    return time.monotonic()-t
                with concurrent.futures.ThreadPoolExecutor(max_workers=100) as pool:
                    times=list(pool.map(run,range(100)))
                times.sort()
                print(f"PASS 500 synthetic accounts, 10000 assets, 100 concurrent directory queries: p50={statistics.median(times):.3f}s, p95={times[94]:.3f}s, max={times[-1]:.3f}s. ASGI client on local PostgreSQL; excludes public network and model.")
            d.engine.dispose()
    finally:
        with pg.begin() as c: c.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        pg.dispose()
if __name__=="__main__":main()
