"""Deploy the ZFXX production stack from a release directory."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "--env-file", ".env", "-f", "compose.yaml"]


def run(command, capture=False):
    # The release .env is authoritative for credentials, DNS and client configuration.
    environment = {k: v for k, v in os.environ.items() if not k.startswith("ZFXX_") and k != "POSTGRES_PASSWORD"}
    result = subprocess.run(command, cwd=ROOT, env=environment, check=True,
                            stdout=subprocess.PIPE if capture else None, text=True)
    return result.stdout


def check_http(origin, timeout=180):
    deadline = time.monotonic() + timeout
    while True:
        try:
            for path in ("/api/health", "/"):
                with urlopen(origin + path, timeout=8) as response:
                    if response.geturl() != origin + path:
                        raise ValueError("站点发生重定向，请检查域名与反向代理")
                    data = response.read(131072)
                    if path == "/api/health":
                        if json.loads(data).get("status") != "ok":
                            raise ValueError("数据库健康检查未通过")
                    elif b'src="/app.js"' not in data or b'id="app"' not in data:
                        raise ValueError("域名未返回浙服新享会员首页")
            return
        except (OSError, URLError, ValueError, AttributeError) as error:
            if time.monotonic() >= deadline:
                raise SystemExit(
                    f"未能通过 {origin} 验证公开站点（{error}）。请检查域名 A/AAAA 记录、"
                    "入站 TCP 80/443 和 docker compose logs --tail=80 gateway，然后重新运行启动命令。"
                ) from None
            time.sleep(3)


def main():
    parser = argparse.ArgumentParser(description="部署浙服新享数据库、会员应用和 HTTPS 网关")
    parser.add_argument("--domain", help="首次部署传入已指向本机的域名，例如 share.example.cn")
    args = parser.parse_args()
    have_config = (ROOT / ".env").is_file()
    if not have_config and not args.domain:
        parser.error("首次部署需要域名。请传入 --domain 实际域名，或先用 deploy/init-env.py 创建并填写 .env。")
    if not shutil.which("docker"):
        raise SystemExit("请在目标 Linux 主机安装并启动 Docker Engine，安装 Docker Compose V2 插件后重试。")
    try:
        run(["docker", "compose", "version"], capture=True)
        run(["docker", "info", "--format", "{{.ServerVersion}}"], capture=True)
    except subprocess.CalledProcessError:
        raise SystemExit("Docker Engine 或 Compose V2 不可用。请确认当前用户能访问 Docker daemon。") from None
    if not have_config:
        project = os.environ.get("COMPOSE_PROJECT_NAME") or "zfxx"
        existing = run(["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}",
                        "--filter", "label=com.docker.compose.volume=postgres_data"], capture=True)
        if existing.strip():
            raise SystemExit("检测到原有生产数据库卷。请恢复对应的 .env（含原数据库凭据与主密钥）后再启动。")
        run([sys.executable, "deploy/init-env.py", "--domain", args.domain])
    run([sys.executable, "deploy/configure-release.py"])
    config = json.loads((ROOT / "server/client-endpoints.json").read_text(encoding="utf-8-sig"))
    origin = config.get("productionOrigin", "")
    host = urlsplit(origin)
    if host.scheme != "https" or not host.hostname or origin != "https://" + host.hostname:
        raise SystemExit("请在项目根目录 .env 的 ZFXX_DOMAIN 中填写实际域名后重试。")
    if args.domain and host.hostname != args.domain.strip().lower():
        raise SystemExit("指定域名与现有 .env 中的 ZFXX_DOMAIN 不一致。请检查并在 .env 中修改。")
    run(COMPOSE + ["config", "--quiet"])
    print("正在构建并启动 PostgreSQL、会员应用和 HTTPS 网关。", flush=True)
    run(COMPOSE + ["up", "-d", "--build"])
    run(COMPOSE + ["exec", "-T", "app", "python", "-c",
                   "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=5).read()"])
    print("正在验证公网 HTTPS 证书、数据库健康接口与会员首页。", flush=True)
    check_http(origin)
    print(f"部署成功。会员首页 {origin}/ ，健康检查 {origin}/api/health")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"部署步骤失败（退出码 {exc.returncode}）。请查看上方错误，修复后可重复运行。")
