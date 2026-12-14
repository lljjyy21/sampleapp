# -*- coding: utf-8 -*-
"""手机号 + 验证码登录。只用标准库。

- 人员名单（手机号 → 姓名）由主机维护，只有名单里的人能登录。
- 验证码 6 位，5 分钟有效，最多试 5 次，同一手机号 60 秒内只发一次。
- 登录成功后发一个会话凭证（浏览器 Cookie），30 天有效；只保存它的摘要。
- 验证码的发送方式可换：host = 显示在主机上由管理员告知；aliyun = 阿里云短信。
"""
import base64, hashlib, hmac, json, os, re, secrets, threading, time, urllib.request, uuid
from urllib.parse import quote

CODE_TTL, CODE_TRIES, RESEND_WAIT, SESSION_DAYS = 300, 5, 60, 30
PHONE = re.compile(r'^1[3-9]\d{9}$')
LOCK = threading.RLock()
CODES = {}      # 手机号 -> {'hash','expires','tries','sent','plain'(仅 host 方式)}


class AuthError(Exception):
    pass


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def mask(phone):
    return phone[:3] + '****' + phone[-4:]


def _load(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(path, data):
    tmp = '%s.%s.tmp' % (path, uuid.uuid4().hex[:6])
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


class Auth:
    def __init__(self, folder, sms=None, now=time.time):
        """folder：存名单和会话的文件夹（项目库）。sms：发送设置。now 可在测试里替换。"""
        self.roster_path = os.path.join(folder, '_人员.json')
        self.session_path = os.path.join(folder, '_会话.json')
        self.sms = sms or {'provider': 'host'}
        self.now = now

    # ---- 名单 ----
    def roster(self):
        return _load(self.roster_path)

    def add_person(self, phone, name):
        phone, name = (phone or '').strip(), (name or '').strip()
        if not PHONE.match(phone):
            raise AuthError('手机号应为 11 位大陆手机号')
        if not name or len(name) > 30:
            raise AuthError('请填写姓名')
        with LOCK:
            r = self.roster()
            if any(v['name'] == name and k != phone for k, v in r.items()):
                raise AuthError('名单里已有同名的人，请加以区分（如“张伟-技术”）')
            r[phone] = {'name': name}
            _save(self.roster_path, r)

    def remove_person(self, phone):
        with LOCK:
            r = self.roster()
            if r.pop(phone, None) is None:
                raise AuthError('名单里没有这个手机号')
            _save(self.roster_path, r)
            s = {k: v for k, v in _load(self.session_path).items() if v['phone'] != phone}   # 同时让此人下线
            _save(self.session_path, s)
            CODES.pop(phone, None)

    # ---- 验证码 ----
    def send_code(self, phone):
        phone = (phone or '').strip()
        if not PHONE.match(phone):
            raise AuthError('手机号应为 11 位大陆手机号')
        if phone not in self.roster():
            raise AuthError('这个手机号不在人员名单里，请联系管理员在主机上添加')
        with LOCK:
            old = CODES.get(phone)
            wait = RESEND_WAIT - (self.now() - old['sent']) if old else 0
            if wait > 0:
                raise AuthError('验证码刚发过，请 %d 秒后再试' % (int(wait) + 1))
            code = '%06d' % secrets.randbelow(10 ** 6)
            entry = {'hash': digest(phone + code), 'expires': self.now() + CODE_TTL, 'tries': 0, 'sent': self.now()}
            if self.sms.get('provider') == 'aliyun':
                send_aliyun(self.sms, phone, code)
            else:
                entry['plain'] = code
            CODES[phone] = entry
        return self.sms.get('provider', 'host')

    def pending(self):
        """host 方式下，主机上能看到的待告知验证码。"""
        t, r = self.now(), self.roster()
        return [{'phone': p, 'name': r.get(p, {}).get('name', ''), 'code': c['plain'], 'left': int(c['expires'] - t)}
                for p, c in CODES.items() if 'plain' in c and c['expires'] > t]

    def verify(self, phone, code):
        """验证码正确则返回会话凭证（交给浏览器保存）。"""
        phone, code = (phone or '').strip(), (code or '').strip()
        with LOCK:
            c = CODES.get(phone)
            if not c or c['expires'] < self.now():
                CODES.pop(phone, None)
                raise AuthError('验证码已过期，请重新获取')
            c['tries'] += 1
            if c['tries'] > CODE_TRIES:
                CODES.pop(phone, None)
                raise AuthError('验证码输错次数过多，请重新获取')
            if not hmac.compare_digest(c['hash'], digest(phone + code)):
                raise AuthError('验证码不正确')
            CODES.pop(phone, None)
            if phone not in self.roster():
                raise AuthError('这个手机号已不在人员名单里')
            token = secrets.token_urlsafe(32)
            s = {k: v for k, v in _load(self.session_path).items() if v['expires'] > self.now()}
            s[digest(token)] = {'phone': phone, 'expires': self.now() + SESSION_DAYS * 86400}
            _save(self.session_path, s)
            return token

    # ---- 会话 ----
    def person(self, token):
        """凭证有效则返回 {'phone','name'}，否则 None。"""
        if not token:
            return None
        s = _load(self.session_path).get(digest(token))
        if not s or s['expires'] < self.now():
            return None
        p = self.roster().get(s['phone'])
        return {'phone': s['phone'], 'name': p['name']} if p else None

    def logout(self, token):
        with LOCK:
            s = _load(self.session_path)
            if s.pop(digest(token or ''), None) is not None:
                _save(self.session_path, s)


# ---- 阿里云短信（SendSms，签名方式 1.0）。需要主机能上外网，并已在阿里云开通短信、备案好签名和模板。 ----

def _enc(s):
    return quote(str(s), safe='~')


def aliyun_url(sms, phone, code, nonce=None, timestamp=None):
    p = {'AccessKeyId': sms['access_key_id'], 'Action': 'SendSms', 'Format': 'JSON', 'PhoneNumbers': phone,
         'RegionId': 'cn-hangzhou', 'SignName': sms['sign_name'], 'SignatureMethod': 'HMAC-SHA1',
         'SignatureNonce': nonce or uuid.uuid4().hex, 'SignatureVersion': '1.0', 'TemplateCode': sms['template_code'],
         'TemplateParam': json.dumps({'code': code}, separators=(',', ':')),
         'Timestamp': timestamp or time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'Version': '2017-05-25'}
    query = '&'.join('%s=%s' % (_enc(k), _enc(p[k])) for k in sorted(p))
    to_sign = 'GET&%2F&' + _enc(query)
    sig = base64.b64encode(hmac.new((sms['access_key_secret'] + '&').encode(), to_sign.encode(), hashlib.sha1).digest()).decode()
    return 'https://dysmsapi.aliyuncs.com/?Signature=%s&%s' % (_enc(sig), query)


def send_aliyun(sms, phone, code):
    if not all(sms.get(k) for k in ('access_key_id', 'access_key_secret', 'sign_name', 'template_code')):
        raise AuthError('短信设置不完整，请管理员在主机的“设置”页补全')
    try:
        with urllib.request.urlopen(aliyun_url(sms, phone, code), timeout=10) as r:
            data = json.loads(r.read().decode('utf-8'))
    except Exception as e:
        raise AuthError('短信发送失败：连不上短信服务（%s）。请确认主机能上外网。' % type(e).__name__)
    if data.get('Code') != 'OK':
        raise AuthError('短信发送失败：%s' % (data.get('Message') or data.get('Code') or '未知原因'))
