# -*- coding: utf-8 -*-
"""全局搜索回归用例。运行：python 服务端/test_search.py"""
import os, sys, tempfile, time, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import search, vi

d = tempfile.mkdtemp()
roots = {k: os.path.join(d, k) for k in ('资料库', '模板库', '图片库')}
for r in roots.values():
    os.makedirs(r)
notes = {'资料库': {}, '模板库': {}, '图片库': {'企业形象/厂区航拍.jpg': {'note': '九江生产基地 2025 年拍摄'}}}


def write(lib, rel, data=b''):
    path = os.path.join(roots[lib], *rel.split('/'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)
    return path


def office(lib, rel, member, xml):
    path = write(lib, rel)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr(member, xml)
    return path


vi.make_template(write('模板库', '标书模板/新版VI标准模板.docx'))
W = '<w:document><w:body><w:p><w:r><w:t>售后服务承诺：接到通知后 </w:t></w:r><w:r><w:t>2 小时内响应，24 小时内到达现场。</w:t></w:r></w:p><w:p><w:r><w:t>质保期 36 个月 &amp; 终身维修。</w:t></w:r></w:p></w:body></w:document>'
office('模板库', '历史范本/某银行售后方案.docx', 'word/document.xml', W)
office('资料库', '业绩合同/业绩清单.xlsx', 'xl/sharedStrings.xml', '<sst><si><t>浙江省高级人民法院</t></si><si><r><t>合同金额 </t></r><r><t>2635.30 万元</t></r></si></sst>')
office('资料库', '其他/公司介绍.pptx', 'ppt/slides/slide1.xml', '<p:sld><a:p><a:r><a:t>年产西服 120 万套</a:t></a:r></a:p></p:sld>')
write('资料库', '承诺参数/交货期.txt', '批量交货期 45 个日历日'.encode('gb18030'))        # 老文本常是 GBK 编码
write('资料库', '资质证书/ISO9001质量体系证书.pdf', b'%PDF-1.4')
write('图片库', '企业形象/厂区航拍.jpg', b'\xff\xd8')
write('图片库', '产品款式/男西服_藏青_正面.png', b'\x89PNG')
write('资料库', '其他/损坏.docx', b'not a zip')
write('资料库', '_台账.json', b'{}'); write('资料库', '其他/~$临时.docx', b'x')

ix = search.Index(os.path.join(d, '索引.db'), roots, lambda lib: notes[lib])
assert ix.refresh(force=True) == (9, 0)
find = lambda q, lib=None: [(r['lib'], r['name']) for r in ix.search(q, lib)]

# 文字：Word、Excel、PPT、文本里的内容都能搜到，带上下文
r = ix.search('24 小时内到达')[0]
assert r['name'] == '某银行售后方案.docx' and r['where'] == ['正文'] and '2 小时内响应，24 小时内到达现场' in r['snippets'][0]
assert find('2635.30') == [('资料库', '业绩清单.xlsx')] and find('120 万套') == [('资料库', '公司介绍.pptx')]
assert find('45 个日历日') == [('资料库', '交货期.txt')] and find('& 终身维修') == [('模板库', '某银行售后方案.docx')]
assert find('售后 质保期') == [('模板库', '某银行售后方案.docx')] and find('售后 不存在的词') == []      # 多个词都要包含
# 模板：按文件名、文件夹、正文
assert ('模板库', '新版VI标准模板.docx') in find('标准模板') and find('历史范本') == [('模板库', '某银行售后方案.docx')]
assert find('标书-正文', '模板库') == [('模板库', '新版VI标准模板.docx')]
# 图片：按文件名、文件夹、备注
assert find('藏青') == [('图片库', '男西服_藏青_正面.png')] and find('九江') == [('图片库', '厂区航拍.jpg')]
assert ix.search('九江')[0]['where'] == ['备注'] and ix.search('藏青')[0]['image']
assert set(find('企业形象')) == {('图片库', '厂区航拍.jpg')}
# 不区分大小写；读不出正文的仍能按文件名搜到；隐藏文件不进索引
assert find('iso9001') == [('资料库', 'ISO9001质量体系证书.pdf')] and ix.search('iso9001')[0]['kind'] == '仅文件名'
assert find('损坏') == [('资料库', '损坏.docx')] and ix.search('损坏')[0]['kind'] == '读取失败'
assert find('台账') == [] and find('临时') == []
assert find('售后', '资料库') == [] and find('  ') == []
# 文件名命中排在正文命中前面
write('资料库', '其他/售后服务网点.txt', '全国 36 个分公司'.encode())
assert ix.refresh(force=True) == (1, 0) and find('售后服务') == [('资料库', '售后服务网点.txt'), ('模板库', '某银行售后方案.docx')]

# 增量：改了内容、改了备注、删了文件，都跟得上
time.sleep(1.1)
write('资料库', '承诺参数/交货期.txt', '批量交货期 30 个日历日'.encode())
notes['资料库']['资质证书/ISO9001质量体系证书.pdf'] = {'note': '有效期至 2027 年'}
os.remove(os.path.join(roots['图片库'], '企业形象', '厂区航拍.jpg'))
assert ix.refresh(force=True) == (1, 1)
assert find('45 个日历日') == [] and find('30 个日历日') == [('资料库', '交货期.txt')]
assert find('2027') == [('资料库', 'ISO9001质量体系证书.pdf')] and find('九江') == []
assert ix.refresh(force=True) == (0, 0)                                  # 没变化就不重读
st = ix.status()['libs']
assert st['资料库']['total'] == 6 and st['资料库']['读取失败'] == 1 and st['模板库']['正文可搜'] == 2 and st['图片库']['仅文件名'] == 1

# 稳定性：盘掉线时不清空已有索引；索引文件损坏能自动重建
os.rename(roots['图片库'], roots['图片库'] + '_掉线')
assert ix.refresh(force=True) == (0, 0) and find('藏青') == [('图片库', '男西服_藏青_正面.png')] and not ix.status()['libs']['图片库']['online']
os.rename(roots['图片库'] + '_掉线', roots['图片库'])
ix.db.close()
open(os.path.join(d, '索引.db'), 'wb').write(b'garbage' * 100)
ix2 = search.Index(os.path.join(d, '索引.db'), roots, lambda lib: notes[lib])
assert ix2.rebuild()[0] == 9 and [(r['lib'], r['name']) for r in ix2.search('2635.30')] == [('资料库', '业绩清单.xlsx')]
print('正文、模板、图片、备注、多词、增量更新、掉线和索引损坏场景通过')
