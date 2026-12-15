# -*- coding: utf-8 -*-
"""台账导入与到期提醒的回归用例。运行：python 服务端/test_ledger.py"""
import os, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ledger


def make_xlsx(path, sheets):
    """sheets: [(表名, [[格…], …])]。字符串进共享字符串表，数字直接写（Excel 的日期就是数字）。"""
    shared, parts = [], []
    col = lambda n: (col(n // 26 - 1) if n >= 26 else '') + chr(65 + n % 26)
    for _, rows in sheets:
        x = []
        for r, row in enumerate(rows, 1):
            cells = []
            for c, v in enumerate(row):
                if v == '' or v is None:
                    continue
                if isinstance(v, (int, float)):
                    cells.append('<c r="%s%d"><v>%s</v></c>' % (col(c), r, v))
                else:
                    if v not in shared:
                        shared.append(v)
                    cells.append('<c r="%s%d" t="s"><v>%d</v></c>' % (col(c), r, shared.index(v)))
            x.append('<row r="%d">%s</row>' % (r, ''.join(cells)))
        parts.append('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>%s</sheetData></worksheet>' % ''.join(x))
    esc = lambda t: t.replace('&', '&amp;').replace('<', '&lt;')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('xl/workbook.xml', '<workbook xmlns:r="r"><sheets>%s</sheets></workbook>' % ''.join(
            '<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (esc(t), i + 1, i + 1) for i, (t, _) in enumerate(sheets)))
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships>%s</Relationships>' % ''.join(
            '<Relationship Id="rId%d" Type="worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1) for i in range(len(sheets))))
        z.writestr('xl/sharedStrings.xml', '<sst>%s</sst>' % ''.join('<si><t>%s</t></si>' % esc(t) for t in shared))
        for i, p in enumerate(parts):
            z.writestr('xl/worksheets/sheet%d.xml' % (i + 1), p)


if __name__ == '__main__':
    # 日期的各种写法
    D = ledger.parse_date
    assert D('2027-06-30') == ('2027-06-30', '') and D('2027/6/3') == ('2027-06-03', '') and D('2027.6.30') == ('2027-06-30', '')
    assert D('2027年6月30日') == ('2027-06-30', '') and D('2024.1.1-2027.1.1') == ('2027-01-01', '') and D('2024年1月5日至2027年1月4日') == ('2027-01-04', '')
    assert D('46568') == ('2027-06-30', '') and D('46568.0') == ('2027-06-30', '')       # Excel 里的日期数字
    assert D('2027年6月') == ('2027-06-30', '') and D('2027-12') == ('2027-12-31', '') and D('2028年2月') == ('2028-02-29', '')
    assert D('长期') == ('', '长期') and D('永久有效') == ('', '长期') and D('') == ('', '') and D('待定') == ('', '看不懂') and D('2027-13-45') == ('', '看不懂')

    # 表头：位置不固定，前面可以有标题行；“有效期起、有效期止”取后一列
    rows = [['培罗成资质证书台账'], [], ['序号', '证书名称', '证书编号', '发证日期', '有效期起', '有效期至', '备注']]
    assert ledger.find_columns(rows) == (2, 1, 5, 6, 2)
    assert ledger.find_columns([['文件名', '名称', '到期日']]) == (0, 0, 2, None, None)
    assert ledger.find_columns([['序号', '内容', '日期']]) is None

    # 对文件：完全相同、互相包含、按编号；对不上、对上多个
    files = [('证书/ISO9001质量管理体系认证证书.pdf', ledger.squash('ISO9001质量管理体系认证证书')), ('证书/营业执照.jpg', ledger.squash('营业执照')),
             ('证书/营业执照（副本）.jpg', ledger.squash('营业执照（副本）')), ('检测/00120Q31234R5M.pdf', ledger.squash('00120Q31234R5M')),
             ('合同/某某银行合同.pdf', ledger.squash('某某银行合同'))]
    M = lambda n, c='': ledger.match(n, c, files)
    assert M('营业执照') == ['证书/营业执照.jpg'] and M('营业执照.jpg') == ['证书/营业执照.jpg']
    assert M('ISO 9001 质量管理体系认证证书') == ['证书/ISO9001质量管理体系认证证书.pdf'] and M('质量管理体系认证') == ['证书/ISO9001质量管理体系认证证书.pdf']
    assert M('环境管理体系认证证书', '00120Q31234R5M') == ['检测/00120Q31234R5M.pdf'] and M('职业健康证书') == [] and M('证') == []
    assert M('营业执照（副本）') == ['证书/营业执照（副本）.jpg'] and len(M('执照')) == 2

    with tempfile.TemporaryDirectory() as d:
        book = os.path.join(d, '台账.xlsx')
        make_xlsx(book, [('资质证书', [['培罗成资质证书台账'], ['序号', '证书名称', '证书编号', '有效期至', '备注'],
                                    [1, 'ISO9001质量管理体系认证证书', 'Q-001', 46568, '年审 6 月'], [2, '营业执照', '', '长期', ''],
                                    [3, '执照', '', '2027/1/1', ''], [4, '职业健康证书', '', '2026.12.31', ''], [5, '某某银行合同', '', '另行通知', ''],
                                    ['合计', '', '', '', '']]),
                         ('说明', [['本表由档案室维护']]), ('检测报告', [['文件名', '到期日'], ['00120Q31234R5M.pdf', '2027年3月']])])
        r = ledger.preview(book, '台账.xlsx', files, {'证书/ISO9001质量管理体系认证证书.pdf': {'expires': '2027-06-30', 'note': '年审 6 月'}})
        assert r['sheets'] == ['资质证书', '检测报告'] and r['skipped'] == ['说明'], r
        got = [(x['name'], x['status'], x['expires'], x['paths'][:1]) for x in r['rows']]
        assert got == [('ISO9001质量管理体系认证证书', '匹配', '2027-06-30', ['证书/ISO9001质量管理体系认证证书.pdf']),
                       ('营业执照', '匹配', '', ['证书/营业执照.jpg']), ('执照', '多个文件', '2027-01-01', ['证书/营业执照.jpg']),
                       ('职业健康证书', '没找到文件', '2026-12-31', []), ('某某银行合同', '日期看不懂', '', ['合同/某某银行合同.pdf']),
                       ('00120Q31234R5M.pdf', '匹配', '2027-03-31', ['检测/00120Q31234R5M.pdf'])], got
        assert r['rows'][0]['same'] and r['rows'][0]['now'] == '2027-06-30' and not r['rows'][5]['same']
        assert r['rows'][1]['note'] == '长期有效' and r['rows'][0]['line'] == 3 and r['rows'][5]['sheet'] == '检测报告'

        text = os.path.join(d, '台账.csv')
        open(text, 'w', encoding='gb18030').write('名称,有效期\n营业执照,2030-01-01\n')
        assert [(x['name'], x['expires'], x['status']) for x in ledger.preview(text, '台账.csv', files, {})['rows']] == [('营业执照', '2030-01-01', '匹配')]
        for bad, name in ((b'not a zip', '坏.xlsx'), (b'\xff\xfe\x00', '坏.csv')):
            open(os.path.join(d, name), 'wb').write(bad)
            try:
                ledger.preview(os.path.join(d, name), name, files, {})
                raise SystemExit('应当拒绝 ' + name)
            except ledger.LedgerError:
                pass
        make_xlsx(book, [('随便', [['序号', '内容'], [1, '没有有效期列']])])
        try:
            ledger.preview(book, '台账.xlsx', files, {})
            raise SystemExit('没有表头应当拒绝')
        except ledger.LedgerError as e:
            assert '表头' in str(e)

    # 到期提醒：已过期、30 天内、90 天内；更远的和日期坏的不列
    e = ledger.expiring([('资料库', 'a.pdf', '2026-12-01'), ('资料库', 'b.pdf', '2026-12-15'), ('资料库', 'c.pdf', '2027-01-14'), ('模板库', 'd.pdf', '2027-03-15'),
                         ('资料库', 'e.pdf', '2027-03-16'), ('资料库', 'f.pdf', '坏日期')], '2026-12-15')
    assert [(x['name'], x['days']) for x in e['list']] == [('a.pdf', -14), ('b.pdf', 0), ('c.pdf', 30), ('d.pdf', 90)] and (e['expired'], e['d30'], e['d90']) == (1, 2, 1), e
    print('日期写法、表头识别、对文件、多张表、CSV、坏文件、到期提醒场景通过')
