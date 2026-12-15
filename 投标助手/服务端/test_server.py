# -*- coding: utf-8 -*-
"""服务接口回归用例：在临时目录起一个真服务，走一遍安装、三库、项目、VI 和安全边界。
运行：python 服务端/test_server.py"""
import json, os, sys, tempfile, threading, urllib.request, urllib.error
from urllib.parse import quote, urlencode
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server, test_vi

d = tempfile.mkdtemp()
server.CONFIG_PATH = os.path.join(d, '配置.json')
server.load_config()
srv = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d' % srv.server_address[1]


def call(method, path, params=None, body=None, who='经办甲', key=''):
    url = BASE + path + ('?' + urlencode(params) if params else '')
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data if method == 'POST' else None, method=method,
                                 headers={'X-User': quote(who), 'X-Key': quote(key)})
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read()
            return r.status, json.loads(raw) if 'json' in r.headers['Content-Type'] else raw
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# 首次安装：未设置前什么都不能用；设置后自动建分类、放 VI 模板和封面底图
assert call('GET', '/api/state')[1]['configured'] is False
assert call('GET', '/api/list', {'lib': '资料库'})[0] == 409
dirs = {k: os.path.join(d, '数据', k) for k in server.LIBS}
assert call('POST', '/api/setup', body={'dirs': dict(dirs, 图片库=dirs['资料库'])})[0] == 400       # 不能共用一个文件夹
assert call('POST', '/api/setup', body={'dirs': dirs, 'edit_key': '口令123'})[0] == 200
st = call('GET', '/api/state')[1]
assert st['configured'] and st['need_key'] and st['dirs'] == dirs
assert [e['name'] for e in call('GET', '/api/list', {'lib': '资料库'})[1]] == sorted(server.SUBDIRS['资料库'])
assert call('GET', '/api/list', {'lib': '模板库', 'path': '标书模板'})[1][0]['name'] == '新版VI标准模板.docx'
assert call('GET', '/api/list', {'lib': '图片库', 'path': 'VI素材'})[1][0]['image']
assert json.load(open(server.CONFIG_PATH, encoding='utf-8'))['dirs'] == dirs

# 权限：查看不要口令；修改要姓名 + 口令
up = {'lib': '资料库', 'path': '资质证书', 'name': '质量体系证书.pdf', 'expires': '2027-06-30', 'note': 'ISO9001'}
assert call('POST', '/api/upload', up, b'%PDF-1.4 cert', who='')[0] == 401
assert call('POST', '/api/upload', up, b'%PDF-1.4 cert')[0] == 403
K = dict(key='口令123')
assert call('POST', '/api/upload', up, b'%PDF-1.4 cert', **K)[1]['name'] == '质量体系证书.pdf'
assert call('POST', '/api/upload', up, b'%PDF-1.4 cert v2', **K)[1]['name'] == '质量体系证书（2）.pdf'   # 同名不覆盖
e = call('GET', '/api/list', {'lib': '资料库', 'q': 'iso'})[1]
assert len(e) == 2 and e[0]['expires'] == '2027-06-30' and e[0]['expired'] is False
assert call('GET', '/api/file', {'lib': '资料库', 'path': '资质证书/质量体系证书.pdf'})[1] == b'%PDF-1.4 cert'

# 安全边界：不能跳出库目录，不能写隐藏名，不能直接写项目库
for bad in ('../配置.json', '资质证书/../../配置.json', '/etc/passwd', '..\\配置.json'):
    assert call('GET', '/api/file', {'lib': '资料库', 'path': bad})[0] in (400, 404), bad
assert call('POST', '/api/upload', dict(up, name='_台账.json'), b'{}', **K)[0] == 400
assert call('POST', '/api/upload', dict(up, name='../x.txt'), b'x', **K)[1]['name'] == 'x.txt'
assert not os.path.exists(os.path.join(dirs['资料库'], 'x.txt'))
assert call('POST', '/api/upload', dict(up, lib='项目库', path=''), b'x', **K)[0] == 400
assert call('POST', '/api/mkdir', {'lib': '图片库', 'path': '', 'name': '2026 新款'}, **K)[0] == 200

# 缺项的登记请求不能把已有的有效期清掉
assert call('POST', '/api/meta', {'lib': '资料库', 'path': '资质证书/质量体系证书.pdf'}, {'expires': None, 'note': None}, **K)[0] == 400
assert call('POST', '/api/meta', {'lib': '资料库', 'path': '资质证书/质量体系证书.pdf'}, {'note': 'x'}, **K)[0] == 400
assert call('GET', '/api/list', {'lib': '资料库', 'q': '质量体系证书.pdf'})[1][0]['expires'] == '2027-06-30'

