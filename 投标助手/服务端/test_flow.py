# -*- coding: utf-8 -*-
"""模块库、拼装、AI 润色、通读检查的接口回归用例：起一个真服务和一个本机假 AI 服务，从拆模块走到核对疑点。
全程不联网、不花钱。运行：python 服务端/test_flow.py"""
import json, os, sys, tempfile, threading, urllib.request, urllib.error, zipfile
from urllib.parse import quote, urlencode
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server, mock_ai, vi
import test_modules as tm

d = tempfile.mkdtemp()
server.CONFIG_PATH = os.path.join(d, '配置.json')
server.load_config()
srv = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d' % srv.server_address[1]
fake = mock_ai.start()
FAKE = 'http://127.0.0.1:%d/v1' % fake.server_address[1]
remote = [False]
server.Handler.is_host = lambda self: not remote[0]


def call(method, path, params=None, body=None, who='经办甲'):
    url = BASE + path + ('?' + urlencode(params) if params else '')
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data if method == 'POST' else None, method=method, headers={'X-User': quote(who)})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, json.loads(raw) if 'json' in r.headers['Content-Type'] else raw
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


dirs = {k: os.path.join(d, '数据', k) for k in server.LIBS}
assert call('POST', '/api/setup', body={'dirs': dirs})[0] == 200

# 一份旧标书：两个部分、五个章节、一张图、一张表、一个横向页；“交货期”前后写得不一样
BODY = (tm.p('第一部分：商务部分', '1')
        + tm.p('一、投标函', '2') + tm.split_runs('某某银行', '股份有限公司') + tm.p('我们公司做职业装很多年，质量是很好的。') + tm.p('我方承诺交货期为 30 天。')
        + tm.p('二、资质证书', '2') + tm.p('证书扫描件如下。') + tm.image('rId5') + tm.table()
        + tm.p('三、售后服务', '2') + tm.p('合同签订后交货期 45 天内完成，质保期两年。')
        + tm.p('', None, '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>')
        + tm.p('第二部分：经济部分', '1') + tm.p('一、报价表', '2') + tm.p('报价明细见下表。') + tm.LAND)
src = os.path.join(d, '某某银行投标文件.docx')
tm.docx(src, BODY)
raw = open(src, 'rb').read()

# 拆成模块：存在模板库的“模块库”里；重名要明说替换，旧的改名留着
assert call('POST', '/api/modules/split', {'name': '说明.txt'}, b'x')[0] == 400
assert call('POST', '/api/modules/split', {'name': '坏.docx'}, b'not a zip')[0] == 400
r = call('POST', '/api/modules/split', {'name': '某某银行投标文件.docx', 'set': '银行类范本'}, raw)[1]
assert r == {'set': '银行类范本', 'count': 6, 'images': 1, 'tables': 1, 'chars': r['chars'], 'content_unchanged': True}, r
assert call('POST', '/api/modules/split', {'name': '某某银行投标文件.docx', 'set': '银行类范本'}, raw)[0] == 409
assert call('POST', '/api/modules/split', {'name': '某某银行投标文件.docx', 'set': '银行类范本', 'replace': '1'}, raw)[0] == 200
root = os.path.join(dirs['模板库'], '模块库')
assert sorted(n[:3] for n in os.listdir(root)) == ['_旧_', '银行类']
sets = call('GET', '/api/modules')[1]['sets']
assert len(sets) == 1 and sets[0]['by'] == '经办甲' and [m['title'] for m in sets[0]['modules']] == ['商务部分', '投标函', '资质证书', '售后服务', '经济部分', '报价表']
M = {m['title']: m['file'] for m in sets[0]['modules']}
assert call('GET', '/api/module', {'set': '银行类范本', 'file': '../../x.docx'})[0] == 404 and call('GET', '/api/module', {'set': '..', 'file': M['投标函']})[0] in (400, 404)

# 模块里的文字能搜到（拆完自动进搜索），也能在页面上按模块看
hits = call('GET', '/api/search', {'q': '质保期两年'})[1]['results']
assert any(M['售后服务'] in (h.get('path') or '') for h in hits), hits
ps = call('GET', '/api/module', {'set': '银行类范本', 'file': M['投标函']})[1]['paragraphs']
assert [x['text'] for x in ps] == ['一、投标函', '致：某某银行股份有限公司', '我们公司做职业装很多年，质量是很好的。', '我方承诺交货期为 30 天。']

