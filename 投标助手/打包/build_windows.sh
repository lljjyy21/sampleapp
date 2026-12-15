#!/bin/bash
# 生成 Windows 安装包：自带 Python 运行环境，装好即用。
# 需要：makensis（apt install nsis）、curl、unzip。用法：bash 打包/build_windows.sh [输出目录]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; APP="$(dirname "$HERE")"
OUTDIR="${1:-$APP/安装包}"; WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
PYVER=3.12.8
PYSHA=8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb
VERSION="$(grep -o "'version': '[0-9.]*'" "$APP/服务端/server.py" | grep -o "[0-9.]*")"
PYZIP="${PYZIP:-$WORK/py.zip}"
[ -f "$PYZIP" ] || curl -fsS -o "$PYZIP" "https://www.python.org/ftp/python/$PYVER/python-$PYVER-embed-amd64.zip"
echo "$PYSHA  $PYZIP" | sha256sum -c - >/dev/null
STAGE="$WORK/stage"; mkdir -p "$STAGE/runtime" "$OUTDIR"
unzip -q "$PYZIP" -d "$STAGE/runtime"
cp -r "$APP/服务端" "$APP/网页" "$APP/VI规范" "$APP/start.py" "$APP/vi_tool.py" "$APP/启动投标助手.bat" "$APP/一键统一格式.bat" "$STAGE/"
rm -rf "$STAGE/服务端/__pycache__" "$STAGE"/服务端/test_*.py
# 说明文档转成记事本能直接打开的 txt（带 BOM、Windows 换行）
for f in 安装与使用说明 流程调整说明; do printf '\xEF\xBB\xBF' > "$STAGE/$f.txt"; sed 's/$/\r/' "$APP/$f.md" >> "$STAGE/$f.txt"; done
OUT="$OUTDIR/投标助手_安装程序_$VERSION.exe"
LC_ALL=C.UTF-8 makensis -V2 -INPUTCHARSET UTF8 -DVERSION="$VERSION" -DSTAGE="$STAGE" -DOUT="$OUT" "$HERE/installer.nsi"
ls -la "$OUT"
