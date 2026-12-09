"""Check actual DOCX extraction, image/PDF OCR and watermarked PNG delivery."""
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from docx import Document
from PIL import Image, ImageDraw, ImageFont
from server.content import extract, page_count, render_page

def run():
    text = "浙服新享会员资料"
    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph(text)
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "验收清单"
    doc.save(buf)
    parsed = extract(buf.getvalue(), "核验.docx")
    assert text in parsed and "验收清单" in parsed
    sample = Image.new("RGB", (1200, 380), "white")
    font = next(Path(p) for p in [os.getenv("ZFXX_FONT", ""), "C:/Windows/Fonts/msyh.ttc",
                     "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"] if Path(p).is_file())
    ImageDraw.Draw(sample).text((48, 68), "PROJECT REVIEW 2026", font=ImageFont.truetype(str(font), 70), fill="black")
    for ext, kind in [("png", "PNG"), ("pdf", "PDF")]:
        buf = io.BytesIO()
        sample.save(buf, kind)
        original = buf.getvalue()
        parsed = extract(original, "sample." + ext)
        assert "2026" in parsed, parsed
        assert page_count(parsed, original, "sample." + ext) == 1
        first = render_page(parsed, 1, "member A1234", original, "sample." + ext)
        second = render_page(parsed, 1, "member B5678", original, "sample." + ext)
        assert first != second and Image.open(io.BytesIO(first)).size == (1000, 1420)
    print("PASS: DOCX text and tables, PNG/PDF OCR, source rendering, member-specific watermarks.")

if __name__ == "__main__":
    run()
