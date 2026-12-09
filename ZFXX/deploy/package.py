"""Package public delivery artifacts only. Never recurse through local dependency or credential directories."""
from pathlib import Path
import hashlib
import shutil
import zipfile
import json
import os
import xml.etree.ElementTree as ET

root=Path(__file__).resolve().parents[1]
dest=root.parent/"ZFXX交付"
dest.mkdir(exist_ok=True)
excludes={"__pycache__", ".verify-tooling", ".git", ".venv", "node_modules", "build", "dist", ".DS_Store", "xcuserdata"}
forbidden={".pyc",".jks",".p12",".pfx",".key",".pem",".db",".sqlite",".sqlite3",".dump",".log"}
def files(base):
    for folder,dirs,names in os.walk(base):
        dirs[:]=sorted(x for x in dirs if x not in excludes and not x.startswith("."))
        for n in sorted(names):
            p=Path(folder,n)
            if p.is_symlink() or p.suffix.lower() in forbidden or n.startswith(".env") or n in {"project.private.config.json","local.properties"}:continue
            if n.startswith(".") and n not in {".gitignore",".dockerignore"}:continue
            yield p
def archive(base,zip_path,prefix):
    with zipfile.ZipFile(zip_path,"w",zipfile.ZIP_DEFLATED,compresslevel=7) as z:
        for p in files(base): z.write(p,(Path(prefix)/p.relative_to(base)).as_posix())
    with zipfile.ZipFile(zip_path) as z:
        assert z.testzip() is None
        assert all(not any(part in excludes for part in Path(n).parts) for n in z.namelist())
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
manifest=ET.parse(root/"android/AndroidManifest.xml").getroot()
version=manifest.attrib["{http://schemas.android.com/apk/res/android}versionName"]
apk=dest/f"浙服新享-Android-{version}-测试版.apk"
built_apk=root/"android/ZFXX-test.apk"
mini_case=(root/"miniprogram/client/pages/example/case.js").read_text("utf-8-sig").removeprefix("module.exports = ")
cases=json.loads(mini_case)
assert cases==json.loads((root/"web/public-example.json").read_text("utf-8"))
articles=[cases,*cases["more"]]
assert len(articles)>=3 and len({c["title"] for c in articles})==len(articles)
assert all(all(c.get(key) for key in ("title","question","answer","source")) for c in articles)
assert (root/"web/silk.webp").read_bytes()==(root/"android/trial-assets/silk.webp").read_bytes()==(root/"miniprogram/client/assets/silk.webp").read_bytes()
mini_tabs=json.loads((root/"miniprogram/client/app.json").read_text("utf-8"))["tabBar"]["list"]
assert [t["text"] for t in mini_tabs]==["找答案","去分享","我的"]
with zipfile.ZipFile(built_apk) as package:
    for name in ("index.html","trial.css","trial.js","icons.svg","wordmark.png","silk.webp"):
        assert package.read("assets/"+name)==(root/"android/trial-assets"/name).read_bytes(), "Rebuild the APK after updating "+name
    for name,source in (("AppIcon.png","brand/AppIcon.png"),("agreement.txt","android/trial-assets/agreement.txt"),("privacy.txt","android/trial-assets/privacy.txt"),("public-example.json","web/public-example.json")):
        assert package.read("assets/"+name)==(root/source).read_bytes(), "Rebuild the APK after updating "+source
    assert package.read("assets/silk-wide.webp")== (root/"web/silk-wide.webp").read_bytes()
shutil.copyfile(built_apk,apk)
# Keep the link from previous delivery messages usable after an in-place upgrade.
shutil.copyfile(apk,dest/"浙服新享-Android-测试版.apk")
icon=dest/"浙服新享-App图标.png"
shutil.copyfile(root/"brand/AppIcon.png",icon)
mini=dest/"浙服新享-微信小程序工程.zip"
archive(root/"miniprogram",mini,"")
full=dest/"浙服新享-完整源码及部署包.zip"
archive(root,full,"ZFXX")
with zipfile.ZipFile(full) as z:
    assert hashlib.sha256(z.read("ZFXX/android/ZFXX-test.apk")).hexdigest()==digest(apk)
    assert hashlib.sha256(z.read("ZFXX/brand/AppIcon.png")).hexdigest()==digest(icon)
    for name in ("ZFXX/README.md","ZFXX/compose.yaml","ZFXX/deploy/schema.postgresql.sql","ZFXX/web/index.html",
                 "ZFXX/miniprogram/project.config.json","ZFXX/ios/ZFXX.xcodeproj/project.pbxproj","ZFXX/server/app.py",
                 "ZFXX/deploy/connect-android.ps1","ZFXX/checks/handset/__main__.py","ZFXX/deploy/安卓手机测试.md",
                 "ZFXX/web/phone-login.js","ZFXX/server/phone.py","ZFXX/checks/file_acceptance.py",
                 "ZFXX/checks/admin_acceptance.py","ZFXX/docs/浙服新享会员使用协议_V1.4审议稿.docx"):
        assert name in z.namelist()
with zipfile.ZipFile(mini) as z:
    project=json.loads(z.read("project.config.json"))
    app=json.loads(z.read(project["miniprogramRoot"]+"app.json"))
    for page in app["pages"]:
        for suffix in (".js",".wxml"):
            assert project["miniprogramRoot"]+page+suffix in z.namelist()
operator_report=dest/"管理员运营验收.md"
shutil.copyfile(root/"checks/管理员运营验收.md",operator_report)
deliverables=[icon,apk,mini,full,operator_report]
for name in ("附件验收样本及预览.zip","附件验收报告.md","浙服新享-会员体验复评-1.5.html","浙服新享-三屏界面预览.png","浙服新享-试用首页.png"):
    if (dest/name).is_file():
        deliverables.append(dest/name)
(dest/"SHA256SUMS.txt").write_text("".join(f"{digest(p)}  {p.name}\n" for p in deliverables),encoding="utf-8")
for p in deliverables:print(p.name,p.stat().st_size)
