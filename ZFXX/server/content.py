"""Local-only extraction and member-watermarked rendering. Page numbers start at one."""
from __future__ import annotations

import io
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from contextlib import closing
from pathlib import Path

import pypdfium2 as pdfium
from docx import Document
from PIL import Image, ImageDraw, ImageFont, ImageOps

MAX_BYTES = 10 * 1024 * 1024
MAX_TEXT = 180_000
MAX_PAGES = 60
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
WIDTH, HEIGHT = 1000, 1420
PDF_LOCK = threading.RLock()  # PDFium is not thread-safe across documents.


class FileProblem(ValueError):
    """An actionable, user-facing message selected by the parser."""


class Busy(ValueError):
    """All parser slots stayed occupied; the caller may retry shortly."""


def _image(data, ext=None):
    with Image.open(io.BytesIO(data)) as im:
        types = {".png":"PNG", ".jpg":"JPEG", ".jpeg":"JPEG", ".webp":"WEBP"}
        if im.format not in types.values() or (ext and im.format != types[ext]):
            raise FileProblem("图片实际格式与扩展名不符，请按原格式重新导出。")
        if im.width * im.height > 24_000_000:
            raise FileProblem("单张图片最多 2400 万像素，请缩小后重新提交。")
        im = ImageOps.exif_transpose(im)
        im.thumbnail((2200, 2600))
        if im.mode == "P" and "transparency" in im.info:
            im = im.convert("RGBA")
        if im.mode in ("RGBA", "LA"):
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.getchannel("A"))
            return bg
        return im.convert("RGB")


def _ocr(im):
    exe = os.environ.get("ZFXX_TESSERACT") or shutil.which("tesseract")
    if not exe:
        raise FileProblem("服务器尚未配置中英文图文识别，请联系运营方或提交带文本的 PDF。")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    result = subprocess.run([exe, "stdin", "stdout", "-l", "chi_sim+eng", "--psm", "3"],
                            input=buf.getvalue(), capture_output=True, timeout=45, check=False)
    if result.returncode:
        raise FileProblem("中英文文字识别暂不可用，请联系运营方检查识别服务。")
    text = result.stdout.decode("utf-8", errors="replace").strip()
    # Tesseract separates Chinese glyphs with layout spaces; members search by whole phrases.
    return re.sub(r"(?<=[\u3400-\u9fff])[ \t\u3000]+(?=[\u3400-\u9fff])", "", text)


def _pdf_image(page):
    w, h = page.get_size()
    if not (w > 0 and h > 0):
        raise FileProblem("PDF 页面尺寸无效，请重新导出。")
    scale = min(2.3, 1800 / max(w, h))
    bmp = page.render(scale=scale)
    try:
        return bmp.to_pil().convert("RGB")
    finally:
        bmp.close()


def _pdf_extract(data):
    parts = []
    with PDF_LOCK, pdfium.PdfDocument(data) as doc:
        if not 1 <= len(doc) <= MAX_PAGES:
            raise FileProblem("PDF 限 1 至 60 页，请拆分后提交。")
        for index in range(len(doc)):
            with closing(doc[index]) as page:
                with closing(page.get_textpage()) as textpage:
                    value = textpage.get_text_bounded().strip()
                if not value:
                    image = _pdf_image(page)
                    if image.convert("L").getextrema()[0] < 245:
                        value = _ocr(image)
                parts.append(value)
                if sum(map(len, parts)) > MAX_TEXT:
                    raise FileProblem("资料文字超过 18 万字符，请拆分提交。")
    return "\n\n".join(parts)


