# -*- coding: utf-8 -*-
"""VI 检查与统一的回归用例。运行：python 服务端/test_vi.py"""
import os, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vi

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
OLD = '<w:rPr><w:rFonts w:ascii="宋体" w:eastAsia="宋体" w:hAnsi="宋体"/><w:color w:val="FF0000"/><w:sz w:val="28"/></w:rPr>'


def p(text, style=None, extra='', rpr=OLD):
    ppr = ('<w:pStyle w:val="%s"/>' % style if style else '') + extra
    return '<w:p><w:pPr>%s</w:pPr><w:r>%s<w:t xml:space="preserve">%s</w:t></w:r></w:p>' % (ppr, rpr, text)


def cell(text, shade=''):
    return '<w:tc><w:tcPr><w:tcW w:w="3000" w:type="dxa"/>%s</w:tcPr>%s</w:tc>' % (shade, p(text))


def old_docx(path, with_heading_styles=True):
    """造一份旧格式标书：宋体、红字、黑框表格、蓝底表头、旧页边距、旧页眉。"""
    grid = '<w:tblPr><w:tblStyle w:val="a3"/><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
    blue = '<w:shd w:val="clear" w:color="auto" w:fill="4F81BD"/>'
    table = '<w:tbl>%s<w:tr>%s%s</w:tr><w:tr>%s%s</w:tr></w:tbl>' % (
        grid, cell('序号', blue), cell('证书名称', blue), cell('1'), cell('质量管理体系认证证书，有效期至二〇二八年十二月三十一日，覆盖西服、衬衫的设计与生产'))
    sign = ('<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders><w:top w:val="nil"/><w:left w:val="nil"/><w:bottom w:val="nil"/>'
            '<w:right w:val="nil"/><w:insideH w:val="nil"/><w:insideV w:val="nil"/></w:tblBorders></w:tblPr><w:tr>%s%s</w:tr></w:tbl>'
            % (cell('投标人：'), cell('（盖章）')))
    h1, h2 = ('1', '2') if with_heading_styles else (None, None)
    bold = OLD.replace('<w:color', '<w:b/><w:color')
    body = (p('第一章 商务部分', h1, rpr=bold, extra='' if h1 else '<w:jc w:val="center"/>')
            + p('一、投标函', h2, rpr=bold)
            + p('致：某某银行股份有限公司', None, '<w:spacing w:line="360" w:lineRule="auto"/><w:ind w:firstLine="560"/>')
            + p('我方已仔细研究招标文件的全部内容，愿意以人民币 1,234,567.00 元的投标总报价承担本项目。', None, '<w:ind w:firstLine="560"/>')
            + p('是否接受联合体：□ 是　☑ 否', None, '', OLD.replace('宋体', 'DejaVu Sans'))
            + p('表 1 资质证书一览', None, '<w:jc w:val="center"/>') + table
            + p('注：证书复印件见附件。') + sign
            + p('2026 年 12 月 1 日', None, '<w:jc w:val="right"/>')
            + p('', None, '<w:sectPr><w:headerReference w:type="default" r:id="rId9"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800" w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>')
            + p('二、报价明细', h2, rpr=bold) + p('横向宽表见下。')
            + '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/><w:pgMar w:top="1800" w:right="1440" w:bottom="1800" w:left="1440" w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>')
    sty = lambda sid, name, lvl: ('<w:style w:type="paragraph" w:styleId="%s"><w:name w:val="%s"/><w:pPr><w:outlineLvl w:val="%d"/></w:pPr>'
                                  '<w:rPr><w:rFonts w:eastAsia="黑体"/><w:sz w:val="44"/></w:rPr></w:style>' % (sid, name, lvl))
    styles = ('<w:styles %s><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:eastAsia="宋体"/></w:rPr></w:rPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="a"><w:name w:val="Normal"/></w:style>%s%s'
              '<w:style w:type="table" w:styleId="a3"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders><w:top w:val="single" w:sz="4" w:color="auto"/>'
              '<w:insideH w:val="single" w:sz="4" w:color="auto"/></w:tblBorders></w:tblPr></w:style></w:styles>' % (W, sty('1', 'heading 1', 0), sty('2', '标题 2', 1)))
    files = {
        '[Content_Types].xml': '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                               '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                               '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/></Types>',
        '_rels/.rels': '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        'word/_rels/document.xml.rels': '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                                        '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/></Relationships>',
        'word/document.xml': '<w:document %s><w:body>%s</w:body></w:document>' % (W, body),
        'word/styles.xml': styles,
        'word/header1.xml': '<w:hdr %s>%s</w:hdr>' % (W, p('旧页眉 某某服饰有限公司')),
    }
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + data)


