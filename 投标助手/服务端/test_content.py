# -*- coding: utf-8 -*-
"""报价与客户名残留检查的回归用例。运行：python 服务端/test_content.py"""
import os, sys, tempfile, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import content

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def p(t):
    return '<w:p><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % t


def tbl(rows):
    def cell(c):
        span = ''
        if isinstance(c, tuple):
            c, n = c
            span = '<w:tcPr><w:gridSpan w:val="%d"/></w:tcPr>' % n
        return '<w:tc>%s%s</w:tc>' % (span, p(c))
    return '<w:tbl><w:tblPr/>%s</w:tbl>' % ''.join('<w:tr>%s</w:tr>' % ''.join(cell(c) for c in r) for r in rows)


def docx(body, header=''):
    path = os.path.join(tempfile.mkdtemp(), 'a.docx')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('word/document.xml', '<w:document %s><w:body>%s<w:sectPr/></w:body></w:document>' % (W, body))
        if header:
            z.writestr('word/header1.xml', '<w:hdr %s>%s</w:hdr>' % (W, p(header)))
    return path


def kinds(r):
    return [x['kind'] for x in r['price'] + r['names']]


# 大写金额
for s, v in [('壹佰贰拾叁万肆仟伍佰陆拾柒元整', 1234567), ('壹拾万元整', 100000), ('拾万元整', 100000), ('贰仟零伍元叁角', 2005.3),
             ('壹亿零叁佰万元整', 103000000), ('玖拾玖元玖角玖分', 99.99), ('叁万零贰拾元零伍分', 30020.05), ('伍元整', 5)]:
    assert content.upper_value(s) == v, (s, content.upper_value(s))
    assert content.UPPER.search('人民币' + s + '。').group(0) == s, s
assert content.number('1,234.50元') == 1234.5 and content.number('12.5万元') == 125000 and content.number('100套', True) == 100
assert content.number('100套') is None and content.number('5%') is None and content.number('2026-12-31') is None

HEAD = ['序号', '品名', '数量', '单价（元）', '小计（元）', '备注']
good = [HEAD, ['1', '男西服', '100套', '1,280.00', '128,000.00', ''], ['2', '女西服', '80', '1180', '94400', ''],
        ['3', '衬衫', '360', '168.5', '60660', ''], [('合计', 4), '283,060.00', '']]
ok = '投标总价：人民币贰拾捌万叁仟零陆拾元整（¥283,060.00）'

# 全部正确：零疑点，而且确实查到了东西
r = content.check(docx(p('报价明细表') + tbl(good) + p(ok) + p('我方投标报价为 283060 元。')), '甲银行', ['乙银行'], '宁波培罗成集团有限公司')
assert r['total'] == 0, r
assert r['stats'] == {'tables': 1, 'rows': 3, 'totals': 1, 'tax': 0, 'tax_amount': 0, 'upper': 1, 'upper_alone': 0}, r['stats']

# 行算错、合计算错
bad = [list(x) for x in good]
bad[2][4] = '94500'                      # 80 × 1180 = 94400
r = content.check(docx(tbl(bad)))
assert kinds(r) == ['数量×单价不等于金额', '合计不等于各行之和'] and '第 3 行' in r['price'][0]['where'] and '94400' in r['price'][0]['text'], r
bad = [list(x) for x in good]
bad[4][1] = '283,600.00'                 # 合并 4 列后金额在第 5 列
assert kinds(content.check(docx(tbl(bad)))) == ['合计不等于各行之和']

# 小计分组 + 总计；金额列用万元
grp = [['项目', '数量', '单价（元）', '金额（万元）'], ['西服', '100', '1200', '12'], ['衬衫', '200', '150', '3'], ['小计', '', '', '15'],
       ['皮鞋', '50', '400', '2'], ['小计', '', '', '2'], ['总计', '', '', '17']]
assert content.check(docx(tbl(grp)))['total'] == 0
grp[5][3] = '3'
assert kinds(content.check(docx(tbl(grp)))) == ['合计不等于各行之和']

