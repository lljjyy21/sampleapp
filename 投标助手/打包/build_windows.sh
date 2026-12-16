#!/bin/bash
# 生成 Windows 安装包：自带 Python 运行环境，装好即用。
# 需要：makensis（apt install nsis）、curl、unzip、7z（apt install p7zip-full）。用法：bash 打包/build_windows.sh [输出目录]
# 会下载三样东西（都核对 SHA256）：Python 运行环境、Tesseract 的 Windows 版、简体中文语言包。
# 已经下载过的可以用环境变量指过去，不再下载：PYZIP、TESSEXE、CHISIM。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; APP="$(dirname "$HERE")"
OUTDIR="${1:-$APP/安装包}"; WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
PYVER=3.12.8
PYSHA=8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb
VERSION="$(grep -o "'version': '[0-9.]*'" "$APP/服务端/server.py" | grep -o "[0-9.]*")"
PYZIP="${PYZIP:-$WORK/py.zip}"
[ -f "$PYZIP" ] || curl -fsS -o "$PYZIP" "https://www.python.org/ftp/python/$PYVER/python-$PYVER-embed-amd64.zip"
echo "$PYSHA  $PYZIP" | sha256sum -c - >/dev/null
# 扫描件文字识别：Tesseract 5.4.0 的 Windows 版（UB Mannheim 发布的安装包，Apache-2.0），只取识别要用的程序和它依赖的库
TESSVER=5.4.0.20240606
TESSSHA=c885fff6998e0608ba4bb8ab51436e1c6775c2bafc2559a19b423e18678b60c9
CHISHA=a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730
TESSEXE="${TESSEXE:-$WORK/tess.exe}"; CHISIM="${CHISIM:-$WORK/chi_sim.traineddata}"
[ -f "$TESSEXE" ] || curl -fsSL -o "$TESSEXE" "https://github.com/UB-Mannheim/tesseract/releases/download/v$TESSVER/tesseract-ocr-w64-setup-$TESSVER.exe"
[ -f "$CHISIM" ] || curl -fsSL -o "$CHISIM" "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/chi_sim.traineddata"
echo "$TESSSHA  $TESSEXE" | sha256sum -c - >/dev/null
echo "$CHISHA  $CHISIM" | sha256sum -c - >/dev/null
STAGE="$WORK/stage"; mkdir -p "$STAGE/runtime" "$STAGE/tesseract/tessdata" "$OUTDIR"
LC_ALL=C.UTF-8 7z x -y -o"$WORK/tess" "$TESSEXE" >/dev/null
TESSFILES="tesseract.exe libLerc.dll libarchive-13.dll libb2-1.dll libbz2-1.dll libcrypto-3-x64.dll libdeflate.dll libexpat-1.dll libgcc_s_seh-1.dll libgif-7.dll
 libiconv-2.dll libjbig-0.dll libjpeg-8.dll libleptonica-6.dll liblz4.dll liblzma-5.dll libopenjp2-7.dll libpng16-16.dll libsharpyuv-0.dll libstdc++-6.dll
 libtesseract-5.dll libtiff-6.dll libwebp-7.dll libwebpmux-3.dll libwinpthread-1.dll libzstd.dll zlib1.dll"
for f in $TESSFILES; do cp "$WORK/tess/$f" "$STAGE/tesseract/"; done
cp "$WORK/tess/tessdata/osd.traineddata" "$STAGE/tesseract/tessdata/"; cp "$CHISIM" "$STAGE/tesseract/tessdata/chi_sim.traineddata"
cp "$WORK/tess/doc/LICENSE" "$STAGE/tesseract/LICENSE.txt"; cp "$WORK/tess/doc/AUTHORS" "$STAGE/tesseract/AUTHORS.txt"
printf '这个文件夹是开源的文字识别程序 Tesseract %s（Windows 版，UB Mannheim 发布），原样取自官方安装包，没有改动。\r\n只带了识别要用的程序、它依赖的库，以及简体中文（chi_sim，tessdata_fast 4.1.0）和方向检测（osd）两个语言包。\r\n许可证：Apache License 2.0，见 LICENSE.txt。投标助手用它来认扫描件和图片里的字。\r\n' "$TESSVER" > "$STAGE/tesseract/readme.txt"
unzip -q "$PYZIP" -d "$STAGE/runtime"
cp -r "$APP/服务端" "$APP/网页" "$APP/VI规范" "$APP/start.py" "$APP/vi_tool.py" "$APP/启动投标助手.bat" "$APP/一键统一格式.bat" "$STAGE/"
rm -rf "$STAGE/服务端/__pycache__" "$STAGE"/服务端/test_*.py
# 说明文档转成记事本能直接打开的 txt（带 BOM、Windows 换行）
for f in 安装与使用说明 流程调整说明; do printf '\xEF\xBB\xBF' > "$STAGE/$f.txt"; sed 's/$/\r/' "$APP/$f.md" >> "$STAGE/$f.txt"; done
OUT="$OUTDIR/投标助手_安装程序_$VERSION.exe"
LC_ALL=C.UTF-8 makensis -V2 -INPUTCHARSET UTF8 -DVERSION="$VERSION" -DSTAGE="$STAGE" -DOUT="$OUT" "$HERE/installer.nsi"
ls -la "$OUT"
