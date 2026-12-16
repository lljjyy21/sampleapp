# -*- coding: utf-8 -*-
"""扫描件文字识别的回归用例。运行：python 服务端/test_ocr.py
图片和 PDF 都是现场手写出来的，不依赖别的软件。识别引擎用假的顶替；主机上装了真引擎的话，最后用自带的测试图片真识别一次。"""
import os, shutil, struct, sys, tempfile, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ocr, pdftext, search, test_pdf
from vendor import pypdf


def pdf_with_images(path, images, form=False):
    """images：[(图片字典里的文字, 数据流字节)]，全放在同一页上。form=True 时图片包在一层表单对象里。"""
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Count 1 /Kids [3 0 R] >>', b'']
    names = []
    for dic, data in images:
        objs.append(('<< /Type /XObject /Subtype /Image %s /Length %d >>\nstream\n' % (dic, len(data))).encode() + data + b'\nendstream')
        names.append('/Im%d %d 0 R' % (len(names), len(objs)))
    res = '<< /XObject << %s >> >>' % ' '.join(names)
    if form:
        objs.append(('<< /Type /XObject /Subtype /Form /BBox [0 0 1 1] /Resources %s /Length 0 >>\nstream\n\nendstream' % res).encode())
        res = '<< /XObject << /Fm0 %d 0 R >> >>' % len(objs)
    objs[2] = ('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources %s >>' % res).encode()
    out, offs = b'%PDF-1.4\n', []
    for i, b in enumerate(objs):
        offs.append(len(out))
        out += b'%d 0 obj\n' % (i + 1) + b + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1) + b''.join(b'%010d 00000 n \n' % o for o in offs)
    out += b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, xref)
    with open(path, 'wb') as f:
        f.write(out)


def read_png(data):
    """→ (宽, 高, 位数, 颜色类型, 调色板, 各行的原始字节)"""
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    i, chunks = 8, {}
    while i < len(data):
        n, tag = struct.unpack('>I4s', data[i:i + 8])
        body = data[i + 8:i + 8 + n]
        assert struct.unpack('>I', data[i + 8 + n:i + 12 + n])[0] == zlib.crc32(tag + body) & 0xffffffff
        chunks[tag] = chunks.get(tag, b'') + body
        i += 12 + n
    w, h, bits, ctype = struct.unpack('>IIBB', chunks[b'IHDR'][:10])
    raw = zlib.decompress(chunks[b'IDAT'])
    row = len(raw) // h
    assert all(raw[k * row] == 0 for k in range(h))
    return w, h, bits, ctype, chunks.get(b'PLTE'), b''.join(raw[k * row + 1:(k + 1) * row] for k in range(h))