def _extract(data: bytes, filename: str) -> str:
    if not data or len(data) > MAX_BYTES:
        raise FileProblem("请选择非空文件，每份最多 10 MiB。")
    ext = Path(filename).suffix.lower()
    if ext in IMAGE_TYPES:
        image = _image(data, ext)
        if image.convert("L").getextrema()[0] >= 245:
            raise FileProblem("图片为空白或对比度过低，请重新拍摄后提交。")
        value = _ocr(image)
        if not value:
            value = "图片资料（未识别到可供引用的文字）"
    elif ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise FileProblem("文件内容与 PDF 扩展名不符，请重新导出 PDF。")
        value = _pdf_extract(data)
    elif ext == ".docx":
        if not zipfile.is_zipfile(io.BytesIO(data)):
            raise FileProblem("文件不是完整的 DOCX，请在 Word 中重新另存为 DOCX。")
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if "word/document.xml" not in archive.namelist():
                raise FileProblem("文件中没有 Word 文档正文，请检查扩展名并另存为 DOCX。")
            if len(infos) > 2000 or sum(x.file_size for x in infos) > 48 * 1024 * 1024:
                raise FileProblem("Word 文档展开后过大，请压缩图片或拆分文件。")
            doc = Document(io.BytesIO(data))
            parts = []
            for block in doc.iter_inner_content():
                if hasattr(block, "rows"):
                    parts.extend("　".join(cell.text for cell in row.cells) for row in block.rows)
                elif block.text:
                    parts.append(block.text)
            for info in infos:
                if info.filename.startswith("word/media/") and Path(info.filename).suffix.lower() in IMAGE_TYPES:
                    parts.append(_ocr(_image(archive.read(info))))
            value = "\n".join(parts)
    elif ext == ".doc":
        if not data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
            raise FileProblem("文件不是 Word 97–2003 二进制 DOC，请另存为 DOCX。")
        exe = os.getenv("ZFXX_ANTIWORD") or shutil.which("antiword")
        if not exe:
            raise FileProblem("服务器未启用旧版 Word 转换，请另存为 DOCX。")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "document.doc")
            path.write_bytes(data)
            result = subprocess.run([exe, "-m", "UTF-8.txt", str(path)], capture_output=True,
                                    timeout=30, check=False)
            if result.returncode:
                raise FileProblem("旧版 Word 文档无法解析，请在 Word 中另存为 DOCX。")
            value = result.stdout.decode("utf-8", errors="replace")
    elif ext in {".xls", ".xlsx", ".ppt", ".pptx"}:
        raise FileProblem("暂不支持 Excel 或 PowerPoint 附件，请导出为 PDF 后提交。")
    else:
        raise FileProblem("不支持此扩展名。请选择 PDF、DOC、DOCX、PNG、JPG、JPEG 或 WebP。")
    value = value.replace("\x00", "").strip()
    if not value:
        raise FileProblem("没有可识别的文字，请检查空白页或扫描清晰度，或提交带文字的文档。")
    if len(value) > MAX_TEXT:
        raise FileProblem("资料文字超过 18 万字符，请拆分提交。")
    return value


def _lines(text):
    lines = []
    for para in text.splitlines():
        lines.extend(textwrap.wrap(para, 36, replace_whitespace=False) or [""])
    return lines or [""]


