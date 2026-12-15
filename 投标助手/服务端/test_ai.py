# -*- coding: utf-8 -*-
"""AI 接口的回归用例。全部走本机的假 AI 服务，不联网、不花钱。运行：python 服务端/test_ai.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai, mock_ai

good, bad = mock_ai.start(), mock_ai.start(refuse=True)
url = lambda s: 'http://127.0.0.1:%d/v1' % s.server_address[1]
cfg = {'providers': [{'name': 'local', 'base_url': url(good), 'model': 'm1', 'key': ''}]}

# 没配置、配置不全的都不算
assert ai.providers({}) == [] and ai.providers({'providers': [{'name': 'kimi', 'base_url': 'x', 'model': 'm', 'key': ''}]}) == []
try:
    ai.polish({}, '一段文字')
    raise SystemExit('没配置应当报错')
except ai.AIError as e:
    assert '还没有配置' in str(e)

# 润色：正常返回，去掉模型自己加的引号
r = ai.polish(cfg, '我们公司做职业装 30 年，质量很好。', '润色')
assert r['text'] == '我方公司做职业装 30 年，质量稳定可靠。' and r['warnings'] == [] and r['provider'] == 'local' and r['model'] == 'm1', r
assert mock_ai.Handler.calls[-1]['path'] == '/v1/chat/completions' and mock_ai.Handler.calls[-1]['auth'] == 'Bearer none'

# 模型擅自加了数字：照样返回，但明确警告
r = ai.polish(cfg, '加数字：我们公司做职业装 30 年。', '扩写')
assert any('新增了原文没有的数字：500' in w for w in r['warnings']), r
assert ai.numbers('合同金额 1,234,567.00 元，大写壹佰贰拾叁万元整，交货期 30 天。') == (['1234567.00', '30'], ['壹佰贰拾叁万元整'])

# 空回答、太长、方式不对
for text, mode, word in (('空回答', '润色', '没有返回内容'), ('字' * 6001, '润色', '6000'), ('一段', '乱来', '不支持'), ('  ', '润色', '没有要处理')):
    try:
        ai.polish(cfg, text, mode)
        raise SystemExit('应当报错：' + word)
    except ai.AIError as e:
        assert word in str(e), e

# 空回答会自动再试一次（上面“空回答”那一条发了两次请求）
assert [c['path'] for c in mock_ai.Handler.calls].count('/v1/chat/completions') == len(mock_ai.Handler.calls) == 4, len(mock_ai.Handler.calls)

# 第一个服务不通（密钥错）就自动用下一个；全都不通才报错
both = {'providers': [{'name': 'kimi', 'base_url': url(bad), 'model': 'k', 'key': 'sk-wrong'}, cfg['providers'][0]]}
assert ai.polish(both, '我们很好。')['provider'] == 'local'
try:
    ai.polish({'providers': [both['providers'][0], {'name': 'deepseek', 'base_url': 'http://127.0.0.1:9/v1', 'model': 'd', 'key': 'k'}]}, '我们很好。')
    raise SystemExit('都不通应当报错')
except ai.AIError as e:
    assert '密钥不对' in str(e) and '连不上' in str(e), e
t = ai.test(both)
assert [x['ok'] for x in t] == [False, True] and '密钥不对' in t[0]['error']

# 全文一致性：引用的原文必须真的在文档里，编出来的丢掉
doc = '一、供货方案\n我方承诺交货期为 30 天。\n二、售后\n质保期两年。\n三、偏离表\n合同签订后交货期 45 天内完成。'
c = ai.consistency(cfg, doc)
assert len(c['items']) == 1 and c['dropped'] == 1 and '交货期前后说法不一致' in c['items'][0]['text'] and c['items'][0]['kind'].startswith('AI'), c
assert ai.consistency(cfg, '全文只有一句话，交货期 30 天。') ['items'] == []

# 读标：只留出处能在原文里找到的
tender = '第三章 投标人须知\n投标人须提供营业执照复印件。投标人应提交法定代表人授权书；投标人须提交西服样衣两套。'
t = ai.read_tender(cfg, tender)
assert [(x['title'], x['channel']) for x in t['items']] == [('营业执照复印件', '电子'), ('法定代表人授权书', '电子'), ('西服样衣两套', '样衣')], t
assert all(x['source'] in tender for x in t['items'])
# 找承诺：原话必须在标书里，编出来的丢掉
bid = '一、供货\n我方承诺合同签订后 45 天内交货。\n二、售后\n质保期两年，保证 24 小时内响应。\n三、公司简介\n公司成立于 1984 年。'
k = ai.find_commitments(cfg, bid)
assert len(k['items']) == 2 and k['dropped'] == 1 and all(x['source'] in bid for x in k['items']) and not any('十年备件' in x['text'] for x in k['items']), k
assert ai.find_commitments(cfg, '公司成立于 1984 年。')['items'] == []
assert ai.parse_json_list('没有 JSON') == [] and ai.parse_json_list('[1, {"a": 1}]') == [{'a': 1}] and ai.parse_json_list('[坏的') == []
print('未配置、润色、数字保护、出错提示、备用服务、一致性检查去伪、读标去伪、找承诺去伪场景通过（%d 次请求全部发往本机假服务）' % len(mock_ai.Handler.calls))