# 台账导入：先看对照结果（不保存），确认后一次写入；到期提醒按今天算
import datetime, test_ledger
day = lambda n: (datetime.date.today() + datetime.timedelta(days=n)).isoformat()
call('POST', '/api/upload', {'lib': '资料库', 'path': '资质证书', 'name': '营业执照.jpg'}, b'jpg', **K)
call('POST', '/api/upload', {'lib': '资料库', 'path': '检测报告', 'name': '面料检测报告2026.pdf'}, b'%PDF-1.4', **K)
book = os.path.join(d, '台账.xlsx')
test_ledger.make_xlsx(book, [('证书', [['证书名称', '有效期至', '备注'], ['营业执照', '长期', ''], ['面料检测报告2026', day(20), '到期前送检'],
                                     ['质量体系证书', day(-3), ''], ['环保证书', '2030-01-01', '']])])
raw = open(book, 'rb').read()
assert call('POST', '/api/ledger/preview', {'lib': '资料库', 'name': '台账.xlsx'}, raw, who='')[0] == 401
assert call('POST', '/api/ledger/preview', {'lib': '图片库', 'name': '台账.xlsx'}, raw, **K)[0] == 400
assert call('POST', '/api/ledger/preview', {'lib': '资料库', 'name': '台账.xls'}, raw, **K)[0] == 400
assert '不是有效的 Excel' in call('POST', '/api/ledger/preview', {'lib': '资料库', 'name': '台账.xlsx'}, b'x', **K)[1]['error']
pv = call('POST', '/api/ledger/preview', {'lib': '资料库', 'name': '台账.xlsx'}, raw, **K)[1]
assert [(x['name'], x['status'], len(x['paths'])) for x in pv['rows']] == [('营业执照', '匹配', 1), ('面料检测报告2026', '匹配', 1), ('质量体系证书', '匹配', 1), ('环保证书', '没找到文件', 0)], pv   # 名称完全相同的优先，不和“质量体系证书（2）”混
assert call('GET', '/api/list', {'lib': '资料库', 'q': '面料'})[1][0]['expires'] == ''                 # 只看不存
items = [{'path': x['paths'][0], 'expires': x['expires'], 'note': x['note']} for x in pv['rows'][:3]]
assert call('POST', '/api/ledger/apply', {'lib': '资料库'}, {'items': items + [{'path': '没有.pdf', 'expires': day(1)}]}, **K)[0] == 404
assert call('POST', '/api/ledger/apply', {'lib': '资料库'}, {'items': [dict(items[1], expires='明年')]}, **K)[0] == 400
assert call('GET', '/api/list', {'lib': '资料库', 'q': '面料'})[1][0]['expires'] == ''                 # 有一条不对就整批不写
assert call('POST', '/api/ledger/apply', {'lib': '资料库'}, {'items': items}, **K)[1]['count'] == 3
e = {x['name']: x for x in call('GET', '/api/list', {'lib': '资料库', 'q': ''})[1] + call('GET', '/api/list', {'lib': '资料库', 'q': '.'})[1]}
assert e['面料检测报告2026.pdf']['expires'] == day(20) and e['面料检测报告2026.pdf']['note'] == '到期前送检' and e['营业执照.jpg']['note'] == '长期有效'
assert e['质量体系证书.pdf']['expired'] and e['质量体系证书.pdf']['note'] == 'ISO9001'                 # 台账没写备注：原来的备注留着
assert call('POST', '/api/ledger/preview', {'lib': '资料库', 'name': '台账.xlsx'}, raw, **K)[1]['rows'][1]['same']
x = call('GET', '/api/expiring')[1]
assert [(i['name'], i['days']) for i in x['list']] == [('质量体系证书.pdf', -3), ('面料检测报告2026.pdf', 20)] and (x['expired'], x['d30'], x['d90']) == (1, 1, 0), x
call('POST', '/api/meta', {'lib': '资料库', 'path': '资质证书/质量体系证书.pdf'}, {'expires': '2027-06-30', 'note': 'ISO9001'}, **K)   # 恢复，后面的用例要用