def _page_count(text: str, data: bytes | None = None, filename: str = "") -> int:
    ext = Path(filename).suffix.lower()
    if data and ext == ".pdf":
        with PDF_LOCK, pdfium.PdfDocument(data) as doc:
            return len(doc)
    if data and ext in IMAGE_TYPES:
        return 1
    return max(1, (len(_lines(text)) + 28) // 29)


def _font(size):
    options = [os.getenv("ZFXX_FONT"), "C:/Windows/Fonts/msyh.ttc",
               "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]
    for path in options:
        if path and os.path.isfile(path):
            return ImageFont.truetype(path, size)
    raise RuntimeError("需安装中文字体或指定 ZFXX_FONT")


def _render_page(text: str, page: int, watermark: str, data: bytes | None = None, filename: str = "") -> bytes:
    count = _page_count(text, data, filename)
    if not 1 <= page <= count:
        raise ValueError("页码无效")
    im = Image.new("RGB", (WIDTH, HEIGHT), "white")
    ext = Path(filename).suffix.lower()
    source = None
    if data and ext == ".pdf":
        with PDF_LOCK, pdfium.PdfDocument(data) as doc, closing(doc[page - 1]) as p:
            source = _pdf_image(p)
    elif data and ext in IMAGE_TYPES:
        source = _image(data)
    if source is not None:
        source = ImageOps.contain(source, (WIDTH - 50, HEIGHT - 92))
        im.paste(source, ((WIDTH - source.width) // 2, 32))
    else:
        draw = ImageDraw.Draw(im)
        font = _font(24)
        for i, line in enumerate(_lines(text)[(page - 1) * 29:page * 29]):
            draw.text((56, 56 + 43 * i), line, font=font, fill="#171C19")
    mark = Image.new("RGBA", im.size)
    pen = ImageDraw.Draw(mark)
    label = str(watermark)[:80]
    mark_font = _font(20)
    # Space repeats by the measured label width; long labels alternate sides instead of overlapping.
    width = int(pen.textlength(label, font=mark_font))
    step = max(500, width + 60)
    for row, y in enumerate(range(140, HEIGHT - 60, 270)):
        starts = list(range(40, WIDTH - 40, step))
        if len(starts) == 1 and row % 2:
            starts = [max(40, WIDTH - 40 - width)]
        for x in starts:
            pen.text((x, y), label, font=mark_font, fill=(60, 83, 66, 75))
    im.paste(mark, mask=mark.getchannel("A"))
    ImageDraw.Draw(im).text((56, HEIGHT - 52), f"{page} / {count}　·　浙服新享　{label}", font=_font(18), fill="#4b5d50")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


_slots = threading.BoundedSemaphore(3)


def _worker(operation, text="", data=None, filename="", page=0, watermark=""):
    if not _slots.acquire(timeout=5):
        raise Busy("图文服务繁忙，请稍后重试")
    try:
        # Never pass database credentials, session keys or provider tokens to document parsers.
        names = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG",
                 "LC_ALL", "LD_LIBRARY_PATH", "TESSDATA_PREFIX", "ANTIWORDHOME",
                 "ZFXX_TESSERACT", "ZFXX_ANTIWORD", "ZFXX_FONT", "PYTHONPATH")
        env = {k: os.environ[k] for k in names if k in os.environ}
        env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", OMP_THREAD_LIMIT="1")
        packet = json.dumps({"text":text, "data":base64.b64encode(data or b"").decode(),
                             "filename":filename, "page":page, "watermark":watermark}).encode()
        run = subprocess.run([sys.executable,"-m","server.content_worker",operation],input=packet,
            cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True,
            timeout=90, check=False)
        if run.returncode == 2 and run.stdout.startswith(b"FILE:"):
            raise FileProblem(run.stdout[5:1029].decode("utf8"))
        if run.returncode:
            raise ValueError("图文处理失败，请检查文件格式、文字识别服务及资源限制")
        return run.stdout
    finally:
        _slots.release()


def extract(data: bytes, filename: str) -> str:
    if not data or len(data) > MAX_BYTES:
        raise ValueError("请检查文件大小")
    try:
        return _worker("extract",data=data,filename=filename).decode("utf8")
    except FileProblem:
        raise
    except subprocess.TimeoutExpired:
        raise FileProblem("文件解析超时，请缩小图片或拆分文档后重试。") from None


_pdf_pages = {}


def page_count(text: str, data: bytes | None = None, filename: str = "") -> int:
    if data and Path(filename).suffix.lower() == ".pdf":
        # Every page view asks for the count; remember it per file instead of starting a parser each time.
        key = hashlib.sha256(data).digest()
        count = _pdf_pages.get(key)
        if count is None:
            count = int(_worker("count",data=data,filename=filename))
            if len(_pdf_pages) >= 2048:
                _pdf_pages.clear()
            _pdf_pages[key] = count
        return count
    return _page_count(text,data,filename)


def render_page(text: str, page: int, watermark: str, data: bytes | None = None, filename: str = "") -> bytes:
    return _worker("render",text,data,filename,page,watermark)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def chat(base_url: str, key: str, model: str, messages: list) -> str:
    """HTTPS only to the operator-approved OpenAI-compatible endpoint, without redirects."""
    base = base_url.rstrip("/")
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("服务商地址必须是已批准的 HTTPS 地址")
    approved = os.getenv("ZFXX_PROVIDER_URL", "").rstrip("/")
    if not approved or base != approved:
        raise ValueError("服务商地址与部署配置不符")
    body = json.dumps({"model": model, "messages": messages, "stream": False}, ensure_ascii=False)
    req = urllib.request.Request(base + "/chat/completions", data=body.encode(),
              headers={"Content-Type": "application/json", "Authorization": "Bearer " + key}, method="POST")
    try:
        with urllib.request.build_opener(_NoRedirect()).open(req, timeout=38) as resp:
            payload = resp.read(1024 * 1024 + 1)
        if len(payload) > 1024 * 1024:
            raise ValueError()
        answer = json.loads(payload)["choices"][0]["message"]["content"]
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError()
        return answer.strip()
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ValueError("模型请求未完成，请检查模型名称、密钥和服务状态") from None
    except (OSError, KeyError, IndexError, ValueError, TypeError):
        raise ValueError("模型请求未完成，请检查模型名称、密钥和服务状态") from None
