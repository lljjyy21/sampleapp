# -*- coding: utf-8 -*-
"""手机号 + 验证码登录的回归用例。运行：python 服务端/test_auth.py"""
import json, os, sys, tempfile, threading, urllib.request, urllib.error
from urllib.parse import quote, urlencode, urlparse, parse_qs
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth, server

# ---------- 规则本身（用假时钟） ----------
clock = [1000.0]
a = auth.Auth(tempfile.mkdtemp(), now=lambda: clock[0])


def refused(fn, *args):
    try:
        fn(*args)
    except auth.AuthError as e:
        return str(e)
    raise AssertionError('应被拒绝')


assert '11 位' in refused(a.add_person, '12345', '张三')
a.add_person('13800000001', '张三')
assert '同名' in refused(a.add_person, '13800000002', '张三')
a.add_person('13800000002', '李四')
assert '不在人员名单' in refused(a.send_code, '13900000009')          # 名单外的手机号拿不到验证码
assert a.send_code('13800000001') == 'host'
code = a.pending()[0]['code']
assert len(code) == 6 and code.isdigit() and a.pending()[0]['name'] == '张三'
assert '秒后再试' in refused(a.send_code, '13800000001')              # 60 秒内不重发
assert '不正确' in refused(a.verify, '13800000001', '000000' if code != '000000' else '111111')
assert '已过期' in refused(a.verify, '13800000002', code)             # 验证码只对本手机号有效
token = a.verify('13800000001', code)
assert a.person(token) == {'phone': '13800000001', 'name': '张三'} and a.person('伪造') is None and a.person('') is None
assert '已过期' in refused(a.verify, '13800000001', code)             # 用过即作废
assert token not in open(a.session_path, encoding='utf-8').read()     # 只存摘要，不存凭证本身

clock[0] += 61
a.send_code('13800000002'); c2 = a.pending()[0]['code']
wrong = '000000' if c2 != '000000' else '111111'
for _ in range(auth.CODE_TRIES):
    assert '不正确' in refused(a.verify, '13800000002', wrong)
assert '次数过多' in refused(a.verify, '13800000002', c2)             # 试错 5 次后，对的也不行
clock[0] += 61
a.send_code('13800000002'); c3 = a.pending()[0]['code']
clock[0] += auth.CODE_TTL + 1
assert '已过期' in refused(a.verify, '13800000002', c3) and a.pending() == []   # 5 分钟后过期

a.remove_person('13800000001')
assert a.person(token) is None                                         # 移出名单立刻下线
a.add_person('13800000001', '张三')
clock[0] += 61; a.send_code('13800000001'); t2 = a.verify('13800000001', a.pending()[0]['code'])
clock[0] += auth.SESSION_DAYS * 86400 + 1
assert a.person(t2) is None                                            # 30 天后要重新登录
a.logout(t2)

# 阿里云短信请求的组装（真实发送需要账号，这里只核对签名可复算、参数齐全）
sms = {'access_key_id': 'testId', 'access_key_secret': 'testSecret', 'sign_name': '培罗成', 'template_code': 'SMS_1'}
u = auth.aliyun_url(sms, '13800000001', '123456', nonce='n1', timestamp='2026-12-14T00:00:00Z')
q = parse_qs(urlparse(u).query)
assert u == auth.aliyun_url(sms, '13800000001', '123456', nonce='n1', timestamp='2026-12-14T00:00:00Z')
assert q['Action'] == ['SendSms'] and q['SignName'] == ['培罗成'] and json.loads(q['TemplateParam'][0]) == {'code': '123456'}
assert q['Signature'] != parse_qs(urlparse(auth.aliyun_url(dict(sms, access_key_secret='x'), '13800000001', '123456', 'n1', '2026-12-14T00:00:00Z')).query)['Signature']
assert '不完整' in refused(auth.send_aliyun, {'provider': 'aliyun'}, '13800000001', '1')

# ---------- 走真实接口 ----------
d = tempfile.mkdtemp()
server.CONFIG_PATH = os.path.join(d, '配置.json')
server.load_config()
auth.CODES.clear()
srv = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:%d' % srv.server_address[1]


def call(method, path, body=None, params=None, cookie='', who=''):
    url = BASE + path + ('?' + urlencode(params) if params else '')
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data if method == 'POST' else None, method=method,
                                 headers={'X-User': quote(who), 'Cookie': cookie})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read()), (r.headers.get('Set-Cookie') or '').split(';')[0]
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), ''


