"""Fresh, scrubbed process. Production deployment never imports this module."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
PROFILE="zfxx-handset-isolated-v1"
TAG=".usb-handset-fixture-v1"

def reserved_dir(path):
    path=Path(path).absolute()
    if path.resolve()!=path:
        raise RuntimeError("联调数据目录不能位于符号链接或目录联接中。")
    path.mkdir(parents=True,mode=0o700,exist_ok=True)
    marker=path/TAG
    if not marker.exists():
        if any(path.iterdir()):
            raise RuntimeError("联调目录含有其他文件，已停止启动。")
        marker.write_text(PROFILE,encoding="ascii")
    if not marker.is_file() or marker.is_symlink() or marker.read_text("ascii")!=PROFILE:
        raise RuntimeError("联调目录标识不匹配。")
    for f in path.iterdir():
        if f.resolve()!=f or (f.is_file() and f.stat().st_nlink!=1):
            raise RuntimeError("联调目录不能包含外部链接。")
    return path

def child_env(path):
    allowed=("PATH","SYSTEMROOT","WINDIR","TEMP","TMP","LANG","LC_ALL","COMSPEC","PATHEXT","LOCALAPPDATA",
             "USERPROFILE","HOME","DYLD_LIBRARY_PATH","LD_LIBRARY_PATH","PROGRAMFILES","PROGRAMFILES(X86)")
    clean={k:os.environ[k] for k in allowed if k in os.environ}
    clean.update(PYTHONUTF8="1",PYTHONDONTWRITEBYTECODE="1",PYTHONNOUSERSITE="1",
        ZFXX_ENV="handset-isolated",ZFXX_DATA_DIR=str(path),
        ZFXX_DATABASE_URL="sqlite:///"+(path/"usb-fixture.sqlite3").as_posix(),
        ZFXX_AGREEMENT_VERSION="V1.4",ZFXX_WECHAT_APPID=PROFILE,ZFXX_WECHAT_SECRET="only-local-fixture",
        ZFXX_PROVIDER_NAME="USB 本地摘录样例",ZFXX_PROVIDER_URL="https://handset-fixture.invalid/v1",
        ZFXX_CONTACT="USB 联调测试数据",ZFXX_MAX_SESSIONS="12")
    if os.name=="nt":
        for name,relative in (("ZFXX_TESSERACT","Tesseract-OCR/tesseract.exe"),
                              ("ZFXX_ANTIWORD","Git/mingw64/bin/antiword.exe")):
            for base in (os.environ.get("ProgramFiles",r"C:\Program Files"),r"D:\Program Files"):
                candidate=Path(base)/relative
                if candidate.is_file():
                    clean[name]=str(candidate)
                    break
    return clean

def boot(path,testing):
    path=reserved_dir(path)
    env=child_env(path)
    return subprocess.call([sys.executable,"-m","checks.handset.worker","--self-test" if testing else "--serve"],
                           cwd=ROOT,env=env)

def main():
    parser=argparse.ArgumentParser(description="浙服新享 USB 隔离联调（127.0.0.1:8587）")
    parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        with tempfile.TemporaryDirectory(prefix="zfxx-usb-self-test-") as folder:
            return boot(folder,True)
    if sys.platform=="win32":
        base=Path(os.environ["LOCALAPPDATA"])
    else:
        base=Path.home()/".local"/"share"
    return boot(base/"ZFXX"/PROFILE,False)

if __name__=="__main__":
    raise SystemExit(main())