# 不是报价表、表头有歧义、空行：不查也不误报
assert content.check(docx(tbl([['姓名', '职务', '年限'], ['张三', '经理', '10']])))['stats']['tables'] == 0
assert content.check(docx(tbl([['品名', '数量', '单价', '综合单价', '金额'], ['a', '2', '10', '9', '18']])))['stats']['tables'] == 0   # 两列都没说含不含税，分不清

# 含税、不含税两列单价，各自对应金额列，合计各算各的，税率 13%
T = ['品名', '数量', '不含税单价', '含税单价', '不含税金额', '含税金额']
two = [T, ['西服', '100', '1000', '1130', '100000', '113000'], ['衬衫', '200', '150', '169.5', '30000', '33900'], ['合计', '', '', '', '130000', '146900']]
r = content.check(docx(tbl(two)))
assert r['total'] == 0 and r['stats']['rows'] == 4 and r['stats']['totals'] == 2 and r['stats']['tax'] == 2, r
bad = [list(x) for x in two]; bad[1][5] = '113500'; bad[3][4] = '131000'
r = content.check(docx(tbl(bad)))
assert kinds(r) == ['数量×单价不等于金额', '合计不等于各行之和', '合计不等于各行之和'] and '含税单价 1130' in r['price'][0]['text'] and '不含税金额' in r['price'][1]['text'], r
bad = [list(x) for x in two]; bad[2][3] = '168'            # 150 × 1.13 = 169.5
r = content.check(docx(tbl(bad)))
assert '含税与不含税单价对不上' in kinds(r) and '按本表多数行推算' in [x for x in r['price'] if x['kind'] == '含税与不含税单价对不上'][0]['text'], r
three = [T, ['a', '1', '100', '113', '100', '113'], ['b', '1', '200', '226', '200', '226'], ['c', '1', '300', '327', '300', '327']]
r = content.check(docx(tbl(three)))
assert kinds(r) == ['含税与不含税单价对不上'] and '第 4 行' in r['price'][0]['where']

# 税率写在表里：按表里的税率核对（各行税率可以不同）
rt = [['品名', '数量', '不含税单价', '税率', '含税单价', '含税金额'], ['西服', '10', '1000', '13%', '1130', '11300'], ['量体服务', '1', '5000', '6%', '5300', '5300'], ['运输', '1', '1000', '9%', '1100', '1100']]
r = content.check(docx(tbl(rt)))
assert kinds(r) == ['含税与不含税单价对不上'] and '运输' in r['price'][0]['text'] and '推算' not in r['price'][0]['text'], r
assert content.check(docx(tbl([['品名', '数量', '不含税单价', '含税单价（税率13%）', '含税金额'], ['a', '2', '100', '113', '226']])))['total'] == 0

# 税额列：两列金额都有时 = 含税金额 − 不含税金额，合计行也核对
X = ['品名', '数量', '不含税单价', '不含税金额', '税额', '含税金额']
tx = [X, ['西服', '100', '1000', '100000', '13000', '113000'], ['衬衫', '200', '150', '30000', '3900', '33900'], ['合计', '', '', '130000', '16900', '146900']]
r = content.check(docx(tbl(tx)))
assert r['total'] == 0 and r['stats']['tax_amount'] == 2 and r['stats']['totals'] == 3, r
bad = [list(x) for x in tx]; bad[2][4] = '3600'
r = content.check(docx(tbl(bad)))
assert kinds(r) == ['税额对不上', '合计不等于各行之和'] and '含税金额 33900 − 不含税金额 30000 = 3900' in r['price'][0]['text'] and '“合计”的税额' in r['price'][1]['text'], r
# 只有不含税金额 + 税率列：税额 = 不含税金额 × 税率；只有含税金额：倒算
r = content.check(docx(tbl([['品名', '数量', '不含税单价', '不含税金额', '税率', '税额'], ['a', '10', '100', '1000', '13%', '130'], ['b', '1', '5000', '5000', '6%', '350']])))
assert kinds(r) == ['税额对不上'] and '不含税金额 5000 × 6% = 300' in r['price'][0]['text'], r
r = content.check(docx(tbl([['品名', '数量', '含税单价', '含税金额', '税金（税率13%）'], ['a', '10', '113', '1130', '130'], ['b', '1', '226', '226', '29.38']])))
assert kinds(r) == ['税额对不上'] and '= 26，' in r['price'][0]['text'], r
# 金额没写含不含税：两种算法对上一种就不报
ok2 = [['品名', '数量', '单价', '金额', '税率', '税额'], ['a', '10', '113', '1130', '13%', '130'], ['b', '10', '100', '1000', '13%', '130'], ['c', '1', '100', '100', '13%', '15']]
r = content.check(docx(tbl(ok2)))
assert kinds(r) == ['税额对不上'] and '第 4 行' in r['price'][0]['where'] and '13 或 11.5' in r['price'][0]['text'], r
# 不知道税率、也没有两列金额：不查税额，不误报；“单件税额”这类列不当税额
r = content.check(docx(tbl([['品名', '数量', '单价', '金额', '税额'], ['a', '10', '100', '1000', '77']])))
assert r['total'] == 0 and r['stats']['tax_amount'] == 0
# 没写税率但有两列金额以外的线索：用两列单价推算的税率
r = content.check(docx(tbl([['品名', '数量', '不含税单价', '含税单价', '不含税金额', '税额'], ['a', '1', '100', '113', '100', '13'], ['b', '2', '100', '113', '200', '26'], ['c', '1', '200', '226', '200', '20']])))
assert kinds(r) == ['税额对不上'] and '按本表多数行推算' in r['price'][0]['text'], r

