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
assert r2['content']['total'] == 3 and any('3 处报价或客户名疑点尚未核对' in x for x in r2['project']['print_blockers'])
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
assert not os.listdir(os.path.join(dirs['项目库'], '_临时'))                        # 临时文件都清掉了
print('安装、三库、权限、路径安全、项目全流程、VI 登记和并发冲突场景通过')