d = tempfile.mkdtemp()
try:
    # 收拾识别结果：汉字之间的空格去掉，英文和数字之间的留着
    assert ocr.clean('投 标 文 件\r\n\n  第 3 章　须 知 ：营 业 执 照 （ 复 印 件 ）\x0cISO 9001 认 证  ') == '投标文件\n第 3 章须知：营业执照（复印件）\nISO 9001 认证'
    assert ocr.useful('营业执照统一社会信用代码') and not ocr.useful('| . ~ 一 。') and not ocr.useful('')

    # PDF 里各种存法的图片 → 识别引擎能读的图片文件
    W = H = 320
    gray = bytes((x + y) % 256 for y in range(H) for x in range(W))
    rgb = bytes(v for y in range(H) for x in range(W) for v in (x % 256, y % 256, 7))
    bw = bytes((0xF0 if y % 2 else 0x0F) for y in range(H) for _ in range(W // 8))
    size = '/Width %d /Height %d' % (W, H)
    cases = [
        (size + ' /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode', zlib.compress(gray)),
        (size + ' /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode', zlib.compress(rgb)),
        (size + ' /ColorSpace /DeviceGray /BitsPerComponent 1 /Filter /FlateDecode', zlib.compress(bw)),
        (size + ' /ColorSpace /DeviceGray /BitsPerComponent 1 /Decode [1 0] /Filter /FlateDecode', zlib.compress(bw)),
        (size + ' /ColorSpace [/Indexed /DeviceRGB 3 <000000 ff0000 00ff00 ffffff>] /BitsPerComponent 8 /Filter /FlateDecode', zlib.compress(bytes(v % 4 for v in gray))),
        (size + ' /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode', b'\xff\xd8\xff\xe0JPEG-BYTES\xff\xd9'),
    ]
    pdf_with_images(os.path.join(d, 'a.pdf'), cases)
    got = ocr.page_images(pypdf.PdfReader(os.path.join(d, 'a.pdf')).pages[0])
    assert [e for e, _ in got] == ['.png', '.png', '.png', '.png', '.png', '.jpg'], [e for e, _ in got]
    assert read_png(got[0][1]) == (W, H, 8, 0, None, gray)
    assert read_png(got[1][1]) == (W, H, 8, 2, None, rgb)
    assert read_png(got[2][1]) == (W, H, 1, 0, None, bw)
    assert read_png(got[3][1]) == (W, H, 1, 0, None, bytes(255 - v for v in bw))                 # 反着存的黑白翻回来
    assert read_png(got[4][1]) == (W, H, 8, 3, bytes.fromhex('000000ff000000ff00ffffff'), bytes(v % 4 for v in gray))
    assert got[5][1] == b'\xff\xd8\xff\xe0JPEG-BYTES\xff\xd9'                                   # JPEG 原样取出
    # 传真压缩的黑白页包成 TIFF；认不了的（JBIG2、CMYK、镂空图案、图标大小的小图）跳过，不出错
    odd = [
        (size + ' /ColorSpace /DeviceGray /BitsPerComponent 1 /Filter /CCITTFaxDecode /DecodeParms << /K -1 /Columns %d /Rows %d >>' % (W, H), b'\x00\x10\x01' * 20),
        (size + ' /ColorSpace /DeviceGray /BitsPerComponent 1 /Filter /JBIG2Decode', b'\x00' * 40),
        (size + ' /ColorSpace /DeviceCMYK /BitsPerComponent 8 /Filter /FlateDecode', zlib.compress(b'\x00' * (W * H * 4))),
        (size + ' /ImageMask true /BitsPerComponent 1 /Filter /FlateDecode', zlib.compress(bw)),
        ('/Width 64 /Height 64 /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode', zlib.compress(b'\x80' * 4096)),
        (size + ' /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode', zlib.compress(gray[:1000])),          # 数据不够一张图
    ]
    pdf_with_images(os.path.join(d, 'b.pdf'), odd)
    got = ocr.page_images(pypdf.PdfReader(os.path.join(d, 'b.pdf')).pages[0])
    assert [e for e, _ in got] == ['.tif'] and got[0][1][:4] in (b'II*\x00', b'MM\x00*'), [(e, x[:8]) for e, x in got]
    # 一页最多取 6 张；包在表单对象里的图片也找得到
    pdf_with_images(os.path.join(d, 'c.pdf'), [cases[0]] * 9, form=True)
    assert len(ocr.page_images(pypdf.PdfReader(os.path.join(d, 'c.pdf')).pages[0])) == ocr.MAX_IMAGES

    # 找引擎：哪种能用用哪种，都没有就是 None
    real = (ocr._probe_windows, ocr._probe_tesseract, ocr.recognize_files)
    ocr._probe_windows, ocr._probe_tesseract = (lambda: {'ok': False, 'detail': '主机不是 Windows'}), (lambda: {'ok': False, 'detail': '没有安装'})
    assert [e['ok'] for e in ocr.engines(refresh=True)] == [False, False] and ocr.local_engine() is None
    assert ocr.recognize_pages({1: None}) == {}                                                 # 没有引擎：什么都不做
    try:
        ocr.recognize_image(os.path.join(d, 'a.pdf'))
        raise SystemExit('没有引擎应当报错')
    except ocr.OcrError:
        pass
    ocr._probe_tesseract = lambda: {'ok': True, 'detail': '带简体中文语言包', 'exe': 'tesseract', 'osd': True}
    assert ocr.local_engine() is None and ocr.engines(refresh=True)[0]['ok'] and ocr.local_engine() == 'tesseract'      # 检测结果记住，点“重新检测”才再查
    ocr._probe_windows = lambda: {'ok': True, 'detail': '识别语言 zh-Hans-CN'}
    assert [e['id'] for e in ocr.engines(refresh=True) if e['ok']] == ['tesseract', 'windows'] and ocr.local_engine() == 'tesseract'     # 两种都能用：先用 Tesseract
    ocr._probe_tesseract = lambda: {'ok': False, 'detail': '没有安装'}
    assert ocr.engines(refresh=True)[0]['ok'] is False and ocr.local_engine() == 'windows'                                    # 只有 Windows 自带的能用：用它
    # 安装包自带的 Tesseract：只在 Windows 上认；用自带的语言包，不受主机上别的设置影响
    assert ocr._tess_env(os.path.join(ocr.BUNDLED, 'tesseract.exe'))['TESSDATA_PREFIX'] == os.path.join(ocr.BUNDLED, 'tessdata')
    assert 'TESSDATA_PREFIX' not in ocr._tess_env('/usr/bin/tesseract') or os.environ.get('TESSDATA_PREFIX')
    assert os.path.basename(ocr.BUNDLED) == 'tesseract' and os.path.dirname(ocr.BUNDLED) == os.path.dirname(os.path.dirname(os.path.abspath(ocr.__file__)))

    # 按页识别：一页几张图的文字接在一起；零星乱码的页不算
    calls = []
    def fake(paths, engine, ai_fn=None):
        calls.append((engine, [os.path.basename(p) for p in paths]))
        return ['营业执照 统一社会信用代码 91330200' if '_0' in p else ('有效期至 2030 年 12 月 31 日' if 'p00001' in p else '') for p in paths]
    ocr.recognize_files = fake
    two = pypdf.PdfReader(os.path.join(d, 'a.pdf')).pages[0]
    assert ocr.recognize_pages({1: two}) == {1: '营业执照 统一社会信用代码 91330200' + '\n有效期至 2030 年 12 月 31 日' * 5}
    assert calls == [('windows', ['p00001_%d%s' % (k, '.jpg' if k == 5 else '.png') for k in range(6)])], calls
    ocr.recognize_files = lambda paths, engine, ai_fn=None: ['| .' for _ in paths]
    assert ocr.recognize_pages({1: two}) == {}

    # 读 PDF：扫描页识别出来的文字按页码接回原位；识别出错不影响别的页；页数有上限
    mixed = os.path.join(d, '夹扫描页.pdf')
    test_pdf.make_pdf(mixed, ['第一章 招标公告\n本项目采购一批银行行服，欢迎合格的投标人参加投标。', None, '第三章 评分办法\n价格分三十分，商务分三十分，技术分四十分。', None], image=(400, 400))
    r = pdftext.extract(mixed, ocr=lambda pages: {n: '第二章 投标人须知（第 %d 页识别出的文字）' % n for n in pages if n == 2})
    assert r['ocr'] == [2] and r['scanned'] == [4], r
    assert r['text'].index('第一章') < r['text'].index('第二章 投标人须知（第 2 页识别出的文字）') < r['text'].index('第三章'), r['text']
    assert pdftext.summary(r) == '有 1 页是扫描图片，文字是识别出来的，可能有错字，请对照原件（第 2 页）；有 1 页是扫描图片，读不出文字（第 4 页），这几页里的内容没有读到'
    def broken(pages):
        raise RuntimeError('引擎坏了')
    r = pdftext.extract(mixed, ocr=broken)
    assert r['ocr'] == [] and r['scanned'] == [2, 4] and '第一章' in r['text']
    asked = []
    pdftext.extract(mixed, ocr=lambda pages: asked.append(sorted(pages)) or {}, ocr_pages=1)
    assert asked == [[2]]
    assert pdftext.extract(mixed)['scanned'] == [2, 4]                                          # 不给识别函数：和以前一样

    # 搜索：资料库、模板库里的图片和扫描 PDF 排队识别，识别出的文字能搜；图片库里的照片不识别
    class Fake:
        ready, log = True, []
        useful = staticmethod(ocr.useful)
        def local_engine(self):
            return 'fake' if self.ready else None
        def recognize_image(self, path):
            self.log.append(os.path.basename(path))
            return '' if '空白' in path else '营业执照 统一社会信用代码 91330200MA2XXXXXXX 宁波某某服饰有限公司'
        def recognize_pages(self, pages):
            self.log.append('pdf 第 %s 页' % '、'.join(map(str, sorted(pages))))
            return {n: '质量管理体系认证证书 证书编号 00123Q456\n附件%s：认证范围说明，第 %d 页' % ('甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥天地玄黄'[n], n) for n in pages}
    libs = {k: os.path.join(d, k) for k in ('资料库', '模板库', '图片库')}
    for v in libs.values():
        os.makedirs(v)
    for name in ('资料库/执照.jpg', '资料库/空白页.png', '图片库/门店照片.jpg'):
        with open(os.path.join(d, name), 'wb') as f:
            f.write(b'\xff\xd8' + name.encode())
    test_pdf.make_pdf(os.path.join(libs['资料库'], '体系证书.pdf'), [None] * 25, image=(400, 400))
    shutil.copy(mixed, os.path.join(libs['模板库'], '招标文件范本.pdf'))                          # 有文字层的 PDF 不排队
    fk = Fake()
    ix = search.Index(os.path.join(d, '索引.db'), libs, ocr=fk, background=False)
    ix.refresh(force=True)
    st = ix.status()['libs']
    assert st['资料库']['等待识别'] == 3 and st['图片库']['仅文件名'] == 1 and st['模板库']['正文可搜'] == 1 and ix.ocr_pending() == 3, st
    assert [x['name'] for x in ix.search('执照')] == ['执照.jpg'] and ix.search('信用代码') == []          # 识别完之前按文件名照样能找到
    while ix.ocr_step():
        pass
    st = ix.status()['libs']['资料库']
    assert (st['识别可搜'], st['仅文件名'], st['等待识别']) == (2, 1, 0), st
    hit = ix.search('信用代码')[0]
    assert (hit['name'], hit['kind'], hit['where']) == ('执照.jpg', '识别可搜', ['识别出的文字']) and '91330200' in hit['snippets'][0], hit
    assert [x['name'] for x in ix.search('00123Q456')] == ['体系证书.pdf'] and len(ix.search('附件戌')) == 1 and ix.search('附件亥') == []   # 每份只识别前 20 页
    assert sorted(fk.log) == sorted(['执照.jpg', '空白页.png', 'pdf 第 %s 页' % '、'.join(map(str, range(1, 21)))]), fk.log
    # 识别过的不重复识别：平时更新、全部重读都直接用上次的结果；文件换了才重新识别
    n = len(fk.log)
    ix.refresh(force=True)
    assert ix.rebuild()[0] == 5 and ix.ocr_pending() == 0 and len(fk.log) == n and ix.search('信用代码')[0]['kind'] == '识别可搜'
    with open(os.path.join(libs['资料库'], '执照.jpg'), 'wb') as f:
        f.write(b'\xff\xd8 new scan, different size')
    ix.refresh(force=True)
    assert ix.ocr_pending() == 1 and ix.ocr_step() and not ix.ocr_step() and len(fk.log) == n + 1
    os.remove(os.path.join(libs['资料库'], '执照.jpg'))
    ix.refresh(force=True)
    assert ix.search('信用代码') == [] and ix.db.execute("SELECT count(*) FROM ocr WHERE path='执照.jpg'").fetchone()[0] == 0
    # 识别引擎是后来才装的：以前只记了文件名的，装好后自动补排队
    fk2 = Fake()
    fk2.ready, fk2.log = False, []
    ix2 = search.Index(os.path.join(d, '索引2.db'), libs, ocr=fk2, background=False)
    ix2.refresh(force=True)
    assert ix2.ocr_pending() == 0 and not ix2.ocr_step() and ix2.status()['libs']['资料库']['仅文件名'] == 2
    fk2.ready = True
    ix2.refresh(force=True)
    assert ix2.ocr_pending() == 2
    while ix2.ocr_step():
        pass
    ix2.refresh(force=True)
    assert ix2.ocr_pending() == 0 and [x['name'] for x in ix2.search('00123Q456')] == ['体系证书.pdf']         # 认不出字的空白页不会反复排队
    # 没给识别模块的索引和以前一样
    ix3 = search.Index(os.path.join(d, '索引3.db'), libs)
    ix3.refresh(force=True)
    assert ix3.ocr_pending() == 0 and ix3.status()['libs']['资料库']['仅文件名'] == 2

    # 真引擎：主机上装了就用自带的测试图片真识别一次
    ocr._probe_windows, ocr._probe_tesseract, ocr.recognize_files = real
    engine = (ocr.engines(refresh=True), ocr.local_engine())[1]
    if engine:
        r = ocr.self_test(engine)
        assert r['ok'], r
        real_note = '；真引擎（%s）识别自带测试图片：%s，%.1f 秒' % (ocr.LABELS[engine], r['text'], r['seconds'])
    else:
        real_note = '；这台机器没有装识别引擎，真识别一项没有跑'
finally:
    shutil.rmtree(d, ignore_errors=True)
print('收拾文字、七种图片存法、认不了的跳过、找引擎、按页识别、识别文字接回原位、搜索排队与不重复识别场景通过' + real_note)