# 项目：从资料库选凭据（带出有效期）、VI 统一并登记、PDF 校验、并发冲突
assert call('POST', '/api/project/new', body={'title': '缺招标方', 'deadline': '2026-12-31'}, **K)[0] == 422
pid = call('POST', '/api/project/new', body={'title': '接口回归 · 一标段', 'deadline': '2026-12-31', 'customer': '甲银行'}, **K)[1]['id']
act = lambda p, who='经办甲', body=None, **a: call('POST', '/api/project/act', dict(a, id=pid, seq=p['seq']), body, who=who, **K)
p = call('GET', '/api/project', {'id': pid})[1]
p = act(p, action='add_item', title='质量体系证书', source='附件二', owner='档案室', due='2026-12-20', channel='电子')[1]
stale = p
p = act(p, action='set_evidence', index=0, lib='资料库', path='资质证书/质量体系证书.pdf')[1]
assert p['items'][0]['evidence']['expires'] == '2027-06-30' and p['item_status'] == ['已收件']
assert act(stale, action='request_item', index=0)[0] == 409                      # 旧页面操作被拒

# 读标双人核对：各读各的——自己没登记之前，看不到别人读到了什么
assert any('读标要两个人各自登记' in x for x in p['print_blockers'])
p = act(p, action='submit_read', body={'text': '质量体系证书｜附件二\n业绩合同'})[1]
assert p['read_mine'] and p['reads']['经办甲']['count'] == 2 and len(p['reads']['经办甲']['items']) == 2 and len(p['read_table']) == 2
other = call('GET', '/api/project', {'id': pid}, who='复读戊')[1]
assert not other['read_mine'] and other['reads']['经办甲']['count'] == 2 and other['reads']['经办甲']['items'] == [] and other['read_table'] == []
assert '业绩合同' not in json.dumps(other, ensure_ascii=False).replace(json.dumps(other['history'], ensure_ascii=False), '')
p = act(p, who='复读戊', action='submit_read', body={'text': '质量体系证书复印件'})[1]
assert p['read_mine'] and [(r['title'], r['by'], bool(r['listed'])) for r in p['read_table']] == [('质量体系证书复印件', ['复读戊', '经办甲'], True), ('业绩合同', ['经办甲'], False)]
assert any('有 1 项还没有着落' in x for x in p['print_blockers'])
p = act(p, action='drop_read', title='业绩合同', reason='本次招标不评业绩')[1]
assert not any('读标' in x for x in p['print_blockers']) and p['read_table'][1]['dropped']['who'] == '经办甲'
old = os.path.join(d, '旧格式.docx'); test_vi.old_docx(old)
r = call('POST', '/api/vi/unify', {'id': pid, 'seq': p['seq'], 'name': '合卷稿.docx', 'project': '接口回归', 'cover': 'add'}, open(old, 'rb').read(), **K)[1]
assert r['check']['ok'] and r['content_unchanged'] and r['project']['vi']['total'] == 0 and r['name'].endswith('合卷稿_新版VI.docx')
assert r['content']['total'] == 0 and r['content']['customer'] == '甲银行' and r['project']['vi']['content']['total'] == 0
p = r['project']
assert call('GET', '/api/file', {'lib': '项目库', 'path': r['path']})[1][:2] == b'PK'

# 报价和客户名检查：别的客户 = 客户名单 + 其他项目的招标方；有疑点要核对后才放行
import zipfile
import test_content as tc
call('POST', '/api/project/new', body={'title': '另一个项目', 'deadline': '2026-12-31', 'customer': '乙银行'}, **K)
assert call('POST', '/api/customers', body={'names': '丙保险、丁医院\n丙保险'}, **K)[1]['count'] == 2
assert call('POST', '/api/customers', body={'names': 'x'})[0] == 403
c = call('GET', '/api/customers')[1]
assert c['list'] == ['丁医院', '丙保险'] and c['from_projects'] == ['乙银行', '甲银行']
dirty = os.path.join(d, '脏稿.docx')
with zipfile.ZipFile(old) as zi, zipfile.ZipFile(dirty, 'w', zipfile.ZIP_DEFLATED) as zo:   # 在正常稿里掺进别的客户名和算错的报价
    for n in zi.namelist():
        raw = zi.read(n)
        if n == 'word/document.xml':
            add = tc.p('致：甲银行') + tc.p('感谢乙银行和丙保险的信任。') + tc.tbl([tc.HEAD, ['1', '男西服', '100', '1280', '128800', '']])
            raw = raw.decode('utf-8')
            at = raw.rindex('<w:sectPr')   # 正文末尾的分节属性之前
            raw = (raw[:at] + add + raw[at:]).encode('utf-8')
        zo.writestr(n, raw)