dirs = {k: os.path.join(d, '数据', k) for k in server.LIBS}
assert call('POST', '/api/setup', {'dirs': dirs})[0] == 200
assert call('POST', '/api/login/config', {'on': True})[0] == 400                      # 名单为空不能开启，避免把自己锁在外面
assert call('POST', '/api/login/person', {'name': '经办甲', 'phone': '13800000001'})[0] == 200
assert call('POST', '/api/login/person', {'name': '复核丁', 'phone': '13800000002'})[0] == 200
new = {'title': '登录回归', 'deadline': '2026-12-31', 'customer': '甲银行'}
assert call('POST', '/api/project/new', new, who='经办甲')[0] == 200                   # 未开启登录时仍按自填姓名
assert call('POST', '/api/login/code', {'phone': '13800000001'})[0] == 400            # 未开启时不发码
assert call('POST', '/api/login/config', {'on': True, 'provider': 'aliyun'})[0] == 400   # 短信设置不全不能保存
assert call('POST', '/api/login/config', {'on': True, 'provider': 'host'})[0] == 200
st = call('GET', '/api/state')[1]
assert st['login'] == {'on': True, 'provider': 'host', 'me': None}
assert call('POST', '/api/project/new', new, who='经办甲')[0] == 401                   # 自填姓名不再算数
assert call('POST', '/api/project/new', new, cookie='bid_session=forged')[0] == 401


def login(phone):
    assert call('POST', '/api/login/code', {'phone': phone})[0] == 200
    code = next(x['code'] for x in call('GET', '/api/login/admin')[1]['pending'] if x['phone'] == phone)
    status, body, cookie = call('POST', '/api/login/verify', {'phone': phone, 'code': code})
    assert status == 200 and cookie.startswith('bid_session=') and len(cookie) > 40
    return cookie


ck = login('13800000001')
assert call('GET', '/api/state', cookie=ck)[1]['login']['me'] == {'name': '经办甲', 'phone': '138****0001'}
pid = call('POST', '/api/project/new', new, cookie=ck, who='冒名者')[1]['id']
p = call('GET', '/api/project', params={'id': pid}, cookie=ck)[1]
assert p['history'][0]['who'] == '经办甲'                                              # 记录的是登录的人，不是页面上填的
assert call('POST', '/api/login/verify', {'phone': '13800000002', 'code': '000000'})[0] == 400

# 开启登录后，其他电脑不登录不能查看；主机本机可以
open(os.path.join(dirs['资料库'], '机密.txt'), 'w', encoding='utf-8').write('报价底稿')
remote = [True]
server.Handler.is_host = lambda self: not remote[0]
for path, params in [('/api/projects', None), ('/api/project', {'id': pid}), ('/api/list', {'lib': '资料库', 'path': ''}),
                     ('/api/file', {'lib': '资料库', 'path': '机密.txt'}), ('/api/search', {'q': '报价'}),
                     ('/api/search/status', None)]:
    assert call('GET', path, params=params)[0] == 401, path                           # 未登录
    assert call('GET', path, params=params, cookie='bid_session=forged')[0] == 401, path
assert call('GET', '/api/state')[0] == 200                                             # 页面仍能知道“需要登录”
assert call('GET', '/api/projects', cookie=ck)[0] == 200                               # 登录后可查看
assert call('GET', '/api/list', params={'lib': '资料库', 'path': ''}, cookie=ck)[0] == 200
assert call('GET', '/api/login/admin', cookie=ck)[0] == 403                            # 登录的人也看不到名单和验证码
remote[0] = False
assert call('GET', '/api/projects')[0] == 401                                          # 主机本机不登录也不能查看
assert call('GET', '/api/file', params={'lib': '资料库', 'path': '机密.txt'})[0] == 401
assert call('GET', '/api/login/admin')[0] == 200 and call('GET', '/api/vi')[0] == 200   # 但仍能进设置管名单、看验证码
assert call('GET', '/api/projects', cookie=ck)[0] == 200                               # 主机登录后可查看
ck2 = login('13800000002')
assert call('POST', '/api/logout', {}, cookie=ck2)[0] == 200
assert call('GET', '/api/state', cookie=ck2)[1]['login']['me'] is None                 # 退出后凭证失效
assert call('POST', '/api/login/remove', {'phone': '13800000001'})[0] == 200
assert call('POST', '/api/project/new', new, cookie=ck)[0] == 401                      # 移出名单后立刻不能修改
adm = call('GET', '/api/login/admin')[1]
assert [r['name'] for r in adm['roster']] == ['复核丁'] and 'access_key_secret' not in adm['sms']
remote[0] = True
assert call('GET', '/api/projects', cookie=ck)[0] == 401                               # 移出名单后也不能再查看
print('名单、验证码时效与次数、会话、退出、移出名单、查看需登录、接口鉴权场景通过')
