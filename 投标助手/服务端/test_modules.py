# -*- coding: utf-8 -*-
"""模块库的回归用例：拆分、改段落、换顺序拼装、改客户名、成品结构检查。运行：python 服务端/test_modules.py"""
import base64, os, shutil, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modules, vi

W = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
     'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
     'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')
REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'


def p(text, style=None, extra=''):
    return '<w:p><w:pPr>%s%s</w:pPr><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % ('<w:pStyle w:val="%s"/>' % style if style else '', extra, text)


def split_runs(a, b):
    """一个名字拆在两个 run 里（Word 里很常见）。"""
    return '<w:p><w:r><w:t>致：%s</w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>%s</w:t></w:r></w:p>' % (a, b)


def image(rid):
    return ('<w:p><w:r><w:drawing><wp:inline><wp:extent cx="900000" cy="900000"/><wp:docPr id="1" name="图"/><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic><pic:nvPicPr><pic:cNvPr id="1" name="图"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="%s"/></pic:blipFill><pic:spPr/></pic:pic>'
            '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>' % rid)


def table():
    cell = lambda t: '<w:tc><w:tcPr><w:tcW w:w="3000" w:type="dxa"/></w:tcPr>%s</w:tc>' % p(t)
    return '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr><w:tr>%s%s</w:tr><w:tr>%s%s</w:tr></w:tbl>' % (cell('序号'), cell('证书名称'), cell('1'), cell('质量管理体系认证证书'))


def docx(path, body, png=PNG):
    sty = lambda sid, lvl: '<w:style w:type="paragraph" w:styleId="%s"><w:name w:val="heading %d"/><w:pPr><w:outlineLvl w:val="%d"/></w:pPr></w:style>' % (sid, lvl, lvl - 1)
    files = {
        '[Content_Types].xml': '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
                               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                               '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>',
        '_rels/.rels': '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="%s/officeDocument" Target="word/document.xml"/></Relationships>' % REL,
        'word/_rels/document.xml.rels': '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="%s/styles" Target="styles.xml"/>'
                                        '<Relationship Id="rId5" Type="%s/image" Target="media/image1.png"/></Relationships>' % (REL, REL),
        'word/document.xml': '<w:document %s><w:body>%s</w:body></w:document>' % (W, body),
        'word/styles.xml': '<w:styles %s><w:style w:type="paragraph" w:default="1" w:styleId="a"><w:name w:val="Normal"/></w:style>%s</w:styles>' % (W, ''.join(sty(str(i), i) for i in (1, 2, 3))),
    }
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, t in files.items():
            z.writestr(n, t)
        z.writestr('word/media/image1.png', png)


def text_of(path):
    with zipfile.ZipFile(path) as z:
        return z.read('word/document.xml').decode('utf-8'), z.namelist()


LAND = '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/></w:sectPr>'
BODY = (p('第一部分：商务部分', '1')
        + p('一、投标函', '2') + split_runs('某某银行', '股份有限公司') + p('我方愿意按招标文件要求承担本项目，交货期 30 天。')
        + p('二、资质证书', '2') + p('我公司通过了质量管理体系认证。') + table()
        + p('（一）质量体系', '3') + p('证书扫描件如下。') + image('rId5')
        + p('（二）环境体系', '3') + p('某某银行项目适用的环境管理体系证书如下。')
        + p('', None, '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>')
        + p('第二部分：经济部分', '1')
        + p('一、报价表', '2') + p('报价明细见下表。') + table()
        + LAND)

