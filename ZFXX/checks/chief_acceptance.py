"""Exercise chief-administrator and deputy management in a browser against an isolated local database."""
import json, os, secrets, socket, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import urlopen

import pyotp

ROOT = Path(__file__).resolve().parents[1]
CHIEF, MEMBER = "13822220001", "13822220002"


def main():
    keep = ("ZFXX_BROWSER", "ZFXX_TESSERACT", "ZFXX_ANTIWORD", "ZFXX_FONT")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ZFXX_") or k in keep}
    with tempfile.TemporaryDirectory() as tmp:
        env.update(PYTHONUTF8="1", ZFXX_ENV="local", ZFXX_DATA_DIR=tmp, ZFXX_SUPER_ADMIN_PHONE=CHIEF,
                   ZFXX_WECHAT_APPID="fixture-mini", ZFXX_WECHAT_SECRET="fixture-only")

        def cli(*args):
            return subprocess.check_output([sys.executable, "-m", "server.cli", *args], cwd=ROOT, env=env,
                                           text=True, encoding="utf8")
        # Registered with one duty on purpose: the configured chief must still receive all of them.
        enrollment = cli("member-add", "--phone", CHIEF, "--name", "虚构总管理员", "--role", "admin",
                         "--permissions", "review")
        secret = pyotp.parse_uri(next(x for x in enrollment.splitlines() if x.startswith("otpauth://")))
        cli("member-add", "--phone", MEMBER, "--name", "虚构分管候选")
        seed = """
import json,os,secrets
from unittest.mock import patch
from fastapi.testclient import TestClient
from server.app import app
with TestClient(app) as client:
    version=client.get('/api/agreement').json()['version']
    body=dict(code=secrets.token_hex(16),phoneCode=secrets.token_hex(16),accepted=True,agreementVersion=version,totp=os.environ['QA_TOTP'])
    with patch('server.db.now',return_value=int(os.environ['QA_SEED_TIME'])), patch('server.auth.wechat',return_value=(os.environ['QA_PHONE'],'chief-openid')):
        response=client.post('/api/auth/wechat',json=body)
    response.raise_for_status();print(json.dumps(response.json()['token']))
"""
        stamp = int(time.time()) - 30
        token = json.loads(subprocess.check_output(
            [sys.executable, "-W", "ignore", "-c", seed], cwd=ROOT, text=True,
            env=dict(env, QA_SEED_TIME=str(stamp), QA_TOTP=secret.at(stamp), QA_PHONE=CHIEF)).splitlines()[-1])
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        site = f"http://127.0.0.1:{port}"
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1",
                                   "--port", str(port), "--no-access-log", "--log-level", "warning"], cwd=ROOT, env=env)
        try:
            for _ in range(80):
                if server.poll() is not None:
                    raise RuntimeError("Test service failed to start")
                try:
                    with urlopen(site + "/api/health", timeout=2) as reply:
                        reply.read()
                    break
                except OSError:
                    time.sleep(.2)
            subprocess.run([env.get("ZFXX_NODE", "node"), str(ROOT / "checks" / "chief_acceptance.cjs")], cwd=ROOT,
                           env=dict(env, QA_SITE=site, QA_TOKEN=token), check=True, timeout=120)
        finally:
            server.terminate()
            server.wait(timeout=12)


if __name__ == "__main__":
    main()