r2 = call('POST', '/api/vi/check', {'name': '脏稿.docx', 'customer': '甲银行'}, open(dirty, 'rb').read(), **K)[1]['content']
assert [x['kind'] for x in r2['price'] + r2['names']] == ['数量×单价不等于金额', '出现别的客户名称', '出现别的客户名称'] and r2['known'] == 4
assert r2['names'][0]['where'] == '正文“感谢乙银行和丙保险的信任。”' and sorted(x['text'][:5] for x in r2['names']) == ['“丙保险”', '“乙银行”']
r2 = call('POST', '/api/vi/unify', {'id': pid, 'seq': p['seq'], 'name': '脏稿.docx', 'mode': 'check'}, open(dirty, 'rb').read(), **K)[1]
assert r2['content']['total'] == 3 and any('3 处内容疑点尚未核对' in x for x in r2['project']['print_blockers'])
assert act(r2['project'], action='confirm_content', reason='')[0] == 422
p = act(r2['project'], action='confirm_content', reason='已改正并与报价负责人核对')[1]
assert not any('疑点' in x for x in p['print_blockers']) and p['vi']['content_ok']['by'] == '经办甲'
r = call('POST', '/api/vi/unify', {'id': pid, 'seq': p['seq'], 'name': '合卷稿.docx', 'project': '接口回归', 'cover': 'add'}, open(old, 'rb').read(), **K)[1]
p = r['project']
assert call('POST', '/api/vi/check', {'name': '旧稿.docx'}, open(old, 'rb').read(), **K)[1]['total'] > 0
assert call('POST', '/api/vi/check', {'name': '旧稿.doc'}, b'x', **K)[0] == 400
assert call('POST', '/api/vi/check', {'name': '假.docx'}, b'not a zip', **K)[0] == 400
assert act(p, action='set_draft', name='合卷.pdf', body=b'not pdf')[0] == 400
p = act(p, action='set_draft', name='合卷.pdf', body=b'%PDF-1.4 draft')[1]
p = act(p, action='check')[1]
assert act(p, action='review')[0] == 422                                         # 经办人不能自审
p = act(p, who='复核丁', action='review')[1]
p = act(p, who='复核戊', action='review')[1]
assert p['print_blockers'] == []
p = act(p, action='seal', name='签毕.pdf', body=b'%PDF-1.4 sealed')[1]
p = act(p, who='授权己', action='release')[1]
p = act(p, action='receipt', channel='电子', name='平台受理回执.png', body=b'png')[1]
assert p['submission_blockers'] == [] and next(x for x in call('GET', '/api/projects')[1] if x['id'] == pid)['done']
# 递交之后：等开标结果 → 登记结果 → 收尾事项办结 → 结案；交接清单随时可导出
row = lambda: next(x for x in call('GET', '/api/projects')[1] if x['id'] == pid)
assert row()['after'] == '等开标结果（出结果后请登记）' and not row()['closed'] and p['after_blockers'] == ['等开标结果（出结果后请登记）']
p = act(p, action='add_commitment', text='合同签订后 45 天内交货', source='第三章', owner='生产辛', due='45 天')[1]
assert act(p, action='set_result', kind='赢了')[0] == 422
p = act(p, action='set_result', kind='未中标', note='排名第二')[1]
assert p['result']['kind'] == '未中标' and [f['title'] for f in p['followups']] == ['复盘：记下本次未中标或流标的原因'] and row()['result'] == '未中标' and row()['after_left'] == 1
assert act(p, action='add_item', title='补一项', source='x', owner='x', due='2026-12-20', channel='电子')[0] == 422      # 结果登记后标书冻结
p = act(p, action='set_followup', index=0, owner='经办甲', due='2027-01-10')[1]
p = act(p, action='done_followup', index=0, note='价格分落后 3 分，已记入复盘表')[1]
assert p['closed'] and row()['closed']
st, raw = call('GET', '/api/project/handover', {'id': pid})
assert st == 200 and raw[:2] == b'PK'
ho = os.path.join(d, '交接清单.docx'); open(ho, 'wb').write(raw)
import vi as vi_mod, modules as mod
text = mod.full_text(ho)
assert vi_mod.check(ho)['total'] == 0 and all(x in text for x in ('交接清单', '未中标，排名第二', '合同签订后 45 天内交货', '生产辛', '质量体系证书', '价格分落后 3 分')), text
assert call('GET', '/api/project/handover', {'id': '000000000000'})[0] == 404
assert not os.listdir(os.path.join(dirs['项目库'], '_临时'))                        # 临时文件都清掉了
print('安装、三库、权限、路径安全、台账导入、读标核对、项目全流程、递交后收尾与交接清单、VI 登记和并发冲突场景通过')