tmp = tempfile.mkdtemp()
try:
    src = os.path.join(tmp, '旧标书.docx')
    docx(src, BODY)
    lib = os.path.join(tmp, '模块库', '旧标书')
    info = modules.split(src, lib)
    ms = info['modules']
    assert [m['title'] for m in ms] == ['商务部分', '投标函', '资质证书', '质量体系', '环境体系', '经济部分', '报价表'], [m['title'] for m in ms]
    assert [m['level'] for m in ms] == [1, 2, 2, 3, 3, 1, 2]
    assert ms[3]['path'] == ['商务部分', '资质证书'] and ms[3]['images'] == 1 and ms[2]['tables'] == 1 and ms[6]['landscape'] and not ms[1]['landscape'], ms
    assert info['unify']['content_unchanged'] and modules.load_index(lib)['modules'] == ms
    for m in ms:   # 每个模块自己就是一份能打开的 Word，而且只带自己用到的图片
        xml, names = text_of(os.path.join(lib, m['file']))
        assert ('word/media/image1.png' in names) == (m['images'] == 1), (m['title'], names)
        left = [i['label'] for i in vi.check(os.path.join(lib, m['file']))['items'] if '页眉' not in i['label'] and '页脚' not in i['label']]
        assert not left, (m['title'], left)       # 模块不带页眉页脚（拼装时统一加），其余已符合 VI

    # 查看和修改段落
    f1 = os.path.join(lib, ms[1]['file'])
    ps = modules.module_paragraphs(f1)
    assert [x['text'] for x in ps] == ['一、投标函', '致：某某银行股份有限公司', '我方愿意按招标文件要求承担本项目，交货期 30 天。'], ps
    assert [x['text'] for x in modules.module_paragraphs(f1, '交货期 承担')] == [ps[2]['text']] and modules.module_paragraphs(f1, '没有这个词') == []
    modules.rewrite_paragraph(f1, ps[2]['i'], ps[2]['text'], '我方承诺严格按照招标文件要求履行本项目，交货期 30 天。')
    assert modules.module_paragraphs(f1)[2]['text'].startswith('我方承诺严格') and os.path.exists(os.path.join(lib, '_改前备份_' + ms[1]['file']))
    try:
        modules.rewrite_paragraph(f1, ps[2]['i'], ps[2]['text'], '第二个人拿着旧文字来改')
        raise SystemExit('别人改过的段落应当拒绝')
    except ValueError:
        pass

    # 换顺序拼装：经济部分放前面，去掉“投标函”，客户名换成新的（包括拆在两个 run 里的）
    order = [5, 6, 0, 2, 4, 3]
    out = os.path.join(tmp, '新标书.docx')
    rep = modules.assemble([os.path.join(lib, ms[i]['file']) for i in order], out, {'project': '东方证券职业装采购项目', 'doc_name': '投标文件', 'company': '宁波培罗成集团有限公司'},
                           {'某某银行': '东方证券', '某某银行股份有限公司': '东方证券股份有限公司'})
    xml, names = text_of(out)
    flat = vi.text_of(xml)
    assert rep['modules'] == 6 and rep['images'] == 1 and len([n for n in names if n.startswith('word/media/')]) >= 1, rep
    for want in ('第一部分：经济部分', '一、报价表', '第二部分：商务部分', '一、资质证书', '（一）环境体系', '（二）质量体系', '东方证券项目适用', '东方证券职业装采购项目'):
        assert want in flat, want
    assert '某某银行' not in flat and '投标函' not in flat and '二、资质证书' not in flat
    assert flat.index('第一部分：经济部分') < flat.index('第二部分：商务部分') and flat.index('（一）环境体系') < flat.index('（二）质量体系')
    assert rep['renamed'] == {'某某银行股份有限公司': 0, '某某银行': 1}, rep['renamed']      # 这次去掉了投标函，只剩一处
    assert 'TOC \\o' in xml and 'w:orient="landscape"' in xml
    assert vi.check(out)['total'] == 0, vi.check(out)['items']
    fc = modules.final_check(out)
    assert fc['total'] == 0 and fc['headings'] == 6 and not any(x['kind'] == '没有目录' for x in fc['info']), fc

    # 带上投标函再拼：拆在两个 run 里的全称要按全称换，不能被简称先吃掉
    out2 = os.path.join(tmp, '新标书2.docx')
    rep2 = modules.assemble([os.path.join(lib, ms[i]['file']) for i in (0, 1, 2)], out2, {'project': '测试'}, {'某某银行': '东方证券', '某某银行股份有限公司': '东方证券有限责任公司'})
    assert '致：东方证券有限责任公司' in vi.text_of(text_of(out2)[0]) and rep2['renamed'] == {'某某银行股份有限公司': 1, '某某银行': 0}, rep2['renamed']

    # 两份来源的模块拼在一起：同名不同内容的图片都要留下
    src_b = os.path.join(tmp, '另一份.docx')
    png_b = PNG[:-20] + bytes(reversed(PNG[-20:]))
    docx(src_b, p('第一部分：案例', '1') + p('一、银行案例', '2') + p('案例照片。') + image('rId5') + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>', png_b)
    lib_b = os.path.join(tmp, '模块库', '另一份')
    mb = modules.split(src_b, lib_b)['modules']
    out3 = os.path.join(tmp, '新标书3.docx')
    rep3 = modules.assemble([os.path.join(lib, ms[0]['file']), os.path.join(lib, ms[2]['file']), os.path.join(lib, ms[3]['file']), os.path.join(lib_b, mb[1]['file'])], out3, {'project': '测试'})
    xml3, names3 = text_of(out3)
    with zipfile.ZipFile(out3) as z:
        media = {z.read(n) for n in names3 if n.startswith('word/media/')}
    assert PNG in media and png_b in media and rep3['images'] == 2 and '二、银行案例' in vi.text_of(xml3), rep3
    assert modules.final_check(out3)['total'] == 0 and vi.check(out3)['total'] == 0

    # 成品结构检查能发现：编号断了、图片丢了；没有目录只提醒
    bad = os.path.join(tmp, '坏.docx')
    docx(bad, p('一、甲', '2') + p('正文。') + p('三、乙', '2') + p('正文。') + image('rId7') + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>')
    fc = modules.final_check(bad)
    assert sorted(x['kind'] for x in fc['items']) == ['图片缺失', '标题编号不连续'] and any(x['kind'] == '没有目录' for x in fc['info']), fc
    assert '二、' in [x for x in fc['items'] if x['kind'] == '标题编号不连续'][0]['text']
    blank = os.path.join(tmp, '空.docx')
    docx(blank, p('没有标题的文档，法定代表人：________') + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>')
    fc = modules.final_check(blank)
    assert [x['kind'] for x in fc['items']] == ['没有标题'] and any(x['kind'] == '待填空白' for x in fc['info']), fc
    try:
        modules.split(blank, os.path.join(tmp, '模块库', '空'))
        raise SystemExit('没有标题的文档应当拒绝拆分')
    except ValueError:
        pass
    assert '东方证券' in modules.full_text(out) and '\n' in modules.full_text(out)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
# 文字里的 & < > 在文件里是转义过的：读出来要还原，写回去再转义，来回不走样
amp = '<w:p><w:r><w:t>A&amp;B 公司 &gt;&gt; 报价 &lt;含税&gt;</w:t></w:r></w:p>'
assert modules.plain(amp) == 'A&B 公司 >> 报价 <含税>'
assert modules.plain(modules.set_para_text(amp, modules.plain(amp) + '。')) == 'A&B 公司 >> 报价 <含税>。'

print('拆分、段落查看与修改、换序拼装、编号重排、客户名替换、多来源图片、成品结构检查场景通过')
