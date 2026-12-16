# -*- coding: utf-8 -*-
"""读 PDF 文字的回归用例：中文、折行、扫描页、加密、损坏、搜索索引。PDF 都是现场手写出来的，不依赖别的软件。
运行：python 服务端/test_pdf.py"""
import os, shutil, sqlite3, sys, tempfile
sys.modules['cryptography'] = None      # 即使这台电脑装了加密库也不许用：安装包里没有它，要测的是自带的那一份
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aes, pdftext, search
import pypdf
from pypdf._crypt_providers import crypt_provider

assert crypt_provider[0] == 'bid_assistant_pure_python', crypt_provider


def make_pdf(path, pages, image=(1, 1)):
    """pages：每页一个字符串（多行用换行分开）；None 表示这一页是扫描图片；
    或者一个列表 [(横坐标, 纵坐标, 文字或[文字, 往右挪的千分之几字宽, 文字…]), …]，按给的顺序写进文件（字号 10，每个字宽 10）。
    字体只给“字形编号 → 文字”的对照表，和真实的中文 PDF 一样。"""
    flat = lambda p: p if isinstance(p, str) else ''.join(''.join(a for a in t if isinstance(a, str)) for _, _, t in p)
    chars = sorted({c for p in pages if p for c in flat(p) if c != '\n'})
    cid = {c: i + 1 for i, c in enumerate(chars)}
    maps = ''.join('%d beginbfchar\n%s\nendbfchar\n' % (len(part), '\n'.join('<%04X> <%04X>' % (cid[c], ord(c)) for c in part))
                   for part in (chars[i:i + 100] for i in range(0, len(chars), 100)))
    cmap = ('/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n'
            '1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n%sendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend' % maps).encode()
    stream = lambda d, raw: b'<< %s /Length %d >>\nstream\n' % (d.encode(), len(raw)) + raw + b'\nendstream'
    objs = {1: b'<< /Type /Catalog /Pages 2 0 R >>',
            3: b'<< /Type /Font /Subtype /Type0 /BaseFont /AAAAAA+Hei /Encoding /Identity-H /DescendantFonts [4 0 R] /ToUnicode 5 0 R >>',
            4: b'<< /Type /Font /Subtype /CIDFontType2 /BaseFont /AAAAAA+Hei /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /DW 1000 >>',
            5: stream('', cmap),
            6: stream('/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8' % image, b'\x80' * (image[0] * image[1]))}
    kids = []
    for p in pages:
        n = len(objs) + 2
        if p is None:
            content = b'q 500 0 0 700 50 50 cm /Im1 Do Q'
        elif not isinstance(p, str):
            hexs = lambda t: '<%s>' % ''.join('%04X' % cid[c] for c in t)
            content = '\n'.join('BT /F1 10 Tf %d %d Td %s ET' % (x, y, hexs(t) + ' Tj' if isinstance(t, str) else '[%s] TJ' % ' '.join(hexs(a) if isinstance(a, str) else str(-a) for a in t))
                                for x, y, t in p).encode()
        else:
            content = '\n'.join('BT /F1 12 Tf 72 %d Td <%s> Tj ET' % (760 - 20 * k, ''.join('%04X' % cid[c] for c in line)) for k, line in enumerate(p.split('\n'))).encode()
        objs[n] = ('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> /XObject << /Im1 6 0 R >> >> >>' % (n + 1)).encode()
        objs[n + 1] = stream('', content)
        kids.append(n)
    objs[2] = ('<< /Type /Pages /Count %d /Kids [%s] >>' % (len(kids), ' '.join('%d 0 R' % k for k in kids))).encode()
    out, offsets = bytearray(b'%PDF-1.7\n%\xe2\xe3\xcf\xd3\n'), {}
    for n in sorted(objs):
        offsets[n] = len(out)
        out += b'%d 0 obj\n' % n + objs[n] + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1) + b''.join(b'%010d 00000 n \n' % offsets[n] for n in sorted(objs))
    out += b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, xref)
    with open(path, 'wb') as f:
        f.write(bytes(out))


PAGE1 = '第三章 投标人须知\n3.1 投标人须提供有效的营业执照复印件并加\n盖公章。\n3.2 投标人应提交法定代表人授权委托书原件。'
PAGE2 = '3.3 投标人须在开标前提交男西服样衣两套，样衣面料应与投标文件\n所列一致。\n3.4 投标保证金为人民币伍万元整。'