# 单件税额：= 含税单价 − 不含税单价；乘数量 = 整行税额
U = ['品名', '数量', '不含税单价', '单件税额', '含税单价', '税额', '含税金额']
ut = [U, ['西服', '100', '1000', '130', '1130', '13000', '113000'], ['衬衫', '200', '150', '19.5', '169.5', '3900', '33900'], ['合计', '', '', '', '', '16900', '146900']]
r = content.check(docx(tbl(ut)))
assert r['total'] == 0 and r['stats']['tax_amount'] == 6 and r['stats']['rows'] == 2, r      # 每行三项：整行税额、单件税额、数量 × 单件税额
bad = [list(x) for x in ut]; bad[2][3] = '18'
r = content.check(docx(tbl(bad)))
assert kinds(r) == ['税额对不上', '税额对不上'] and '含税单价 169.5 − 不含税单价 150 = 19.5，单件税额写的是 18' in r['price'][0]['text'] and '数量 200 × 单件税额 18 = 3600' in r['price'][1]['text'], r
# 只有一列单价 + 税率：单位税额按税率算；单价没写含不含税时两种算法对上一种就行
r = content.check(docx(tbl([['品名', '数量', '不含税单价', '税率', '单位税额', '不含税金额'], ['a', '10', '100', '13%', '13', '1000'], ['b', '10', '200', '6%', '26', '2000']])))
assert kinds(r) == ['税额对不上'] and '不含税单价 200 × 6% = 12' in r['price'][0]['text'], r
r = content.check(docx(tbl([['品名', '数量', '单价', '每件税额（税率13%）', '金额'], ['a', '10', '113', '13', '1130'], ['b', '10', '100', '13', '1000'], ['c', '10', '100', '9', '1000']])))
assert kinds(r) == ['税额对不上'] and '第 4 行' in r['price'][0]['where'], r
# 单件税额四舍五入到分，乘数量后的零头不算错；不知道税率又只有一列单价时不查
r = content.check(docx(tbl([['品名', '数量', '不含税单价', '含税单价', '单件税额', '不含税金额', '含税金额', '税额'], ['a', '1000', '8.85', '10', '1.15', '8850', '10000', '1150']])))
assert r['total'] == 0, r
r = content.check(docx(tbl([['品名', '数量', '单价', '单件税额', '金额'], ['a', '10', '100', '7', '1000']])))
assert r['total'] == 0 and r['stats']['tax_amount'] == 0, r