def body_text(path):
    """正文文字，复选框符号除外（它们会被换成符号字体）。"""
    with zipfile.ZipFile(path) as z:
        return vi.without_symbols(vi.load_vi(), vi.text_of(z.read('word/document.xml').decode('utf-8')))


def main(keep=None):
    d = keep or tempfile.mkdtemp()
    old, new, guess_old, guess_new, twice = (os.path.join(d, n) for n in ('旧格式.docx', '统一后.docx', '无标题样式.docx', '无标题样式_统一后.docx', '再统一.docx'))
    old_docx(old)
    before = vi.check(old)
    labels = {i['label'] for i in before['items']}
    assert not before['ok'] and {'文字直接指定了 VI 以外的字体', '文字颜色不在 VI 色板内', '页边距与 VI 不符', '页脚不是 VI 页脚',
                                 '表格沿用了旧的表格样式', '样式定义与 VI 不符', '底色不在 VI 色板内', '复选框符号没有用两个系统通用的字体'} <= labels, labels

    meta = {'project': '某某银行员工行服采购', 'doc_name': '投标文件', 'copy': '正本', 'cover': 'none'}
    rep = vi.unify(old, new, meta)
    assert rep['check']['ok'], rep['check']                      # 统一后零偏差
    assert rep['content_unchanged'] and body_text(new) == body_text(old)   # 一个字都没动
    assert rep['styles']['heading 1'] == 1 and rep['styles']['heading 2'] == 2
    assert rep['styles']['标书-表头'] == 2 and rep['styles']['标书-表题'] == 1 and rep['styles']['标书-注释'] == 1
    assert rep['styles']['标书-签章'] == 1 and rep['data_tables'] == 1 and rep['layout_tables'] == 1 and rep['sections'] == 2
    with zipfile.ZipFile(new) as z:
        doc = z.read('word/document.xml').decode('utf-8')
        assert 'w:orient="landscape"' in doc and doc.count('w:top="1587"') == 2     # 横向页保留，页边距统一
        assert 'FF0000' not in doc and '宋体' not in doc and '4F81BD' not in doc
        assert rep['symbols_replaced'] == 2 and '□' not in doc and '☑' not in doc and 'DejaVu' not in doc   # 复选框换成双系统通用字体
        assert 'w:font="Wingdings 2" w:char="F0A3"' in doc and 'w:char="F052"' in doc and '是否接受联合体：' in doc and '　' in doc
        assert 'w:fill="E9DECF"' in doc and '<w:tblHeader/>' in doc and 'w:color="A9865D"' in doc
        assert doc.count('<w:tblBorders>') == 2 and doc.count('w:val="nil"') == 6    # 签章栏仍无边线
        assert '某某银行员工行服采购' in z.read('word/vi_header.xml').decode('utf-8')
        assert '精于事，益于人' in z.read('word/vi_footer.xml').decode('utf-8')

    rep2 = vi.unify(new, twice, dict(meta, cover='add', project_no='ZB-2026-001', date='2026 年 12 月 1 日'))
    assert rep2['check']['ok'] and rep2['styles'] == rep['styles']   # 重复统一结果稳定，可加 VI 封面
    assert 'ZB-2026-001' in body_text(twice) and body_text(twice).endswith(body_text(old))

    old_docx(guess_old, with_heading_styles=False)                   # 原稿没用标题样式：按写法推断并提示人工核对
    rep3 = vi.unify(guess_old, guess_new, meta)
    assert rep3['check']['ok'] and rep3['guessed_headings'] == ['第一章 商务部分', '一、投标函', '二、报价明细'], rep3['guessed_headings']

    keep = os.path.join(d, '保留封面.docx')                           # 第一节是已排好的 VI 封面：内容原样保留，只去页眉页脚
    rep4 = vi.unify(twice, keep, dict(meta, cover='keep'))
    with zipfile.ZipFile(twice) as z1, zipfile.ZipFile(keep) as z2:
        cut = lambda z: z.read('word/document.xml').decode('utf-8').split('<w:sectPr')[0]
        assert cut(z1) == cut(z2) and '<w:titlePg/>' in z2.read('word/document.xml').decode('utf-8')
    assert rep4['check']['ok'] and rep4['sections'] == 3

    bad = os.path.join(d, '不是文档.docx')
    open(bad, 'wb').write(b'not a zip')
    for fn in (lambda: vi.check(bad), lambda: vi.unify(bad, new, meta)):
        try:
            fn(); raise SystemExit('应当拒绝无效文件')
        except ValueError:
            pass
    print('VI 检查、统一、横向页、签章栏、加封面、保留封面、重复统一、推断标题场景通过')
    return old, new, twice


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else None)
