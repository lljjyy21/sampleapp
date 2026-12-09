"""Create a source-only member-program ZIP; optionally verify sibling client builds."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import stat
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT.parent / "ZFXX交付" / "正式会员端" / "浙服新享-正式程序源码与部署.zip"
ROOT_FILES = {
    ".dockerignore", ".gitignore", "Dockerfile", "compose.yaml", "README.md",
    "正式程序说明.md", "直接部署.md", "验收记录.md", "design-qa.md",
}
WEB_TYPES = {".html", ".css", ".js", ".json", ".txt", ".svg", ".png", ".webp", ".jpg", ".jpeg", ".woff", ".woff2"}
SOURCE_TYPES = {
    "server": {".py", ".txt", ".json", ".md"},
    "web": WEB_TYPES,
    "android": WEB_TYPES | {".java", ".xml", ".ps1", ".md", ".cjs"},
    "miniprogram": WEB_TYPES | {".wxml", ".wxss", ".wxs", ".cjs", ".py", ".md"},
    "ios": {".md", ".py", ".sh", ".swift", ".plist", ".json", ".png", ".xcconfig", ".pbxproj", ".xcscheme"},
    "brand": {".svg", ".png"},
    "checks": {".md", ".py", ".cjs", ".js", ".html"},
    "docs": {".docx", ".md"},
    "deploy": {".md", ".ps1", ".py", ".sh", ".sql", ".json"},
}
SKIP_DIRS = {
    "__pycache__", "node_modules", "build", "dist", "out", "target", "venv",
    "vendor", "dependencies", "xcuserdata", "deriveddata", "logs", "runtime",
    "local-instance", "test-signing", "uploads", "backups", "tmp", "temp", "secrets",
}


def include_file(rel):
    if len(rel.parts) == 1:
        return rel.name in ROOT_FILES
    area, name = rel.parts[0], rel.name.lower()
    if rel.as_posix() in {"deploy/Caddyfile", "miniprogram/.gitignore"}:
        return True
    if name.startswith(".") or any(word in name for word in
            ("credentials", "service-account", "service_account", "google-services",
             "project.private.", "config.local.", "local.settings", "keystore", "secret",
             "private-key", "private_key", "signing-key", "access-token", "access_token")):
        return False
    if name.split(".", 1)[0] in {"key","keys","token","tokens","password","passwords","env"}:
        return False
    if area == "server" and rel.suffix == ".json":
        return rel.as_posix() == "server/client-endpoints.json"
    if area == "server" and rel.suffix == ".md":
        return rel.as_posix() == "server/OPERATIONS.md"
    if area == "server" and rel.suffix == ".txt":
        return name.startswith("requirements") or name in {
            "agreement.txt", "privacy.txt", "test-agreement.txt", "test-privacy.txt"}
    if area == "deploy" and rel.suffix == ".json":
        return rel.as_posix() == "deploy/openapi.json"
    return rel.suffix.lower() in SOURCE_TYPES.get(area, ())


def is_link(path):
    flags = getattr(path.lstat(), "st_file_attributes", 0)
    return path.is_symlink() or bool(flags & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def source_files():
    files = {}
    for folder, dirs, names in os.walk(ROOT):
        here = Path(folder)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS
                         and (here != ROOT or d in SOURCE_TYPES)
                         and not is_link(here/d))
        for name in sorted(names):
            path = here / name
            rel = path.relative_to(ROOT)
            if not is_link(path) and include_file(rel):
                files[rel.as_posix()] = path
    return dict(sorted(files.items()))


def compare_archive(path, prefix, sources, *, filter_prefixes=None):
    with zipfile.ZipFile(path) as archive:
        entries = [item.filename for item in archive.infolist() if not item.is_dir()]
        if len(entries) != len(set(entries)):
            raise ValueError(f"Duplicate ZIP entry in {path.name}")
        selected = {name for name in entries if name.startswith(prefix)}
        if filter_prefixes:
            selected = {name for name in selected if name[len(prefix):].startswith(filter_prefixes)}
        expected = {prefix + name for name in sources}
        if selected != expected:
            raise ValueError(f"Different file lists in {path.name}: {sorted(selected ^ expected)}")
        for name, source in sources.items():
            if archive.read(prefix + name) != source.read_bytes():
                raise ValueError(f"Rebuild {path.name}: {name} has changed")


def subtree(sources, directory):
    prefix = directory + "/"
    return {name[len(prefix):]: path for name, path in sources.items() if name.startswith(prefix)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT)
    parser.add_argument("--apk", type=Path, action="append", default=[], help="Check assets in a member APK")
    parser.add_argument("--mini", type=Path, help="Check published WeChat project and client files")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.suffix.lower() != ".zip" or output.is_relative_to(ROOT):
        parser.error("Choose a .zip output outside the source tree")
    sources = source_files()
    required = {"server/app.py", "server/phone.py", "web/app.js", "web/index.html",
                "web/member-reader.js", "web/member-ui.css", "web/points.css",
                "web/ui-font.woff", "web/font-license.txt", "deploy/schema.postgresql.sql",
                "deploy/connect-member.ps1", "android/build.ps1",
                "android/src/org/zfxx/member/MemberAssets.java", "miniprogram/project.config.json",
                "miniprogram/client/app.json", "ios/ZFXX.xcodeproj/project.pbxproj",
                "compose.yaml", ".dockerignore", "Dockerfile", "正式程序说明.md"}
    if missing := required.difference(sources):
        raise ValueError(f"Missing source files: {sorted(missing)}")
    for apk in args.apk:
        compare_archive(apk, "assets/member/", subtree(sources, "web"))
    if args.mini:
        mini = subtree(sources, "miniprogram")
        runtime = {k: v for k, v in mini.items() if k == "project.config.json" or k.startswith("client/")}
        compare_archive(args.mini, "", runtime, filter_prefixes=("project.config.json", "client/"))

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False) as temp:
        staging = Path(temp.name)
    try:
        with zipfile.ZipFile(staging, "w") as archive:
            for name, path in sources.items():
                entry = zipfile.ZipInfo("ZFXX/" + name, (2020, 1, 1, 0, 0, 0))
                entry.create_system = 3
                mode = 0o100755 if name.endswith(".sh") else 0o100644
                entry.external_attr = mode << 16
                archive.writestr(entry, path.read_bytes(), zipfile.ZIP_DEFLATED, compresslevel=7)
        compare_archive(staging, "ZFXX/", sources)
        os.replace(staging, output)
    finally:
        staging.unlink(missing_ok=True)
    print(f"{output.name} · {len(sources)} files · {output.stat().st_size} bytes · SHA-256 {sha256(output.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
