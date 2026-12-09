"""Generate harmless original fixtures and exercise the actual upload and reader endpoints.

Run at the project root: python checks/file_acceptance.py [--output DIRECTORY]
Optional --legacy-doc accepts this suite's generated Word 97–2003 fixture for reruns
on hosts without Microsoft Word. Never connects to an existing database.
"""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from docx import Document
from PIL import Image, ImageDraw
from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
LIMIT = 10 * 1024 * 1024


@dataclass
class Sample:
    name: str
    data: bytes
    tokens: tuple = ()
    pages: tuple = ()
    error: str = ""
    status: int = 422


def encode(obj, fmt=None, **kwargs):
    buf = io.BytesIO()
    if fmt:
        obj.save(buf, fmt, **kwargs)
    else:
        obj.save(buf)
    return buf.getvalue()


def text_pdf(labels):
    """Small native-text PDF with a standard font; no external fixture download."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for label in labels:
        page = len(objects) + 1
        kids.append(f"{page} 0 R")
        content = f"BT /F1 26 Tf 54 580 Td ({label}) Tj ET".encode()
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 520 690] /Resources << /Font << /F1 3 0 R >> >> /Contents {page+1} 0 R >>".encode())
        objects.append(f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream")
    objects[1] = f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>".encode()
    result = io.BytesIO(b""); result.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(result.tell())
        result.write(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    start = result.tell()
    result.write(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        result.write(f"{offset:010d} 00000 n \n".encode())
    result.write(f"trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return result.getvalue()


def scan(label):
    from server.content import _font
    img = Image.new("RGB", (1120, 640), "white")
    draw = ImageDraw.Draw(img)
    draw.text((60, 80), "首件验收记录", font=_font(64), fill="black")
    draw.text((60, 256), label, font=_font(68), fill="black")
    return img


def mixed_pdf():
    buf = io.BytesIO()
    with pdfium.PdfDocument.new() as combined:
        for part in (text_pdf(["NATIVE CHECK 6101"]), encode(scan("SCAN 7202"), "PDF"), text_pdf(["FINAL CHECK 8303"])):
            with pdfium.PdfDocument(part) as src:
                combined.import_pages(src)
        combined.save(buf)
    return buf.getvalue()


def sized_docx(base, size):
    """Small XML comments in uncompressed core properties make the exact size repeatable."""
    def build(pad):
        buf=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(base)) as src, zipfile.ZipFile(buf,"w") as dst:
            for info in src.infolist():
                value = src.read(info)
                if info.filename == "docProps/core.xml":
                    unit = b"<!--" + b" " * 65529 + b"-->"
                    count, tail = divmod(pad, len(unit))
                    value += unit * count + b"<!--" + b" " * tail + b"-->"
                    info.compress_type = zipfile.ZIP_STORED
                dst.writestr(info, value)
        return buf.getvalue()
    value=build(size-len(build(0)))
    assert len(value)==size
    return value


def legacy_doc(folder, from_file):
    if from_file:
        return Path(from_file).read_bytes()
    if os.name != "nt":
        return None
    try:
        from win32com.client import DispatchEx
        word = DispatchEx("Word.Application")
    except (ImportError, OSError):
        return None
    try:
        word.Visible=False; word.DisplayAlerts=0
        doc=word.Documents.Add()
        doc.Content.Text="真实旧版中文文档。\r\nLEGACY CHECK 9614"
        doc.RemoveDocumentInformation(99)
        doc.BuiltInDocumentProperties("Author").Value="浙服新享测试"
        path=folder / "legacy.doc"
        doc.SaveAs2(str(path),0); doc.Close(False)
        return path.read_bytes()
    finally:
        word.Quit()


def size_chart():
    from openpyxl import Workbook, load_workbook
    from openpyxl.utils import get_column_letter
    book=Workbook()
    sheet=book.active;sheet.title="首件尺码检验"
    sheet.append(["尺码","测量部位","目标值（cm）","实测值（cm）","偏差（cm）"])
    for row,size,target,actual in [(2,"S",50,50.1),(3,"M",52,52.3),(4,"L",54,53.8)]:
        sheet.append([size,"胸围平量",target,actual,f"=ROUND(D{row}-C{row},1)"])
    for idx in range(1,6):
        sheet.column_dimensions[get_column_letter(idx)].width=18
    sheet.freeze_panes="C2"
    data=encode(book)
    check=load_workbook(io.BytesIO(data),read_only=True)
    try:
        assert check.active["D3"].value==52.3 and check.active["E3"].value=="=ROUND(D3-C3,1)"
    finally:
        check.close()
    return data


def training_slides():
    from pptx import Presentation
    deck=Presentation()
    content=[("首件工艺培训","示例款式 A01\n按工艺单准备样衣、尺带和空白记录表。"),
             ("侧缝复核","核对两片对位标记，观察缝线和接缝平整度。\n将异常部位、批次与复核人记入质检记录。")]
    for title,body in content:
        slide=deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text=title
        slide.placeholders[1].text=body
    data=encode(deck)
    check=Presentation(io.BytesIO(data))
    assert [s.shapes.title.text for s in check.slides]==[title for title,_ in content]
    return data


def samples(folder, supplied_doc):
    table_doc=Document();table_doc.add_paragraph("START CHECK 4511")
    table=table_doc.add_table(rows=0,cols=2)
    for i in range(1,35):
        cells=table.add_row().cells
        cells[0].text=f"批次 {i:02d}";cells[1].text=f"验收记录 {9000+i}"
    table_doc.add_paragraph("END CHECK 5722")
    docx=encode(table_doc)
    size_doc=Document();size_doc.add_paragraph("EXACT SIZE 6925")
    unpadded=encode(size_doc)
    png=encode(scan("IMAGE 4312"),"PNG")
    camera=scan("PHOTO 5183").transpose(Image.Transpose.ROTATE_90)
    exif=Image.Exif();exif[274]=6
    blank=Image.new("RGB",(1000,500),"white")
    colors=blank.copy(); paint=ImageDraw.Draw(colors)
    for n,color in enumerate(["#064e3b","#e5a038","#b9666e"]):
        paint.rectangle((30+320*n,90,300+320*n,410),fill=color)
    pdf=mixed_pdf()
    result=[
        Sample("01_混合文本与扫描_三页.PDF",pdf,("6101","7202","8303"),("6101","7202","8303")),
        Sample("02_多批次成衣质量抽检表与复核意见_"+ "华东联合验收"*5 +".DoCx",docx,("4511","9001","9034","5722"),("4511","5722")),
        Sample("03_清晰中文扫描.PnG",png,("首件验收记录","4312"),("4312",)),
        Sample("04_手机拍照_EXIF旋转.JPEG",encode(camera,"JPEG",exif=exif),("5183",),("5183",)),
        Sample("05_织物色卡_无文字.webp",encode(colors,"WEBP",lossless=True),("未识别到可供引用的文字",),("colors",)),
        Sample("06_正好10MiB.docx",sized_docx(unpadded,LIMIT),("6925",),("6925",)),
        Sample("07_零字节.pdf",b"",error="0 字节"),
        Sample("08_超出一字节.docx",sized_docx(unpadded,LIMIT+1),error="超过 10 MiB",status=413),
        Sample("09_纯白扫描.png",encode(blank,"PNG"),error="空白或对比度过低"),
        Sample("10_纯白扫描.pdf",encode(blank,"PDF"),error="没有可识别的文字"),
        Sample("11_普通说明.txt","普通文字笔记".encode(),error="不支持此扩展名"),
        Sample("12_PNG误标JPEG.jpg",png,error="实际格式与扩展名不符"),
        Sample("13_文字误标PDF.pdf",b"Ordinary project notes.",error="与 PDF 扩展名不符"),
        Sample("14_未传完的PDF.pdf",pdf[:25],error="无法打开 PDF"),
        Sample("15_未传完的Word.docx",docx[:30],error="不是完整的 DOCX"),
        Sample("16_超过60页.pdf",text_pdf([f"PAGE {n}" for n in range(1,62)]),error="1 至 60 页"),
        Sample("17_空白Word.docx",encode(Document()),error="没有可识别的文字"),
    ]
    doc=legacy_doc(folder,supplied_doc)
    if doc:
        assert doc.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
        result.append(Sample("18_Word97–2003真实旧版.DOC",doc,("旧版","9614"),("9614",)))
    result.append(Sample("19_须替换_三页初稿.pdf",text_pdf(["DRAFT 7721","DRAFT 7722","DRAFT 7723"]),
                         ("7721","7722","7723"),("7721","7722","7723")))
    guidance="暂不支持 Excel 或 PowerPoint 附件，请导出为 PDF 后提交。"
    result.extend([Sample("20_首件尺码质检表.xlsx",size_chart(),error=guidance),
                   Sample("21_首件工艺培训.pptx",training_slides(),error=guidance)])
    return result


def verify_image(response, marker):
    """Validate text in delivered pixels independently of extracted database text."""
    assert response.status_code==200 and response.headers["content-type"]=="image/png", response.status_code
    with Image.open(io.BytesIO(response.content)) as img:
        assert img.size==(1000,1420)
        if marker=="colors":
            palette=img.convert("RGB").getcolors(img.width*img.height)
            for color in [(6,78,59),(229,160,56),(185,102,110)]:
                assert any(c==color and n>10000 for n,c in palette), color
            return
        body=img.crop((0,0,1000,1350)).convert("L").point(lambda p: 0 if p<115 else 255)
        run=subprocess.run([os.environ["ZFXX_TESSERACT"],"stdin","stdout","-l","eng","--psm","6"],
                           input=encode(body,"PNG"),capture_output=True,timeout=40,check=True)
        assert marker in re.sub(r"\s+","",run.stdout.decode()), (marker,run.stdout.decode())


def pipeline(items, folder):
    # This test runs in a fresh process. Discard all deployment DB overrides before importing server.
    os.environ.pop("ZFXX_TEST_DATABASE_URL",None)
    os.environ.pop("ZFXX_DATABASE_URL",None)
    from server.test_backend import BackendIntegration as Case, d
    Case.setUpClass()
    try:
        api=Case();client=api.client
        author,h=api.login()
        _,admin=api.login("admin","review qualify")
        results=[]
        def counts():
            with d.engine.connect() as c:
                return tuple(c.scalar(select(func.count()).select_from(table))
                             for table in (d.assets,d.attachment_parts,d.ledger,d.unlocks,d.audiences,d.designations))
        for i,sample in enumerate(items):
            print("验证",sample.name,flush=True)
            fields=dict(title=sample.name,summary="原创建档样例",type="资料",consent="true",source="测试生成",rightsHolder="测试作者")
            before=counts()
            r=client.post("/api/assets/upload",headers=h,data=fields,files={"file":(sample.name,sample.data)})
            if sample.error:
                assert r.status_code==sample.status and sample.error in r.json()["error"], (sample.name,r.status_code,r.text)
                assert counts()==before,sample.name
                results.append((sample,"拒绝 "+str(r.status_code)+"，"+r.json()["error"]));continue
            assert r.status_code==200,r.text
            aid=r.json()["id"];revision=1
            with d.engine.connect() as c:
                row=c.execute(select(d.assets).where(d.assets.c.id==aid)).one()
                assert row.filename==sample.name and row.original==sample.data
                if sample.tokens:
                    cursor=0
                    for token in sample.tokens:
                        index=row.content.find(token,cursor)
                        assert index>=0,(sample.name,token,row.content)
                        cursor=index+len(token)
            def verify_pending():
                pending=client.get("/api/admin/pending",headers=admin).json()["items"]
                current=next(x for x in pending if x["id"]==aid)
                assert current["pages"]==len(sample.pages) and current["revision"]==revision,current
                for page,marker in enumerate(sample.pages,1):
                    img=client.get(f"/api/admin/assets/{aid}/pages/{page}",headers=admin)
                    verify_image(img,marker)
                return img.content
            admin_last=verify_pending()
            if sample.name.startswith("19_"):
                api.post(f"admin/assets/{aid}/review",admin,dict(approve=False,reason="请替换为最终复核版本。",revision=1))
                bad=next(x for x in items if "文字误标PDF" in x.name)
                meta=dict(revision=1,consent=True)
                unchanged=counts()
                r=client.post(f"/api/assets/{aid}/resubmit/upload",headers=h,data={"metadata":json.dumps(meta)},files={"file":(bad.name,bad.data)})
                assert r.status_code==422 and counts()==unchanged,r.text
                info=client.get(f"/api/assets/{aid}/edit",headers=h).json()
                assert (info["revision"],info["filename"],info["status"])==(1,sample.name,"rejected")
                new_name="替换_三页终审.pdf"
                new_pdf=text_pdf(["REVISION 9811","REVISION 9812","REVISION 9813"])
                (folder/new_name).write_bytes(new_pdf)
                r=client.post(f"/api/assets/{aid}/resubmit/upload",headers=h,data={"metadata":json.dumps(meta)},files={"file":(new_name,new_pdf)})
                assert r.status_code==200 and r.json()["id"]==aid,r.text
                revision=2
                sample=Sample(sample.name,sample.data,pages=("9811","9812","9813"))
                admin_last=verify_pending()
            api.post(f"admin/assets/{aid}/review",admin,dict(approve=True,revision=revision))
            if i==0: api.post(f"admin/members/{author}/qualify",admin,dict(qualified=True))
            if sample.name.startswith("03_"):
                hits=client.get("/api/assets",headers=h,params={"q":"首件验收记录"}).json()["items"]
                assert any(x["id"]==aid for x in hits)
            paid=api.post(f"assets/{aid}/unlock",h,dict(confirmed=True,revision=revision))
            assert paid=={"pages":len(sample.pages),"charged":2},paid
            for page,marker in enumerate(sample.pages,1):
                image=client.get(f"/api/assets/{aid}/pages/{page}",headers=h)
                verify_image(image,marker)
            assert image.content!=admin_last
            if i in (0,1,4):
                (folder / f"会员水印预览_{i+1}.png").write_bytes(image.content)
            reread=api.post(f"assets/{aid}/unlock",h,dict(confirmed=True,revision=revision))
            assert reread["charged"]==0 and reread["pages"]==len(sample.pages)
            verify_image(client.get(f"/api/assets/{aid}/pages/{len(sample.pages)}",headers=h),sample.pages[-1])
            assert client.get(f"/api/assets/{aid}/pages/{len(sample.pages)+1}",headers=h).status_code==404
            results.append((sample,f"通过，{len(sample.pages)} 页；审核和阅读逐页验像，首次 2 分、同版本复阅 0 分。"))
        return results
    finally:
        Case.tearDownClass()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--legacy-doc",type=Path)
    args=parser.parse_args()
    tools={"ZFXX_TESSERACT":("tesseract","D:/Program Files/Tesseract-OCR/tesseract.exe"),
           "ZFXX_ANTIWORD":("antiword","D:/Program Files/Git/mingw64/bin/antiword.exe")}
    for key,(cmd,fallback) in tools.items():
        if not os.getenv(key):
            path=shutil.which(cmd) or (fallback if Path(fallback).is_file() else "")
            if path: os.environ[key]=path
    if not os.getenv("ZFXX_TESSERACT"): raise RuntimeError("完整验收需安装 Tesseract 及 chi_sim、eng 数据。")
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        items=samples(folder,args.legacy_doc)
        results=pipeline(items,folder)
        has_doc=any(v.name.endswith(".DOC") for v in items)
        report=["# 附件验收结果","",f"共 {len(results)} 个原创样本，在一次性 SQLite 数据库中调用实际服务接口。"
                "生成图像、PDF、Word 的过程全在本机完成。微信身份通过测试用回执建立，稿件解析、审核、扣分及逐页阅读均运行实际代码。",
                "", "| 文件 | 字节数 | 结果 |","|---|---:|---|"]
        for s,outcome in results: report.append(f"| {s.name} | {len(s.data):,} | {outcome} |")
        report.extend(["","混合 PDF 的原生文字页与扫描页均经审核及会员阅读。另以三页初稿走退回流程：错标替换失败保留原稿，再以三个新页码替换同一稿件并通过。"
                       "每项拒绝均核对稿件、附件索引、授权、积分及解锁表计数不变。", "",
                       "文字页以英文或数字标记核对实际返回的水印 PNG，纯色卡按三块标准色验像；DOCX 另核对中文表格和末段的提取顺序。"
                       "Word 阅读采用文字重排，表格会按行呈现；需要保留分页、插图和表格版式请转用 PDF。", "",
                       "真实 DOC 使用 Word 97–2003 二进制文件，并以 antiword 验证中英文提取。" if has_doc else "此机器缺少真实 DOC 生成条件，本次未覆盖 DOC。", "",
                       "复跑命令：在 ZFXX 根目录执行 `python checks/file_acceptance.py --output <输出目录>`。"
                       "测试样本生成需要 openpyxl、python-pptx；运行环境需要项目依赖、中文字体、Tesseract 中英文模型；旧版 DOC 需要 antiword。"
                       "未安装 Microsoft Word 的机器可另传 `--legacy-doc <本包中的真实旧版.DOC>`。", ""])
        if args.output:
            args.output.mkdir(parents=True,exist_ok=True)
            report_path=args.output/"附件验收报告.md"
            report_path.write_text("\n".join(report),encoding="utf-8")
            with zipfile.ZipFile(args.output/"附件验收样本及预览.zip","w",zipfile.ZIP_DEFLATED) as archive:
                for s in items: archive.writestr("样本/"+s.name,s.data)
                for f in folder.glob("会员水印预览*.png"): archive.write(f,"预览/"+f.name)
                archive.write(folder/"替换_三页终审.pdf","样本/替换_三页终审.pdf")
                archive.write(report_path,report_path.name)
        print(f"PASS {len(results)} generated sample cases; all isolated data removed.")


if __name__=="__main__":
    main()
