"""Create production credentials once, without replacing an existing .env."""
import argparse
import base64
import os
import secrets
import tempfile
from pathlib import Path

from release_settings import canonical_domain

def domain_name(value):
    try:
        return canonical_domain(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", type=domain_name, help="首次初始化时写入的 HTTPS 站点域名")
    args = parser.parse_args()
    target = Path(__file__).resolve().parents[1] / ".env"
    if target.is_file():
        print("保留现有 .env。")
        return
    values = {
        "POSTGRES_PASSWORD": secrets.token_urlsafe(36),
        "ZFXX_APP_PASSWORD": secrets.token_urlsafe(36),
        "ZFXX_MASTER_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
        "ZFXX_DOMAIN": args.domain or "",
        "ZFXX_CONTACT": "",
        "ZFXX_LEGAL_APPROVED": "no",
        "ZFXX_AGREEMENT_VERSION": "V1.4",
        "ZFXX_MAX_SESSIONS": "2",
        "ZFXX_SUPER_ADMIN_PHONE": "",
        "ZFXX_WECHAT_APPID": "",
        "ZFXX_WECHAT_SECRET": "",
        "ZFXX_SMS_PROVIDER": "",
        "ZFXX_SMS_GATEWAY_URL": "",
        "ZFXX_SMS_GATEWAY_TOKEN": "",
        "ZFXX_SMS_DAILY_LIMIT": "1000",
        "ZFXX_SMS_SECRET_ID": "",
        "ZFXX_SMS_SECRET_KEY": "",
        "ZFXX_SMS_APP_ID": "",
        "ZFXX_SMS_TEMPLATE_ID": "",
        "ZFXX_SMS_SIGN_NAME": "",
        "ZFXX_SMS_REGION": "ap-guangzhou",
        "ZFXX_PROVIDER_NAME": "",
        "ZFXX_PROVIDER_URL": "",
    }
    # Publish a complete, private file atomically even if two operators run this together.
    fd, temporary = tempfile.mkstemp(prefix=".zfxx-env-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            for key, value in values.items():
                output.write(f"{key}={value}\n")
            output.flush()
            os.fsync(output.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            print("保留现有 .env。")
        else:
            print("已创建私有 .env。请将它单独备份到受限位置。")
    finally:
        os.unlink(temporary)


if __name__ == "__main__":
    main()
