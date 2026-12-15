# -*- coding: utf-8 -*-
"""业务规则回归用例：每条放行规则至少一组“拦截 / 通过”。运行：python 服务端/test_rules.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
CLEAN = {'total': 0, 'price': [], 'names': []}
from rules import new_project, apply, print_blockers, submission_blockers, item_status, RuleError

f = lambda name: {'name': name, 'hash': 'ab' * 32, 'path': name}


def refused(p, who, action, a=None, file=None):
    try:
        apply(p, who, action, a or {}, file)
    except RuleError as e:
        return str(e)
    raise AssertionError(action + ' 应被拦截')


p = new_project('回归样例 · 一标段', '2026-12-31', '经办甲', '甲银行')
assert '交付清单为空' in print_blockers(p)
apply(p, '经办甲', 'add_item', {'title': '检测报告', 'source': '附件二第8页', 'owner': '技术乙', 'due': '2026-12-20', 'channel': '电子'})
apply(p, '经办甲', 'add_item', {'title': '参评样衣', 'source': '第三章', 'owner': '设计丙', 'due': '2026-12-25', 'channel': '样衣'})
assert '清单里已有' in refused(p, '经办甲', 'add_item', {'title': '检测报告', 'source': 'x', 'owner': 'x', 'due': 'x', 'channel': '电子'})

# 读标双人核对：两个人各自登记读到的要求；并在一起后，每一项要么在清单里，要么写明为什么不需要
from rules import read_table, same_item
assert same_item('营业执照', '营业执照 复印件') and same_item('检测报告', '男西服检测报告（附件二）') and not same_item('样衣', '参评样衣') and not same_item('', '检测报告')
assert any('读标要两个人各自登记' in r and '已有 0 人' in r for r in print_blockers(p))
assert '一行一项' in refused(p, '经办甲', 'submit_read', {'text': ' \n'})
apply(p, '经办甲', 'submit_read', {'text': '检测报告｜附件二第8页\n参评样衣 | 第三章\n检测 报告\n'})
assert p['reads']['经办甲']['items'] == [{'title': '检测报告', 'source': '附件二第8页'}, {'title': '参评样衣', 'source': '第三章'}]     # 同一项写两遍只算一项
apply(p, '经办甲', 'submit_read', {'text': '检测报告｜附件二第8页\n参评样衣｜第三章'})
assert any('已有 1 人' in r for r in print_blockers(p)) and p['history'][-1]['action'].startswith('更新读标结果')        # 同一个人交两次还是一个人
apply(p, '复读戊', 'submit_read', {'text': '男西服检测报告\n参评样衣两套\n投标保证金回单｜第二章 2.3\n业绩合同'})
t = {r['title']: r for r in read_table(p)}
assert t['男西服检测报告']['by'] == ['复读戊', '经办甲'] and t['男西服检测报告']['listed'] == '检测报告' and t['投标保证金回单']['by'] == ['复读戊'] and not t['业绩合同']['listed']
assert any('有 2 项还没有着落' in r for r in print_blockers(p))
assert '已经有着落' in refused(p, '经办甲', 'drop_read', {'title': '检测报告', 'reason': '重复'})
assert '不需要的原因' in refused(p, '经办甲', 'drop_read', {'title': '业绩合同', 'reason': ' '})
apply(p, '经办甲', 'drop_read', {'title': '业绩合同', 'reason': '本次招标不评业绩'})
assert any('有 1 项还没有着落' in r for r in print_blockers(p)) and read_table(p)[-1]['dropped']['reason'] == '本次招标不评业绩'
apply(p, '复读戊', 'undrop_read', {'title': '业绩合同'})
assert any('有 2 项还没有着落' in r for r in print_blockers(p)) and '没有这一项' in refused(p, '复读戊', 'undrop_read', {'title': '业绩合同'})
apply(p, '经办甲', 'drop_read', {'title': '业绩合同', 'reason': '本次招标不评业绩'})
apply(p, '经办甲', 'add_item', {'title': '投标保证金回单', 'source': '第二章 2.3', 'owner': '财务庚', 'due': '2026-12-22', 'channel': '电子'})
apply(p, '经办甲', 'set_evidence', {'index': 2}, f('保证金回单.pdf'))
assert not any('读标' in r for r in print_blockers(p))
old = dict(p); old.pop('reads'); old.pop('read_dropped')
assert not any('读标' in r for r in print_blockers(old))          # 以前建的项目没有读标登记：不拦

# 只申请不算到件
apply(p, '经办甲', 'request_item', {'index': 0})
assert item_status(p['items'][0], p['deadline']) == '等回件' and '检测报告已申请，等回件' in print_blockers(p)

# 凭据在递交日前过期要拦
apply(p, '经办甲', 'set_evidence', {'index': 0, 'expires': '2026-12-15'}, f('报告.pdf'))
assert any('早于递交截止日' in r for r in print_blockers(p))
apply(p, '经办甲', 'set_evidence', {'index': 0, 'expires': '2027-06-30'}, f('报告新.pdf'))
apply(p, '经办甲', 'set_evidence', {'index': 1}, f('收样记录.jpg'))
assert not any('检测报告' in r or '样衣' in r for r in print_blockers(p))

# VI：没检查、有偏差都拦；偏差经说明后放行；零偏差直接放行
assert '合卷 Word 稿尚未做新版 VI 格式检查' in print_blockers(p)
apply(p, '经办甲', 'set_vi', {'total': 3}, f('合卷.docx'))
assert '合卷 Word 稿还有 3 处不符合新版 VI' in print_blockers(p)
apply(p, '经办甲', 'waive_vi', {'reason': '招标方指定报价表式'})
assert not any('VI' in r for r in print_blockers(p))
apply(p, '经办甲', 'set_vi', {'total': 0, 'content': CLEAN}, f('合卷_VI.docx'))
assert '只有检查出偏差' in refused(p, '经办甲', 'waive_vi', {'reason': 'x'})

# 合卷、检查、双人复核：经办人不能自己复核，同一人不能复核两次
assert '请先登记合卷' in refused(p, '经办甲', 'check')
apply(p, '经办甲', 'set_draft', {}, f('合卷.pdf'))
assert p['vi'] and p['vi']['total'] == 0            # 登记 PDF 不清除 VI 结果
assert '请先完成人工检查' in refused(p, '复核丁', 'review')
apply(p, '经办甲', 'check', {})
assert '不能是登记本稿的经办人' in refused(p, '经办甲', 'review')
apply(p, '复核丁', 'review', {})
assert '已复核过' in refused(p, '复核丁', 'review')
assert any('两位不同的复核人' in r for r in print_blockers(p))
assert '尚未具备签署条件' in refused(p, '经办甲', 'seal', {}, f('签毕.pdf'))
apply(p, '复核戊', 'review', {})
assert print_blockers(p) == []

# 签章、放行、按介质回执
assert '请先登记签毕件' in refused(p, '授权己', 'release')
apply(p, '经办甲', 'seal', {}, f('签毕.pdf'))
assert '已经签章' in refused(p, '复读戊', 'submit_read', {'text': '漏掉的一项'})       # 签章后读标登记不能再改
assert '尚未授权放行' in refused(p, '经办甲', 'receipt', {'channel': '电子'}, f('回执.pdf'))
apply(p, '授权己', 'release', {})
assert '不在本标段要求内' in refused(p, '经办甲', 'receipt', {'channel': '纸件'}, f('回执.pdf'))
apply(p, '经办甲', 'receipt', {'channel': '电子'}, f('平台受理.pdf'))
assert submission_blockers(p) == ['缺少样衣回执']
apply(p, '经办甲', 'receipt', {'channel': '样衣'}, f('收样单.jpg'))
assert submission_blockers(p) == []

# 递交之后：承诺清单随时可登记；回执齐了才能登记开标结果；结果登记后标书冻结，收尾事项逐项办结才算结案
import copy
from rules import after_blockers, view
early = new_project('还没递交', '2026-12-31', '经办甲', '甲银行')
assert '递交完成' in refused(early, '经办甲', 'set_result', {'kind': '中标'}) and '请先登记开标结果' in refused(early, '经办甲', 'add_followup', {'title': 'x', 'owner': 'y'})
apply(early, '经办甲', 'add_commitment', {'text': '合同签订后 45 天内交货', 'source': '第三章 交货方案', 'owner': '生产辛', 'due': '合同签订后 45 天'})
assert '已有这一条' in refused(early, '经办甲', 'add_commitment', {'text': '合同签订后45天内交货。', 'owner': '生产辛'}) and early['revision'] == 1
assert '履约责任人' in refused(early, '经办甲', 'add_commitment', {'text': '质保两年'})
apply(early, '经办甲', 'remove_commitment', {'index': 0})
assert early['commitments'] == [] and '已变化' in refused(early, '经办甲', 'remove_commitment', {'index': 0})
for kind, want in (('未中标', ['投标保证金退还', '样衣取回', '复盘：记下本次未中标或流标的原因']),
                   ('中标', ['领取中标通知书', '签订合同', '把承诺清单交接给履约负责人', '投标保证金：转为履约保证金或办理退还', '样衣：按招标方要求封存留样或取回'])):
    r = copy.deepcopy(p)
    assert after_blockers(r) == ['等开标结果（出结果后请登记）'] and not view(r)['closed']
    assert '只能是' in refused(r, '经办甲', 'set_result', {'kind': '赢了'})
    apply(r, '经办甲', 'set_result', {'kind': kind, 'note': '第二名'})
    assert [x['title'] for x in r['followups']] == want and len(after_blockers(r)) == len(want), r['followups']
    assert '标书不能再改' in refused(r, '经办甲', 'add_item', {'title': '新增项', 'source': 'x', 'owner': 'x', 'due': 'x', 'channel': '电子'})
    assert '标书不能再改' in refused(r, '经办甲', 'set_evidence', {'index': 0}, f('再版.pdf')) and r['receipts'] and r['items'][0]['evidence']['name'] == '报告新.pdf'
    assert '请先指定负责人' in refused(r, '经办甲', 'done_followup', {'index': 0, 'note': '已办'})
    apply(r, '经办甲', 'add_followup', {'title': '归还招标文件原件', 'owner': '经办甲', 'due': '2027-01-10'})
    assert '已有这一项' in refused(r, '经办甲', 'add_followup', {'title': '归还招标文件原件', 'owner': '经办甲'})
    apply(r, '经办甲', 'remove_followup', {'index': len(want)})
    for i in range(len(want)):
        apply(r, '经办甲', 'set_followup', {'index': i, 'owner': '财务庚', 'due': '2027-01-15'})
        assert '办理结果' in refused(r, '财务庚', 'done_followup', {'index': i, 'note': ''})
        apply(r, '财务庚', 'done_followup', {'index': i, 'note': '已办结'})
        assert '已经办结' in refused(r, '财务庚', 'done_followup', {'index': i, 'note': '再办'}) and '不能移除' in refused(r, '经办甲', 'remove_followup', {'index': i})
    assert after_blockers(r) == [] and view(r)['closed'] and r['followups'][0]['done']['who'] == '财务庚'
    apply(r, '经办甲', 'set_result', {'kind': '废标或流标'})         # 结果登记错了可以改；已有的收尾事项不重置
    assert r['result']['kind'] == '废标或流标' and len(r['followups']) == len(want)
    apply(r, '经办甲', 'add_commitment', {'text': '质保期两年', 'owner': '售后壬'})       # 承诺清单在结果登记后仍可补

# 改稿后旧核验全部失效，历史保留
n = len(p['history'])
apply(p, '经办甲', 'set_evidence', {'index': 0, 'expires': '2027-06-30'}, f('报告再版.pdf'))
assert p['vi'] is None and p['draft'] is None and p['reviewers'] == [] and p['receipts'] == [] and p['released'] is None
assert len(p['history']) == n + 1 and submission_blockers(p)
assert '请填写你的姓名' in refused(p, '  ', 'check')

# 报价和客户名疑点：没查过或有疑点未核对都不能签章；核对要写结论；换招标方名称后重查
q = new_project('内容检查 · 一标段', '2026-12-31', '经办甲')
assert q['customer'] == '' and any('尚未填写招标方' in x for x in print_blockers(q))
apply(q, '经办甲', 'set_customer', {'customer': '甲银行'})
assert not any('招标方' in x for x in print_blockers(q))
apply(q, '经办甲', 'set_vi', {'total': 0}, f('旧接口.docx'))
assert any('尚未做内容检查' in x for x in print_blockers(q))
found = {'total': 2, 'price': [{'kind': '数量×单价不等于金额', 'where': '第 1 个表格第 3 行', 'text': ''}], 'names': [{'kind': '出现别的客户名称', 'where': '正文', 'text': ''}]}
apply(q, '经办甲', 'set_vi', {'total': 0, 'content': found}, f('合卷.docx'))
assert any('2 处内容疑点尚未核对' in x for x in print_blockers(q))
assert '请填写核对结论' in refused(q, '经办甲', 'confirm_content', {'reason': ' '})
apply(q, '复核丁', 'confirm_content', {'reason': '业绩表里的乙银行属正常；第 3 行已改'})
assert not any('疑点' in x for x in print_blockers(q)) and q['vi']['content_ok']['by'] == '复核丁' and '已逐条核对 2 处' in q['history'][-1]['action']
# AI 通读：疑点并入总数，之前的核对结论作废；通读的必须是当前这一稿；重新通读是替换不是累加
assert '已经换了' in refused(q, '经办甲', 'set_ai_check', {'hash': '别的稿', 'items': []})
h0 = q['vi']['hash']
apply(q, '经办甲', 'set_ai_check', {'hash': h0, 'model': 'kimi', 'items': [{'kind': 'AI：前后说法不一致', 'where': '', 'text': ''}]})
assert q['vi']['content']['total'] == 3 and q['vi']['content_ok'] is None and any('3 处内容疑点尚未核对' in x for x in print_blockers(q))
apply(q, '经办甲', 'set_ai_check', {'hash': h0, 'model': 'kimi', 'items': []})
assert q['vi']['content']['total'] == 2 and q['vi']['content']['ai'] == [] and '没有发现前后不一致' in q['history'][-1]['action']
apply(q, '复核丁', 'confirm_content', {'reason': '已核对'})
apply(q, '经办甲', 'set_draft', {}, f('合卷.pdf'))
assert q['vi']['content_ok']                                   # 登记 PDF 不清除核对结论
apply(q, '经办甲', 'set_customer', {'customer': '丙银行'})
assert q['vi'] is None and q['draft'] is None                  # 招标方变了，客户名要重查
apply(q, '经办甲', 'set_vi', {'total': 0, 'content': CLEAN}, f('合卷2.docx'))
assert '没有需要核对' in refused(q, '经办甲', 'confirm_content', {'reason': 'x'})
print('读标双人核对、收件、有效期、VI 格式、双人独立复核、多介质回执、递交后收尾和改稿失效场景通过')