# 只有一列金额、没写含不含税：看多数行按哪个单价算，个别行按另一个算的指出来
one = [['品名', '数量', '不含税单价', '含税单价', '金额'], ['a', '2', '100', '113', '226'], ['b', '3', '200', '226', '678'], ['c', '1', '300', '339', '300'], ['合计', '', '', '', '1204']]
r = content.check(docx(tbl(one)))
assert kinds(r) == ['数量×单价不等于金额'] and '这一行是按不含税单价算的，其他行按含税单价' in r['price'][0]['text'], r
# 一列“单价”配“含税金额”“不含税金额”两列：只核能对上的那列的合计
mix = [['品名', '数量', '单价', '金额', '备注'], ['a', '2', '10', '20', ''], ['合计', '', '', '20', '']]
assert content.check(docx(tbl(mix)))['total'] == 0
assert content.check(docx(tbl([HEAD, ['1', '男西服', '', '', '', '按实结算'], ['2', '女西服', '详见附件', '1180', '', '']])))['total'] == 0

# 大小写不一致；只有大写没有小写时不报
r = content.check(docx(p('投标总价：人民币贰拾捌万叁仟零陆拾元整（¥283,600.00）')))
assert kinds(r) == ['金额大小写不一致'] and '283060' in r['price'][0]['text']
assert kinds(content.check(docx(tbl([['投标总价', '小写：283060元', '大写：贰拾捌万叁仟陆佰元整']])))) == ['金额大小写不一致']
r = content.check(docx(p('履约保证金为人民币伍万元整。')))
assert r['total'] == 0 and r['stats']['upper_alone'] == 1

# 总价前后不一致
r = content.check(docx(p('投标总价：¥283,060.00') + p('中间内容') + tbl([['投标报价', '283,600.00元']]) + p('交货期 30 天，质保 2 年。')))
assert kinds(r) == ['投标总价前后不一致'] and '283060' in r['price'][0]['text'] and '283600' in r['price'][0]['text']
assert content.check(docx(p('投标总价：¥283,060.00') + p('投标报价 28.306 万元')))['total'] == 0

# 客户名残留：正文、表格、页眉；本次客户和本公司不算；名字互相包含时不误报
body = p('致：甲银行股份有限公司') + p('我公司曾为乙 银行提供服务，乙银行评价良好。') + tbl([['采购人', '丙保险']]) + p('宁波培罗成集团有限公司')
r = content.check(docx(body, header='PROGEN ｜ 乙银行行服项目'), '甲银行股份有限公司、甲银行', ['乙银行、丙保险', '甲银行', '丁医院', '培罗成'], '宁波培罗成集团有限公司')
assert kinds(r) == ['出现别的客户名称'] * 2 and r['known'] == 5, r
assert '“乙银行”出现 3 次。' in r['names'][0]['text'] and '页眉' in r['names'][0]['text'] and '“丙保险”出现 1 次' in r['names'][1]['text']
r = content.check(docx(p('中国太平洋保险（集团）股份有限公司采购项目，太平洋保险行服。')), '中国太平洋保险、太平洋保险', ['太平洋', '平安保险'])
assert r['total'] == 0, r                                                     # “太平洋”是本次客户名的一部分
assert kinds(content.check(docx(p('平安保险行服项目')), '太平洋保险', ['平安保险'])) == ['出现别的客户名称']

# 名单外的单位名称只列出来供参考，不算疑点
r = content.check(docx(p('我公司曾为东方航空有限公司和南方电网集团提供职业装。') + p('东方航空有限公司评价良好。')), '甲银行', [], '宁波培罗成集团有限公司')
assert r['total'] == 0 and r['other_orgs'][0] == {'name': '东方航空有限公司', 'count': 2} and any(o['name'] == '南方电网集团' for o in r['other_orgs']), r

r = content.check(docx(p('类似业绩') + tbl([['合同名称', '乙银行行服采购合同']]) + p('宁波培罗成股份有限公司、九江培罗成制衣有限公司')), '甲银行', ['乙银行'], '宁波培罗成集团有限公司')
assert '其中 1 次所在位置提到业绩、案例或合同' in r['names'][0]['text'] and r['other_orgs'] == [], r   # 业绩里的引用照样报，但注明；子公司不列

# 坏文件
try:
    content.check(__file__)
    raise SystemExit('应当拒绝非 docx')
except ValueError:
    pass
print('大写金额、行算术、小计与合计、万元换算、大小写、总价一致、客户名残留和不误报场景通过')