if __name__ == '__main__':
    # AES：标准文件 FIPS-197 附录 C 的三组向量，加解密都要对
    h = bytes.fromhex
    for key, ct in (('000102030405060708090a0b0c0d0e0f', '69c4e0d86a7b0430d8cdb78070b4c55a'),
                    ('000102030405060708090a0b0c0d0e0f1011121314151617', 'dda97ca4864cdfe06eaf70a0ec0d7191'),
                    ('000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f', '8ea2b7ca516745bfeafc49904b496089')):
        assert aes.ecb_encrypt(h(key), h('00112233445566778899aabbccddeeff')) == h(ct) and aes.ecb_decrypt(h(key), h(ct)) == h('00112233445566778899aabbccddeeff')
    key, iv, data = bytes(range(32)), bytes(range(16)), bytes(range(256)) * 3
    assert aes.cbc_decrypt(key, iv, aes.cbc_encrypt(key, iv, data)) == data and aes.cbc_encrypt(key, iv, data)[:16] != aes.ecb_encrypt(key, data)[:16]
    try:
        aes.ecb_decrypt(key, b'x' * 15)
        raise SystemExit('长度不对应当报错')
    except ValueError:
        pass

    d = tempfile.mkdtemp()
    try:
        # 中文文字能读出来；被版面折断的句子接回去，分条的不接；页与页分开
        f = os.path.join(d, '招标文件.pdf')
        make_pdf(f, [PAGE1, PAGE2])
        r = pdftext.extract(f)
        assert r['pages'] == r['read'] == 2 and r['scanned'] == [] and not r['encrypted'], r
        assert r['text'] == ('第三章 投标人须知\n3.1 投标人须提供有效的营业执照复印件并加盖公章。\n3.2 投标人应提交法定代表人授权委托书原件。\n'
                             '3.3 投标人须在开标前提交男西服样衣两套，样衣面料应与投标文件所列一致。\n3.4 投标保证金为人民币伍万元整。'), r['text']
        assert pdftext.summary(r) == ''
        assert pdftext.unwrap('以下为空。\n下一段\n3.1 条款（\n见附件）') == '以下为空。\n下一段\n3.1 条款（见附件）'

        # 同一行里的字在文件里不按从左到右存放（引号、破折号常用另一种字体，被单独存在前面）：按位置排回去
        odd = os.path.join(d, '乱序.pdf')
        # 一行：供货期限——为“三十天”以内。  破折号和引号存成一组（只记“往右挪多少”），正文存成另一组，正文中间留着空档
        make_pdf(odd, [[(72, 700, '供货'), (112, 700, ['——', 1000, '“', 3000, '”']), (92, 700, ['期限', 2000, '为', 1000, '三十天', 1000, '以内。']),
                        (72, 680, '序号'), (300, 680, '名称')]])
        assert pdftext.extract(odd)['text'] == '供货期限——为“三十天”以内。\n序号 名称', pdftext.extract(odd)['text']
        # 真实文件里见过的位置：引号比汉字窄，正文给它留的空档不到半个字
        real = [(353.8, 0, '培罗成', 9.5), (382.2, 0, '以', 9.5), (395.9, 0, '创', 9.5), (391.8, 0, '“', 9.5, 395.9), (500.4, 0, '”', 9.5, 504.6), (405.4, 0, '造时尚', 9.5),
                (433.9, 0, '的商务服饰文化', 9.5), (504.6, 0, '为己', 9.5)]
        assert pdftext.merge_line(real) == '培罗成以“创造时尚的商务服饰文化”为己', pdftext.merge_line(real)
        assert pdftext.merge_line([(72, 0, '☑', 10), (84, 0, '营业执照', 10), (300, 0, '□', 10), (312, 0, '其他', 10)]) == '☑营业执照 □其他'
        assert pdftext.merge_line([(72, 0, 'ISO', 10, 90), (93, 0, '9001', 10, 115), (115, 0, '认证', 10)]) == 'ISO 9001认证'
        assert pdftext.merge_line([(72, 0, '序号', 10), (200, 0, '证书名称', 10), (400, 0, 'ISO 9001', 10)]) == '序号 证书名称 ISO 9001'

        # 每页都重复的页眉页脚（页码不同也算）去掉，页眉只留第一次出现的；跨页被拦腰截断的句子接回去；章节标题不和正文接在一起
        many = os.path.join(d, '带页眉页脚.pdf')
        body = ['第一章 总则\n本项目采购职业装一批，交货地点为采购人指定的', '各分支机构所在地。\n第二章 资格要求\n投标人须具有独立法人资格。',
                '第三章 评标办法\n采用综合评分法。', '第四章 合同条款\n质保期两年。', '第五章 附件\n见附表。']
        make_pdf(many, ['某某银行行服采购项目招标文件\n%s\n第 %d 页 共 5 页' % (t, n + 1) for n, t in enumerate(body)])
        t = pdftext.extract(many)['text']
        assert t.count('某某银行行服采购项目招标文件') == 1 and '共 5 页' not in t and '交货地点为采购人指定的各分支机构所在地。' in t, t
        assert all(x in t for x in ('第一章 总则', '第二章 资格要求', '第三章 评标办法', '质保期两年。', '第五章 附件'))
        assert '\n第一章 总则\n本项目采购职业装一批' in t and '\n第三章 评标办法\n采用综合评分法。\n' in t, t

        # 只读前几页时要说清楚
        r1 = pdftext.extract(f, max_pages=1)
        assert r1['read'] == 1 and '3.3' not in r1['text'] and pdftext.summary(r1) == '共 2 页，只读了前 1 页'

        # 夹着扫描页：读得出的照读，读不出的页码要报出来；整份都是扫描件则没有文字
        mixed = os.path.join(d, '夹扫描页.pdf')
        make_pdf(mixed, [PAGE1, None, PAGE2, None])
        r = pdftext.extract(mixed)
        assert r['scanned'] == [2, 4] and '3.4 投标保证金' in r['text'] and pdftext.summary(r) == '有 2 页是扫描图片，读不出文字（第 2、4 页），这几页里的内容没有读到', r
        scan = os.path.join(d, '扫描件.pdf')
        make_pdf(scan, [None, None, None])
        r = pdftext.extract(scan)
        assert r['text'] == '' and r['scanned'] == [1, 2, 3]

        # 带“禁止复制”限制的 PDF（打开不要密码，内容是加密的）：三种常见加密方式都能读，结果和没加密的一样
        plain = pdftext.extract(f)['text']
        for alg in ('RC4-128', 'AES-128', 'AES-256'):
            w = pypdf.PdfWriter(clone_from=pypdf.PdfReader(f))
            w.encrypt('', owner_password='只有招标方知道', algorithm=alg, permissions_flag=pypdf.constants.UserAccessPermissions.PRINT)
            enc = os.path.join(d, '限制复制_%s.pdf' % alg)
            w.write(enc)
            raw = open(enc, 'rb').read()
            assert b'/Encrypt' in raw and '营业执照'.encode('utf-16-be') not in raw
            r = pdftext.extract(enc)
            assert r['encrypted'] and r['text'] == plain, (alg, r['text'][:60])
        # 打开就要密码的：明确说读不了
        w = pypdf.PdfWriter(clone_from=pypdf.PdfReader(f))
        w.encrypt('1234', owner_password='x', algorithm='AES-256')
        locked = os.path.join(d, '要密码.pdf')
        w.write(locked)
        for path, word in ((locked, '要输入密码'), (os.path.join(d, '假.pdf'), '不是有效的 PDF'), (os.path.join(d, '半截.pdf'), '不是有效的 PDF')):
            if '假' in path:
                open(path, 'wb').write(b'this is not a pdf at all')
            if '半截' in path:
                open(path, 'wb').write(open(f, 'rb').read()[:120])
            try:
                pdftext.extract(path)
                raise SystemExit('应当报错：' + word)
            except pdftext.PdfError as e:
                assert word in str(e), e

        # 搜索：PDF 的文字进索引；扫描件、要密码的、坏的只记文件名
        assert search.extract(f) == (plain, '正文可搜')
        assert search.extract(scan) == ('', '仅文件名') and search.extract(locked) == ('', '仅文件名') and search.extract(os.path.join(d, '假.pdf')) == ('', '仅文件名')
        lib = os.path.join(d, '资料库')
        os.makedirs(lib)
        shutil.copy(f, os.path.join(lib, '某项目招标文件.pdf'))
        shutil.copy(scan, os.path.join(lib, '营业执照扫描件.pdf'))
        db = os.path.join(d, '索引.db')
        con = sqlite3.connect(db)      # 模拟旧版本留下的索引：PDF 只有文件名
        con.execute('CREATE TABLE files (lib TEXT, path TEXT, name TEXT, size INTEGER, mtime REAL, kind TEXT, note TEXT, body TEXT, hay TEXT, PRIMARY KEY (lib, path))')
        st = os.stat(os.path.join(lib, '某项目招标文件.pdf'))
        con.execute('INSERT INTO files VALUES (?,?,?,?,?,?,?,?,?)', ('资料库', '某项目招标文件.pdf', '某项目招标文件.pdf', st.st_size, st.st_mtime, '仅文件名', '', '', '某项目招标文件.pdf'))
        con.commit()
        con.close()
        ix = search.Index(db, {'资料库': lib})
        ix.refresh(force=True)
        hits = ix.search('授权委托书')
        assert [(x['name'], x['kind']) for x in hits] == [('某项目招标文件.pdf', '正文可搜')], hits       # 升级后自动重读，不用手动重建
        assert [(x['name'], x['kind']) for x in ix.search('营业执照扫描件')] == [('营业执照扫描件.pdf', '仅文件名')]
        assert ix.status()['libs']['资料库']['正文可搜'] == 1
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print('AES 标准向量、中文与折行、限页、扫描页、三种加密、要密码、损坏文件、搜索索引与升级重读场景通过')