# AI 设置：只有主机能看能改；密钥存进主机的配置文件，永远不发给页面
remote[0] = True
assert call('GET', '/api/ai/config')[0] == 403 and call('POST', '/api/ai/config', body={'providers': []})[0] == 403 and call('POST', '/api/ai/test', body={})[0] == 403
remote[0] = False
c = call('GET', '/api/ai/config')[1]
assert c['providers'] == [] and set(c['presets']) == {'kimi', 'deepseek', 'local'} and call('GET', '/api/state')[1]['ai'] == []
assert '还没有配置' in call('POST', '/api/ai/polish', body={'text': '一段文字'})[1]['error']
assert '密钥' in call('POST', '/api/ai/config', body={'providers': [{'name': 'kimi', 'base_url': FAKE, 'model': 'k'}]})[1]['error']
assert call('POST', '/api/ai/config', body={'providers': [{'name': 'kimi', 'base_url': 'ftp://x', 'model': 'k', 'key': 's'}]})[0] == 400
two = [{'name': 'kimi', 'base_url': 'http://127.0.0.1:9/v1', 'model': 'kimi-x', 'key': 'sk-secret-1'}, {'name': 'local', 'base_url': FAKE, 'model': 'qwen'}]
assert call('POST', '/api/ai/config', body={'providers': two})[0] == 200
c = call('GET', '/api/ai/config')[1]['providers']
assert c == [{'name': 'kimi', 'base_url': 'http://127.0.0.1:9/v1', 'model': 'kimi-x', 'has_key': True, 'vision': False},
             {'name': 'local', 'base_url': FAKE, 'model': 'qwen', 'has_key': False, 'vision': False}], c
assert 'sk-secret-1' not in json.dumps(call('GET', '/api/state')[1]) and call('GET', '/api/state')[1]['ai'] == ['kimi', 'local']
two[0]['key'] = ''                                   # 不重填密钥 = 沿用原来的
assert call('POST', '/api/ai/config', body={'providers': two})[0] == 200
assert json.load(open(server.CONFIG_PATH, encoding='utf-8'))['ai']['providers'][0]['key'] == 'sk-secret-1'
t = call('POST', '/api/ai/test', body={})[1]['results']
assert [x['ok'] for x in t] == [False, True] and '连不上' in t[0]['error']

# 带了请求体但操作不读它：同一条连接上的下一个请求不能错位
import http.client
conn = http.client.HTTPConnection('127.0.0.1', srv.server_address[1])
for _ in range(2):
    conn.request('POST', '/api/ai/test', body=b'{"x": 1}', headers={'Content-Type': 'application/json'})
    resp = conn.getresponse()
    assert resp.status == 200 and 'results' in json.loads(resp.read())
conn.request('GET', '/api/state')
assert conn.getresponse().status == 200
conn.close()

# 润色：第一个服务连不上，自动用局域网里的本地模型；采用后写回模块并留底
old_text = ps[2]['text']
a = call('POST', '/api/ai/polish', body={'text': old_text, 'mode': '润色'})[1]
assert a['text'] == '我方公司做职业装很多年，质量是稳定可靠的。' and a['provider'] == 'local' and a['warnings'] == [], a
assert call('POST', '/api/ai/polish', body={'text': old_text}, who='')[0] == 401
w = {'set': '银行类范本', 'file': M['投标函'], 'i': ps[2]['i'], 'old': old_text, 'new': a['text'], 'ai': 'local'}
assert call('POST', '/api/module/rewrite', body=w)[0] == 200
assert call('POST', '/api/module/rewrite', body=w)[0] == 409                       # 拿着旧文字再改：拒绝
assert call('GET', '/api/module', {'set': '银行类范本', 'file': M['投标函']})[1]['paragraphs'][2]['text'] == a['text']
log = json.load(open(os.path.join(root, '银行类范本', '_修改记录.json'), encoding='utf-8'))
assert log[0]['who'] == '经办甲' and log[0]['old'] == old_text and log[0]['ai'] == 'local'
assert not any(n.startswith('_') for n in [e['name'] for e in call('GET', '/api/list', {'lib': '模板库', 'path': '模块库/银行类范本'})[1]])   # 备份和记录不在列表里

