"""Package a deployable release, or export the public inputs for all three client builds."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_APK = "install/浙服新享-真服务USB联调.apk"
PRODUCTION = "浙服新享-三端统一直接部署包-1.6.0.zip"
CORE = {
    "直接部署.md", "server/app.py", "server/OPERATIONS.md", "web/index.html",
    "deploy/Caddyfile", "compose.yaml", ".dockerignore", "Dockerfile",
    "deploy/start-production.py", "deploy/init-db.sh", "deploy/configure-release.py",
    "deploy/backup.sh", "android/build.ps1", "ios/build-release.sh",
    "ios/ZFXX.xcodeproj/project.pbxproj", "miniprogram/project.config.json",
}


def mobile_sources(sources):
    settings = runpy.run_path(str(ROOT / "deploy/configure-release.py"))
    origin = json.loads(sources["server/client-endpoints.json"].read_text(encoding="utf-8-sig"))["productionOrigin"]
    if not origin.startswith("https://"):
        raise ValueError("导出客户端前请先运行 deploy/configure-release.py 配置正式域名和微信 AppID。")
    app_id = json.loads(sources["miniprogram/project.config.json"].read_text(encoding="utf-8-sig"))["appid"]
    domain = origin.removeprefix("https://")
    if (ROOT / ".env").is_file():
        public = settings["public_settings"]()
        domain = public.get("ZFXX_DOMAIN", "")
        app_id = public.get("ZFXX_WECHAT_APPID", "")
    expected, _, _ = settings["prepare"](domain, app_id, True)
    settings["apply"](expected, check=True)
    allowed = ("web/", "brand/", "ios/", "android/", "miniprogram/client/")
    extra = {"server/client-endpoints.json", "miniprogram/project.config.json", "miniprogram/README.md",
             "deploy/configure-release.py", "deploy/release_settings.py"}
    result = {name: path for name, path in sources.items() if name.startswith(allowed) or name in extra}
    result["README.md"] = sources["deploy/客户端构建.md"]
    return result


def write_entry(archive, name, data):
    info = zipfile.ZipInfo("ZFXX/" + name, (2020, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = (0o100755 if name.endswith(".sh") else 0o100644) << 16
    archive.writestr(info, data, zipfile.ZIP_DEFLATED, compresslevel=7)


def archive_files(output, sources):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as temp:
        staging = Path(temp.name)
    try:
        with zipfile.ZipFile(staging, "w") as archive:
            digests = []
            for name, source in sorted(sources.items()):
                data = source.read_bytes()
                write_entry(archive, name, data)
                digests.append(f"{sha256(data).hexdigest()}  {name}\n")
            manifest = "".join(digests).encode("utf-8")
            write_entry(archive, "SHA256SUMS", manifest)
        with zipfile.ZipFile(staging) as archive:
            if (archive.testzip() is not None or archive.read("ZFXX/SHA256SUMS") != manifest
                    or len(archive.namelist()) != len(sources) + 1):
                raise ValueError("发布包完整性校验失败。")
            for name, source in sources.items():
                if archive.read("ZFXX/" + name) != source.read_bytes():
                    raise ValueError(f"打包期间文件发生变化，请重试。{name}")
        os.replace(staging, output)
    finally:
        staging.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", action="store_true", help="导出已配置的安卓、苹果与微信客户端构建材料")
    parser.add_argument("--output", type=Path, help="ZIP 输出路径（项目目录外）")
    parser.add_argument("--usb-apk", type=Path, help="将与当前前端一致的 USB 版会员 APK 放入完整交付包")
    args = parser.parse_args()
    default = "浙服新享-已配置三端客户端工程.zip" if args.clients else PRODUCTION
    output = (args.output or ROOT.parent / default).resolve()
    if output.suffix.lower() != ".zip" or output.is_relative_to(ROOT):
        parser.error("输出需为项目目录外的 .zip 文件")
    formal = runpy.run_path(str(ROOT / "deploy/package-formal.py"))
    sources = formal["source_files"]()
    if missing := CORE.difference(sources):
        parser.exit(2, f"缺少必要部署文件 {sorted(missing)}\n")
    try:
        if args.clients:
            if args.usb_apk:
                parser.error("--clients 不需要 USB 安装包")
            sources = mobile_sources(sources)
        else:
            apk = args.usb_apk or (ROOT / PUBLIC_APK)
            if args.usb_apk or apk.exists():
                formal["compare_archive"](apk, "assets/member/", formal["subtree"](sources, "web"))
                sources[PUBLIC_APK] = apk
        archive_files(output, sources)
    except (KeyError, OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(2, str(exc) + "\n")
    print(f"{output} · {len(sources)} files · SHA-256 {sha256(output.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