# 读标：贴文字或传文件，只给出处对得上的候选
tender = '第三章 投标人须知\n投标人须提供营业执照复印件。投标人应提交法定代表人授权书；投标人须提交西服样衣两套。' + '其他条款。' * 10
t = call('POST', '/api/ai/read_tender', {'paste': '1'}, {'text': tender})[1]['items']
assert [x['title'] for x in t] == ['营业执照复印件', '法定代表人授权书', '西服样衣两套'] and t[2]['channel'] == '样衣'
assert call('POST', '/api/ai/read_tender', {'name': '招标文件.txt'}, tender.encode('utf-8'))[1]['items'] == t
# PDF 的招标文件直接读：一句话被版面折成两行、每页有页眉页脚，读出来的候选和贴文字的一样
import test_pdf
pdf_dir = tempfile.mkdtemp()
body_lines = ['第三章 投标人须知', '投标人须提供营业执照复印件。投标人应提交法定代表', '人授权书；投标人须提交西服样衣两套。'] + ['其他条款。'] * 10
pages = ['某某银行招标文件\n%s\n第 %d 页' % ('\n'.join(body_lines[i:i + 3]), i // 3 + 1) for i in range(0, len(body_lines), 3)]
test_pdf.make_pdf(os.path.join(pdf_dir, 'a.pdf'), pages)
r = call('POST', '/api/ai/read_tender', {'name': '招标文件.pdf'}, open(os.path.join(pdf_dir, 'a.pdf'), 'rb').read())[1]
assert r['items'] == t and r['chars'] > 60 and r['note'] == '', r
test_pdf.make_pdf(os.path.join(pdf_dir, 'b.pdf'), pages[:1] + [None, None])        # 后两页是扫描图片：照读，并说明哪几页没读出来
r = call('POST', '/api/ai/read_tender', {'name': '招标文件.pdf'}, open(os.path.join(pdf_dir, 'b.pdf'), 'rb').read())[1]
assert r['items'] == t and '有 2 页是扫描图片' in r['note'] and '第 2、3 页' in r['note'], r
test_pdf.make_pdf(os.path.join(pdf_dir, 'c.pdf'), [None, None])                    # 整份是扫描件
st, r = call('POST', '/api/ai/read_tender', {'name': '招标文件.pdf'}, open(os.path.join(pdf_dir, 'c.pdf'), 'rb').read())
assert st == 400 and '扫描' in r['error'], (st, r)
st, r = call('POST', '/api/ai/read_tender', {'name': '招标文件.pdf'}, b'%PDF-1.4')
assert st == 400 and '不是有效的 PDF' in r['error'], (st, r)

# 扫描件先做文字识别再读。这里把本机的识别引擎换成假的（真引擎在 test_ocr.py 里测）：每页的第一张图认出一段字
import ocr
real_engines, real_files, seen = ocr.engines, ocr.recognize_files, []
have = lambda ok: (lambda refresh=False: [{'id': 'tesseract', 'label': 'Tesseract', 'ok': ok, 'detail': ''}])
ocr.engines = have(True)
ocr.recognize_files = lambda paths, engine, ai_fn=None: (seen.append((engine, [os.path.basename(x) for x in paths])) or [mock_ai.SEEN if x.endswith('1_0.png') or 'img' in x else '' for x in paths])
big = lambda name, pages: (test_pdf.make_pdf(os.path.join(pdf_dir, name), pages, image=(400, 400)), open(os.path.join(pdf_dir, name), 'rb').read())[1]
assert call('GET', '/api/state')[1]['ocr'] == {'local': 'Tesseract', 'ai': ''}
r = call('POST', '/api/ai/read_tender', {'name': '扫描的招标文件.pdf'}, big('d.pdf', [None, None]))[1]      # 整份是扫描件：第 1 页认出来了，第 2 页没认出来
assert [x['title'] for x in r['items']] == [x['title'] for x in t], r
assert '有 1 页是扫描图片，文字是识别出来的，可能有错字，请对照原件（第 1 页）' in r['note'] and '读不出文字（第 2 页）' in r['note'], r['note']
assert seen == [('tesseract', ['p00001_0.png', 'p00002_0.png'])], seen
r = call('POST', '/api/ai/read_tender', {'name': '拍照的招标文件.jpg'}, b'\xff\xd8\xff\xe0' + b'0' * 64)[1]          # 图片也能读
assert [x['title'] for x in r['items']] == [x['title'] for x in t] and r['note'].startswith('这是图片，文字是识别出来的') and seen[-1] == ('tesseract', ['img.jpg']), (r, seen)
ocr.recognize_files = lambda paths, engine, ai_fn=None: ['' for _ in paths]
st, r = call('POST', '/api/ai/read_tender', {'name': '扫描的招标文件.pdf'}, big('d.pdf', [None, None]))
assert st == 400 and '文字识别没有认出像样的文字' in r['error'], r
# 本机没有引擎：没配能看图的 AI 就明说读不了；配了就先问人同不同意把图片发出去
ocr.engines, ocr.recognize_files = have(False), real_files
st, r = call('POST', '/api/ai/read_tender', {'name': '扫描的招标文件.pdf'}, big('d.pdf', [None, None]))
assert st == 400 and '没有可用的文字识别引擎' in r['error'], r
st, r = call('POST', '/api/ai/read_tender', {'name': '拍照的招标文件.png'}, b'x')
assert st == 400 and '这是一张图片' in r['error'], r
assert call('POST', '/api/ai/config', body={'providers': [dict(x, vision=x['name'] == 'local') for x in two]})[0] == 200
assert call('GET', '/api/state')[1]['ocr'] == {'local': '', 'ai': '局域网里的本地模型'}
before = len(mock_ai.Handler.calls)
assert call('POST', '/api/ai/read_tender', {'name': '扫描的招标文件.pdf'}, big('d.pdf', [None, None]))[1] == {'ask_ocr': {'pages': 2, 'provider': '局域网里的本地模型', 'rest': 0}}
assert len(mock_ai.Handler.calls) == before                                          # 还没同意，什么都没发出去
st, r = call('POST', '/api/ai/read_tender', {'name': '扫描的招标文件.pdf', 'ocr': 'skip'}, big('d.pdf', [None, None]))
assert st == 400 and len(mock_ai.Handler.calls) == before, r
r = call('POST', '/api/ai/read_tender', {'name': '扫描的招标文件.pdf', 'ocr': 'ai'}, big('d.pdf', [None, None]))[1]
sent = mock_ai.Handler.calls[before:]
assert [x['title'] for x in r['items']] == [x['title'] for x in t] and '有 2 页是扫描图片，文字是识别出来的' in r['note'], r
assert [c['image'] for c in sent] == [True, True, False], sent                        # 两页各发一张图，再发一次读标
assert call('POST', '/api/ocr/test', body={'engine': 'ai'})[1]['text'].startswith('第三章') and call('POST', '/api/ocr/test', body={'engine': 'x'})[0] == 400
assert call('POST', '/api/ocr/test', body={'engine': 'ai'}, who='')[0] == 200 and call('GET', '/api/ocr/status')[1]['ai'] == '局域网里的本地模型'
ocr.engines = real_engines
assert call('POST', '/api/ai/config', body={'providers': two})[0] == 200

# 新项目：从模块库拼装——经济部分放前面、不要“资质证书”、客户名换成新的
pid = call('POST', '/api/project/new', body={'title': '东方证券职业装采购', 'deadline': '2026-12-31', 'customer': '东方证券股份有限公司、东方证券'})[1]['id']
call('POST', '/api/customers', body={'names': '某某银行股份有限公司、某某银行'})
p = call('GET', '/api/project', {'id': pid})[1]
pick = lambda *titles: [{'set': '银行类范本', 'file': M[t]} for t in titles]
ask = {'modules': pick('经济部分', '报价表', '商务部分', '投标函', '售后服务'), 'rename': [['某某银行股份有限公司', '东方证券股份有限公司'], ['某某银行', '东方证券']], 'doc_name': '投标文件'}
assert call('POST', '/api/project/assemble', {'id': pid, 'seq': p['seq']}, {'modules': []})[0] == 400
assert call('POST', '/api/project/assemble', {'id': pid, 'seq': 99}, ask)[0] == 409
assert call('POST', '/api/project/assemble', {'id': pid, 'seq': p['seq']}, dict(ask, modules=[{'set': '银行类范本', 'file': '没有.docx'}]))[0] == 404
r = call('POST', '/api/project/assemble', {'id': pid, 'seq': p['seq']}, ask)[1]
assert r['check']['total'] == 0 and r['content']['total'] == 0 and r['content']['structure'] == [] and r['modules'] == 5 and r['renamed'] == {'某某银行股份有限公司': 1, '某某银行': 0}, r
p = r['project']
assert p['vi']['total'] == 0 and p['vi']['path'].endswith('_拼装.docx') and not any('VI' in x or '疑点' in x for x in p['print_blockers'])
word = os.path.join(dirs['项目库'], p['vi']['path'])
flat = vi.text_of(zipfile.ZipFile(word).read('word/document.xml').decode('utf-8'))
for want in ('第一部分：经济部分', '第二部分：商务部分', '一、投标函', '二、售后服务', '致：东方证券股份有限公司', '东方证券职业装采购', '质量是稳定可靠的'):
    assert want in flat, want
assert '某某银行' not in flat and '资质证书' not in flat

# 没换客户名就拼：旧客户名会被内容检查拦下来
r0 = call('POST', '/api/project/assemble', {'id': pid, 'seq': p['seq']}, dict(ask, rename=[]))[1]
assert [x['kind'] for x in r0['content']['names']] == ['出现别的客户名称'] and any('1 处内容疑点尚未核对' in x for x in r0['project']['print_blockers'])
p = call('POST', '/api/project/assemble', {'id': pid, 'seq': r0['project']['seq']}, ask)[1]['project']

# 在项目稿里找一段文字、AI 改写、采用：另存新稿，全部检查重做，稿次加一
assert call('GET', '/api/project/paras', {'id': pid, 'q': '质'})[0] == 400
found = call('GET', '/api/project/paras', {'id': pid, 'q': '质保期'})[1]['paragraphs']
assert len(found) == 1 and found[0]['text'] == '合同签订后交货期 45 天内完成，质保期两年。'
b = call('POST', '/api/ai/polish', body={'text': '加数字：' + found[0]['text'], 'mode': '扩写'})[1]
assert any('新增了原文没有的数字' in x for x in b['warnings'])              # 模型加了数字：页面会警告，由人决定
fix = {'i': found[0]['i'], 'old': found[0]['text'], 'new': '合同签订后交货期 45 天内完成，质保期两年，终身维护。'}
r = call('POST', '/api/project/rewrite', {'id': pid, 'seq': p['seq']}, fix)[1]
assert r['check']['total'] == 0 and r['project']['revision'] == p['revision'] + 1 and r['project']['vi']['hash'] != p['vi']['hash'] and r['project']['vi']['path'] != p['vi']['path']
assert call('POST', '/api/project/rewrite', {'id': pid, 'seq': r['project']['seq']}, fix)[0] == 409
assert os.path.exists(word)                                                    # 改之前的那一稿还在
p = r['project']
assert sorted(n[-10:] for n in os.listdir(os.path.dirname(word))) == sorted(n[-10:] for n in os.listdir(os.path.dirname(word)) if not n.startswith('_'))

# AI 通读全文：交货期 30 天和 45 天对不上 → 记为疑点，要人核对写结论；模型编的那条被丢掉
r = call('POST', '/api/project/ai_check', {'id': pid})[1]
assert r['found'] == 1 and r['dropped'] == 1, r
p = r['project']
assert p['vi']['content']['total'] == 1 and p['vi']['content']['ai'][0]['kind'] == 'AI：前后说法不一致' and any('1 处内容疑点尚未核对' in x for x in p['print_blockers'])
assert 'local qwen' in p['history'][-1]['action']
r = call('POST', '/api/project/act', {'id': pid, 'seq': p['seq'], 'action': 'confirm_content', 'reason': '已与生产确认，统一为 45 天，下一稿改'})[1]
assert not any('疑点' in x for x in r['print_blockers'])
# AI 从标书里找承诺：只给候选、不保存；原话对不上的丢掉；采用要人点
r = call('POST', '/api/project/ai_commitments', {'id': pid})[1]
assert r['items'] and r['dropped'] == 1 and all(x['source'] and '十年备件' not in x['text'] for x in r['items']), r
p = call('GET', '/api/project', {'id': pid})[1]
assert not p.get('commitments')
p = call('POST', '/api/project/act', {'id': pid, 'seq': p['seq'], 'action': 'add_commitment', 'text': r['items'][0]['text'], 'source': r['items'][0]['source'], 'owner': '生产辛', 'due': r['items'][0]['due']})[1]
assert len(p['commitments']) == 1 and p['revision'] == call('GET', '/api/project', {'id': pid})[1]['revision'] and p['vi']       # 登记承诺不让本稿重来
empty = call('POST', '/api/project/new', body={'title': '空项目', 'deadline': '2026-12-31', 'customer': '甲'})[1]['id']
assert '还没有 Word 稿' in call('POST', '/api/project/ai_check', {'id': empty})[1]['error']

# 所有 AI 请求都发到了本机假服务
assert mock_ai.Handler.calls and all(c['path'] == '/v1/chat/completions' for c in mock_ai.Handler.calls)
print('拆模块、搜索、AI 设置与密钥保护、备用服务、润色采用留底、读标、换序拼装、客户名替换、改段落重检、AI 通读、AI 找承诺、扫描件识别后读标场景通过')
