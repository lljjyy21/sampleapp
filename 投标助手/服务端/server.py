# -*- coding: utf-8 -*-
"""投标助手局域网服务。只用 Python 标准库，无需安装任何第三方包。

在一台电脑（主机）上运行，本机和局域网内其他电脑都用浏览器访问。
资料库、模板库、图片库、项目库是四个普通文件夹，位置在首次启动时指定，记在 配置.json。
"""
import argparse, hashlib, json, mimetypes, os, re, shutil, socket, sys, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote, quote

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rules, vi, auth, search, content, modules, ai, pdftext, ledger, handover, ocr

ROOT = os.path.dirname(HERE)
LIBS = ('资料库', '模板库', '图片库', '项目库')
SUBDIRS = {
    '资料库': ['资质证书', '业绩合同', '检测报告', '设备厂房', '人员社保', '财务信用', '承诺参数', '其他'],
    '模板库': ['标书模板', '固定表式', '历史范本'],
    '图片库': ['企业形象', '产品款式', '面料工艺', '生产设备', '案例现场', 'VI素材'],
    '项目库': [],
}
IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp')
MAX_UPLOAD = 2 * 1024 ** 3
LOCK = threading.RLock()
CONFIG_PATH = os.path.join(ROOT, '配置.json')
CONFIG = None


class Refuse(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


# ---------- 配置与路径 ----------

def load_config():
    global CONFIG
    try:
        with open(CONFIG_PATH, encoding='utf-8') as f:
            c = json.load(f)
        CONFIG = c if all(os.path.isdir(c['dirs'].get(k, '')) for k in LIBS) else dict(c, broken=True)
    except (OSError, ValueError, KeyError):
        CONFIG = None


def configured():
    return bool(CONFIG) and not CONFIG.get('broken')


def login_cfg():
    return (CONFIG or {}).get('login') or {'on': False, 'sms': {'provider': 'host'}}


def login_on():
    return configured() and bool(login_cfg().get('on'))


def get_auth():
    return auth.Auth(lib_root('项目库'), login_cfg().get('sms'))


INDEX = None


def get_index():
    """全局搜索索引。存在主机本地（配置文件旁边），三个库的位置变了就重开。"""
    global INDEX
    roots = {k: CONFIG['dirs'][k] for k in LIBS[:3]} if configured() else {}
    with LOCK:
        if INDEX is None or INDEX.roots != roots:
            if INDEX is not None:
                INDEX.close()
            INDEX = search.Index(os.path.join(os.path.dirname(CONFIG_PATH), '搜索索引.db'), roots, load_meta, ocr)
            threading.Thread(target=INDEX.refresh, kwargs={'force': True}, daemon=True).start()
        return INDEX


def drives():
    """主机上可以放资料的盘：盘符或挂载点、总容量、剩余空间。"""
    if os.name == 'nt':
        cands = ['%s:\\' % c for c in 'CDEFGHIJKLMNOPQRSTUVWXYZ']
    else:
        cands = [os.path.expanduser('~')] + [os.path.join(b, n) for b in ('/Volumes', '/mnt', '/media') if os.path.isdir(b) for n in sorted(os.listdir(b))]
    out = []
    for d in cands:
        try:
            if os.path.isdir(d):
                u = shutil.disk_usage(d)
                out.append({'path': d, 'free': u.free, 'total': u.total, 'base': os.path.join(d, '投标助手数据')})
        except OSError:
            pass
    return out


def lib_info():
    """每个库现在是否连得上、所在盘还剩多少空间。"""
    out = {}
    for k, d in ((CONFIG or {}).get('dirs') or {}).items():
        ok = os.path.isdir(d)
        try:
            free = shutil.disk_usage(d).free if ok else None
        except OSError:
            free = None
        out[k] = {'online': ok, 'free': free}
    return out


def default_base():
    if os.name == 'nt':
        return ('D:\\' if os.path.isdir('D:\\') else 'C:\\') + '投标助手数据'
    return os.path.join(os.path.expanduser('~'), '投标助手数据')


def save_json(path, data):
    tmp = '%s.%s.tmp' % (path, uuid.uuid4().hex[:6])
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def lib_root(lib):
    if lib not in LIBS:
        raise Refuse('没有这个库：' + str(lib))
    if not configured():
        raise Refuse('尚未完成初始设置', 409)
    return CONFIG['dirs'][lib]


def safe_join(root, rel):
    """把相对路径接到库目录下，绝不允许跳出库目录。"""
    rel = (rel or '').replace('\\', '/').strip('/')
    full = os.path.normpath(os.path.join(root, *[x for x in rel.split('/') if x]))
    if os.path.commonpath([os.path.abspath(root), os.path.abspath(full)]) != os.path.abspath(root):
        raise Refuse('路径不在库目录内')
    return full


def safe_name(name):
    name = os.path.basename((name or '').replace('\\', '/')).strip()
    if not name or name.startswith(('.', '_', '~')) or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
        raise Refuse('文件名不能为空，不能以 . _ ~ 开头，也不能含 < > : " / \\ | ? *')
    return name


def free_path(folder, name):
    """同名文件不覆盖，自动加序号。"""
    stem, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, '%s（%d）%s' % (stem, n, ext))
    return path


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def lan_addresses(port):
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('10.255.255.255', 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        ips.update(i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    return ['http://%s:%d' % (ip, port) for ip in sorted(ips) if not ip.startswith('127.')]


# ---------- 三个库：列目录、台账（有效期、备注） ----------

def meta_path(lib):
    return os.path.join(lib_root(lib), '_台账.json')


def load_meta(lib):
    try:
        with open(meta_path(lib), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def entry(lib, root, full, meta, today):
    rel = os.path.relpath(full, root).replace(os.sep, '/')
    st = os.stat(full)
    m = meta.get(rel, {})
    e = {'name': os.path.basename(full), 'path': rel, 'dir': os.path.isdir(full), 'size': st.st_size,
         'mtime': time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime)),
         'expires': m.get('expires', ''), 'note': m.get('note', ''), 'image': full.lower().endswith(IMAGE_EXT)}
    if e['expires']:
        e['expired'] = e['expires'] < today
    return e


def lib_files(lib):
    """库里的全部文件：[(库内位置, 去掉扩展名并压紧的文件名)]，给台账导入对文件用。"""
    root, out = lib_root(lib), []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not hidden(d)]
        for n in files:
            if not hidden(n):
                out.append((os.path.relpath(os.path.join(base, n), root).replace(os.sep, '/'), ledger.squash(os.path.splitext(n)[0])))
    return out


def expiring():
    """资料库、模板库里已过期和 90 天内到期的文件（文件已不在的不算）。"""
    entries = []
    for lib in ('资料库', '模板库'):
        root = lib_root(lib)
        entries += [(lib, rel, m['expires']) for rel, m in load_meta(lib).items() if m.get('expires') and os.path.isfile(os.path.join(root, rel))]
    return ledger.expiring(entries, time.strftime('%Y-%m-%d'))


def hidden(name):
    return name.startswith(('.', '_', '~$')) or name.endswith(('.tmp', '.part'))


def list_lib(lib, rel, q):
    root = lib_root(lib)
    folder = safe_join(root, rel)
    if not os.path.isdir(folder):
        raise Refuse('文件夹不存在', 404)
    meta, today, out = load_meta(lib), time.strftime('%Y-%m-%d'), []
    if q:
        q = q.lower()
        for base, dirs, files in os.walk(folder):
            dirs[:] = [d for d in dirs if not hidden(d)]
            for n in files:
                full = os.path.join(base, n)
                rel_n = os.path.relpath(full, root).replace(os.sep, '/')
                if not hidden(n) and (q in rel_n.lower() or q in meta.get(rel_n, {}).get('note', '').lower()):
                    out.append(entry(lib, root, full, meta, today))
                    if len(out) >= 500:
                        return out
    else:
        for n in sorted(os.listdir(folder)):
            if not hidden(n):
                out.append(entry(lib, root, os.path.join(folder, n), meta, today))
        out.sort(key=lambda e: (not e['dir'], e['name']))
    return out


# ---------- 项目 ----------

def project_path(pid):
    if not re.match(r'^[0-9a-f]{12}$', pid or ''):
        raise Refuse('项目编号无效')
    return os.path.join(lib_root('项目库'), pid + '.json')


def load_project(pid):
    try:
        with open(project_path(pid), encoding='utf-8') as f:
            return json.load(f)
    except OSError:
        raise Refuse('项目不存在', 404)


def list_projects():
    out = []
    root = lib_root('项目库')
    for n in os.listdir(root):
        if re.match(r'^[0-9a-f]{12}\.json$', n):
            with open(os.path.join(root, n), encoding='utf-8') as f:
                p = json.load(f)
            left, after = rules.submission_blockers(p), rules.after_blockers(p)
            owner = next((i['owner'] for i in p['items'] if rules.item_status(i, p['deadline']) != '已收件'), '')
            out.append({'id': n[:-5], 'title': p['title'], 'deadline': p['deadline'], 'revision': p['revision'],
                        'done': not left, 'left': len(left), 'next': left[0] if left else '递交完成', 'waiting': owner if left else '',
                        'result': (p.get('result') or {}).get('kind', ''), 'closed': not after, 'after': after[0] if after and not left else '',
                        'after_left': len(after) if not left else 0})
    return sorted(out, key=lambda x: (x['closed'], x['done'], x['deadline']))


def customers_path():
    return os.path.join(lib_root('项目库'), '_客户名单.json')


def load_customers():
    try:
        with open(customers_path(), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def project_customers(skip=None):
    """各项目登记的招标方名称（可排除当前项目）。"""
    out, root = set(), lib_root('项目库')
    for n in os.listdir(root):
        if re.match(r'^[0-9a-f]{12}\.json$', n) and n[:-5] != skip:
            try:
                with open(os.path.join(root, n), encoding='utf-8') as f:
                    out.add(json.load(f).get('customer') or '')
            except (OSError, ValueError):
                pass
    return sorted(out - {''})


def content_check(path, customer, pid=None):
    """报价和客户名检查。别的客户 = 客户名单 + 其他项目的招标方。疑点最多留 200 条，免得项目文件过大。"""
    r = content.check(path, customer, load_customers() + project_customers(pid), (CONFIG or {}).get('company') or vi.load_vi()['company'])
    r['price'], r['names'] = r['price'][:200], r['names'][:200]
    s = modules.final_check(path)           # 结构：标题编号、图片、目录
    r['structure'], r['info'], r['ai'] = s['items'][:100], s['info'], None
    r['total'] += len(r['structure'])
    return r


# ---------- 模块库（在模板库下面的“模块库”文件夹里）与 AI ----------

MODULE_KEYS = ('no', 'file', 'level', 'title', 'path', 'chars', 'tables', 'images', 'landscape', 'preview')


def module_root():
    d = os.path.join(lib_root('模板库'), '模块库')
    os.makedirs(d, exist_ok=True)
    return d


def module_sets():
    out, root = [], module_root()
    for n in sorted(os.listdir(root)):
        if hidden(n) or not os.path.isfile(os.path.join(root, n, '_模块.json')):
            continue
        try:
            info = modules.load_index(os.path.join(root, n))
        except (OSError, ValueError):
            continue
        out.append({'set': n, 'source': info.get('source', ''), 'by': info.get('by', ''), 'time': info.get('time', ''),
                    'modules': [{k: m.get(k) for k in MODULE_KEYS} for m in info['modules']]})
    return out


def module_file(set_name, file):
    if not re.match(r'^[^/\\]+\.docx$', file or '') or hidden(file) or hidden(set_name or '_'):
        raise Refuse('模块不存在', 404)
    path = os.path.join(safe_join(module_root(), set_name), file)
    if not os.path.isfile(path):
        raise Refuse('模块不存在', 404)
    return path


def ai_cfg():
    return (CONFIG or {}).get('ai') or {}


def ai_public():
    """给页面看的 AI 配置：不含密钥。"""
    return [{'name': p.get('name', ''), 'base_url': p.get('base_url', ''), 'model': p.get('model', ''), 'has_key': bool(p.get('key')), 'vision': ai.sees_images(p)}
            for p in ai_cfg().get('providers') or []]


def ocr_state():
    """扫描件文字识别现在能用什么：本机引擎的名字（没有是空）、能看图的 AI 服务的名字（没有是空）。"""
    local = next((e['label'] for e in ocr.engines() if e['ok']), '')
    seeing = ai.vision_providers(ai_cfg())
    return {'local': local, 'ai': (ai.PRESETS.get(seeing[0]['name'], {}).get('label') or seeing[0]['name']) if seeing else ''}


def ocr_ai(data, ext):
    try:
        return ai.ocr_image(ai_cfg(), data, ext)
    except ai.AIError as e:
        raise ocr.OcrError(str(e))


def run_ai(fn, *args):
    try:
        return fn(ai_cfg(), *args)
    except ai.AIError as e:
        raise Refuse(str(e))


def word_of(p):
    """项目当前的 Word 稿在硬盘上的位置。"""
    v = p.get('vi')
    if not v or not v.get('path'):
        raise Refuse('这个项目还没有 Word 稿，请先上传或从模块库拼装')
    path = safe_join(lib_root(v.get('lib', '项目库')), v['path'])
    if not os.path.isfile(path):
        raise Refuse('Word 稿文件找不到了：' + v['path'], 404)
    return path


def store_project_file(pid, kind, tmp, name):
    folder = os.path.join(lib_root('项目库'), pid, kind)
    os.makedirs(folder, exist_ok=True)
    dst = free_path(folder, time.strftime('%m%d-%H%M%S_') + name)
    shutil.move(tmp, dst)
    return {'name': name, 'hash': sha256(dst), 'lib': '项目库', 'path': os.path.relpath(dst, lib_root('项目库')).replace(os.sep, '/')}


def mask_reads(view, who):
    """读标要各读各的：自己还没登记读标结果的人，看不到别人读到了什么，只看得到谁登记了、登记了几项。"""
    reads = view.get('reads')
    if reads is None:
        return view
    mine = who in reads
    view['reads'] = {k: {'time': v['time'], 'count': len(v['items']), 'items': v['items'] if mine else []} for k, v in reads.items()}
    view['read_mine'] = mine
    if not mine:
        view['read_table'], view['read_dropped'] = [], {}
    return view


def commit(pid, seq, who, action, args, make_file=None):
    """读项目 → 核对版本 → 执行规则 → 写回。别人先改过就拒绝，请对方刷新。"""
    with LOCK:
        p = load_project(pid)
        if str(p['seq']) != str(seq):
            raise Refuse('这个项目刚被别人改过，页面已自动刷新，请确认后重试。', 409)
        file = make_file() if make_file else None
        rules.apply(p, who, action, args, file)
        p['seq'] += 1
        save_json(project_path(pid), p)
        return mask_reads(rules.view(p), who)


# ---------- 初始设置 ----------

def setup(body):
    dirs = {}
    for lib in LIBS:   # 先全部核对一遍，再动手建文件夹
        raw = (body.get('dirs', {}).get(lib) or '').strip().strip('"')
        if not raw:
            raise Refuse('请填写%s的位置' % lib)
        dirs[lib] = os.path.abspath(os.path.expanduser(raw))
    for x in LIBS:
        for y in LIBS:
            if x != y and os.path.commonpath([dirs[x], dirs[y]]) == dirs[x] if os.path.splitdrive(dirs[x])[0] == os.path.splitdrive(dirs[y])[0] else False:
                raise Refuse('四个库必须是四个互不包含的文件夹（%s 和 %s 重叠了）' % (x, y))
    for lib, path in dirs.items():
        try:
            os.makedirs(path, exist_ok=True)
            for sub in SUBDIRS[lib]:
                os.makedirs(os.path.join(path, sub), exist_ok=True)
            probe = os.path.join(path, '_写入测试.tmp')
            open(probe, 'w').close()
            os.remove(probe)
        except OSError as e:
            raise Refuse('%s的位置无法使用（%s）：%s' % (lib, path, e.strerror or e))
    cfg = {'dirs': dirs, 'company': (body.get('company') or '').strip() or vi.load_vi()['company'],
           'edit_key': (body.get('edit_key') or '').strip(), 'port': (CONFIG or {}).get('port', 8765),
           'login': login_cfg()}
    template = os.path.join(dirs['模板库'], '标书模板', '新版VI标准模板.docx')
    if not os.path.exists(template):
        vi.make_template(template, {'company': cfg['company']})
    cover = os.path.join(dirs['图片库'], 'VI素材', '封面底图.png')
    if not os.path.exists(cover):
        shutil.copyfile(os.path.join(vi.VI_DIR, '封面底图.png'), cover)
    save_json(CONFIG_PATH, cfg)
    load_config()


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'BidAssistant/0.2'

    def log_message(self, fmt, *a):
        pass

    # -- 应答 --
    def send_json(self, data, code=200, cookie=None):
        raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        if cookie is not None:
            self.send_header('Set-Cookie', 'bid_session=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d' % (
                cookie, auth.SESSION_DAYS * 86400 if cookie else 0))
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def send_path(self, path, download=False):
        if not os.path.isfile(path):
            raise Refuse('文件不存在', 404)
        ctype = mimetypes.guess_type(path)[0] or 'application/octet-stream'
        inline = ctype.startswith('image/') or ctype == 'application/pdf'
        self.send_response(200)
        self.send_header('Content-Type', ctype if inline else 'application/octet-stream')
        self.send_header('Content-Length', str(os.path.getsize(path)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'")
        self.send_header('Content-Disposition', "%s; filename*=UTF-8''%s" % (
            'inline' if inline and not download else 'attachment', quote(os.path.basename(path))))
        self.end_headers()
        with open(path, 'rb') as f:
            shutil.copyfileobj(f, self.wfile, 1 << 20)

    # -- 请求 --
    def token(self):
        m = re.search(r'(?:^|;\s*)bid_session=([\w\-]+)', self.headers.get('Cookie', ''))
        return m.group(1) if m else ''

    def me(self):
        return get_auth().person(self.token()) if login_on() else None

    def who(self):
        if login_on():   # 开启登录后，姓名只认登录的人，页面上填的不算
            p = self.me()
            return p['name'] if p else ''
        return unquote(self.headers.get('X-User', '')).strip()[:30]

    def host_only(self):
        if not self.is_host():
            raise Refuse('这项设置只能在主机上操作（在主机的浏览器里打开 http://127.0.0.1 这个地址）。', 403)

    def is_host(self):
        return self.client_address[0] in ('127.0.0.1', '::1', '::ffff:127.0.0.1')

    def may_edit(self):
        if login_on():
            if not self.who():
                raise Refuse('请先用手机号登录（页面右上角）', 401)
            return
        if not self.who():
            raise Refuse('请先在页面右上角填写你的姓名', 401)
        key = (CONFIG or {}).get('edit_key')
        if key and unquote(self.headers.get('X-Key', '')) != key:
            raise Refuse('编辑口令不正确。只查看不需要口令；要修改请在右上角输入编辑口令。', 403)

    def body_json(self):
        n = int(self.headers.get('Content-Length') or 0)
        if n > 1 << 20:
            raise Refuse('请求过大')
        self._consumed = True
        try:
            return json.loads(self.rfile.read(n).decode('utf-8') or '{}')
        except ValueError:
            raise Refuse('请求格式错误')

    def body_to_temp(self):
        """把上传内容写到项目库下的临时文件，返回路径。"""
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0:
            raise Refuse('没有收到文件内容')
        if n > MAX_UPLOAD:
            self.close_connection = True
            raise Refuse('文件超过 2 GB，请直接复制到共享文件夹')
        folder = os.path.join(lib_root('项目库'), '_临时')
        os.makedirs(folder, exist_ok=True)
        tmp = os.path.join(folder, uuid.uuid4().hex + '.tmp')
        self._consumed = True
        with open(tmp, 'wb') as f:
            while n:
                chunk = self.rfile.read(min(n, 1 << 20))
                if not chunk:
                    raise Refuse('上传中断')
                f.write(chunk)
                n -= len(chunk)
        return tmp

    def source_file(self, q, need_ext=None):
        """本次请求用到的文件：要么是上传的，要么是从某个库里选的。返回 (路径, 文件名, 是否临时, 库内位置)。"""
        if q.get('lib'):
            path = safe_join(lib_root(q['lib']), q.get('path'))
            if not os.path.isfile(path):
                raise Refuse('文件不存在', 404)
            name, temp, ref = os.path.basename(path), False, (q['lib'], q.get('path').replace('\\', '/').strip('/'))
        else:
            name = safe_name(q.get('name'))
            path, temp, ref = self.body_to_temp(), True, None
        if need_ext and not name.lower().endswith(need_ext):
            if temp:
                os.remove(path)
            raise Refuse('请选择 %s 文件' % need_ext)
        return path, name, temp, ref

    def handle_one(self, method):
        self._consumed = False
        try:
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            getattr(self, method)(u.path, q)
            self.drain()      # 有的操作不需要请求体，但页面可能带了：读掉，免得下一个请求错位
        except Refuse as e:
            self.fail(str(e), e.code)
        except rules.RuleError as e:
            self.fail(str(e), 422)
        except auth.AuthError as e:
            self.fail(str(e), 400)
        except ValueError as e:
            self.fail(str(e), 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # 不把内部细节暴露给页面，但写到主机窗口方便排查
            sys.stderr.write('内部错误 %s %s: %r\n' % (method, self.path, e))
            self.fail('服务内部错误，请把主机窗口里的提示发给开发人员。', 500)

    def drain(self):
        n = int(self.headers.get('Content-Length') or 0)
        if n and not self._consumed:
            self._consumed = True
            if n > 512 * 1024 ** 2:
                self.close_connection = True
            else:
                while n:
                    chunk = self.rfile.read(min(n, 1 << 20))
                    if not chunk:
                        break
                    n -= len(chunk)

    def fail(self, message, code):
        self.drain()          # 出错时请求体可能还没读完，读掉再应答，避免连接错位
        try:
            self.send_json({'error': message}, code)
        except OSError:
            pass

    def do_GET(self):
        self.handle_one('get')

    def do_POST(self):
        self.handle_one('post')

    # -- 读 --
    def get(self, path, q):
        if path in ('/', '/index.html'):
            with open(os.path.join(ROOT, '网页', 'index.html'), 'rb') as f:
                raw = f.read()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(raw)
        elif path == '/api/state':
            if CONFIG and CONFIG.get('broken'):   # 盘或 NAS 重新连上后自动恢复
                load_config()
            port = self.server.server_address[1]
            c = CONFIG or {}
            self.send_json({'configured': configured(), 'broken': bool(c.get('broken')), 'is_host': self.is_host(),
                            'dirs': c.get('dirs') or {k: os.path.join(default_base(), k) for k in LIBS},
                            'company': c.get('company') or vi.load_vi()['company'], 'need_key': bool(c.get('edit_key')),
                            'lan': lan_addresses(port), 'host': socket.gethostname(), 'subdirs': SUBDIRS,
                            'today': time.strftime('%Y-%m-%d'), 'version': '0.11', 'login': self.login_state(),
                            'ai': [p['name'] for p in ai.providers(ai_cfg())], 'ai_modes': list(ai.MODES), 'ocr': ocr_state(),
                            'lib_info': lib_info(), 'drives': drives() if self.is_host() else []})
        elif path == '/api/login/admin':
            self.host_only()
            a, sms = get_auth(), dict(login_cfg().get('sms') or {})
            sms['has_secret'] = bool(sms.pop('access_key_secret', ''))
            self.send_json({'on': login_on(), 'sms': sms, 'pending': a.pending(),
                            'roster': [{'phone': k, 'name': v['name']} for k, v in sorted(a.roster().items(), key=lambda x: x[1]['name'])]})
        elif path == '/api/vi':
            self.send_json(vi.load_vi())
        elif path == '/api/ai/config':
            self.host_only()
            self.send_json({'providers': ai_public(), 'presets': ai.PRESETS, 'modes': list(ai.MODES)})
        elif path == '/api/ocr/status':
            self.host_only()
            st = get_index().status()['libs'] if configured() else {}
            self.send_json({'engines': [{k: e[k] for k in ('id', 'label', 'ok', 'detail')} for e in ocr.engines(q.get('refresh') == '1')], 'ai': ocr_state()['ai'],
                            'waiting': sum(v['等待识别'] for v in st.values()), 'done': sum(v['识别可搜'] for v in st.values()),
                            'libs': list(search.OCR_LIBS), 'pdf_pages': search.OCR_PDF_PAGES})
        elif login_on() and not self.me():   # 开启登录后，查看也要先登录，主机也一样；主机不登录只能进设置
            raise Refuse('请先用手机号登录后再查看', 401)
        elif path == '/api/search':
            self.send_json({'results': get_index().search((q.get('q') or '').strip(), q.get('lib') or None), 'status': get_index().status()})
        elif path == '/api/search/status':
            self.send_json(get_index().status())
        elif path == '/api/customers':
            self.send_json({'list': load_customers(), 'from_projects': project_customers()})
        elif path == '/api/expiring':
            self.send_json(expiring())
        elif path == '/api/list':
            self.send_json(list_lib(q.get('lib'), q.get('path'), (q.get('q') or '').strip()))
        elif path == '/api/file':
            self.send_path(safe_join(lib_root(q.get('lib')), q.get('path')), q.get('dl') == '1')
        elif path == '/api/projects':
            self.send_json(list_projects())
        elif path == '/api/modules':
            self.send_json({'sets': module_sets(), 'modes': list(ai.MODES)})
        elif path == '/api/module':
            ps = modules.module_paragraphs(module_file(q.get('set'), q.get('file')), q.get('q', ''))
            self.send_json({'paragraphs': ps[:400], 'more': max(0, len(ps) - 400)})
        elif path == '/api/project/handover':
            p = load_project(q.get('id'))
            folder = os.path.join(lib_root('项目库'), '_临时', uuid.uuid4().hex[:12])      # 单独的临时文件夹：下载的文件名干净，几个人同时导也不冲突
            os.makedirs(folder)
            try:
                out = os.path.join(folder, '交接清单_%s.docx' % re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', '_', p['title'])[:40])
                handover.build(p, out, (CONFIG or {}).get('company') or '')
                self.send_path(out, True)
            finally:
                shutil.rmtree(folder, ignore_errors=True)
        elif path == '/api/project/paras':
            if len((q.get('q') or '').strip()) < 2:
                raise Refuse('请输入至少两个字来找段落')
            ps = modules.module_paragraphs(word_of(load_project(q.get('id'))), q.get('q'), 61)
            self.send_json({'paragraphs': ps[:60], 'more': len(ps) > 60})
        elif path == '/api/project':
            self.send_json(dict(mask_reads(rules.view(load_project(q.get('id'))), self.who()), id=q.get('id')))
        else:
            raise Refuse('没有这个地址', 404)

    # -- 写 --
    def post(self, path, q):
        if path == '/api/setup':
            if not self.is_host():
                raise Refuse('库的位置只能在主机上设置（在主机的浏览器里打开 http://127.0.0.1 这个地址）。', 403)
            setup(self.body_json())
            return self.send_json({'ok': True})
        if path.startswith('/api/login/') or path == '/api/logout':
            return self.login_post(path)
        if path in ('/api/ai/config', '/api/ai/test'):
            return self.ai_admin(path)
        if path == '/api/ocr/test':             # 用程序自带的一张测试图片试一次
            self.host_only()
            engine = self.body_json().get('engine')
            if engine not in ocr.LABELS:
                raise Refuse('没有这种识别方式')
            return self.send_json(ocr.self_test(engine, ocr_ai))
        self.may_edit()
        who = self.who()
        if path == '/api/mkdir':
            lib = q.get('lib')
            if lib == '项目库':
                raise Refuse('项目库由程序管理')
            folder = os.path.join(safe_join(lib_root(lib), q.get('path')), safe_name(q.get('name')))
            os.makedirs(folder, exist_ok=True)
            self.send_json({'ok': True})
        elif path == '/api/upload':
            lib = q.get('lib')
            if lib == '项目库':
                raise Refuse('项目库由程序管理')
            folder = safe_join(lib_root(lib), q.get('path'))
            name = safe_name(q.get('name'))
            if not os.path.isdir(folder):
                raise Refuse('文件夹不存在', 404)
            tmp = self.body_to_temp()
            dst = free_path(folder, name)
            shutil.move(tmp, dst)
            rel = os.path.relpath(dst, lib_root(lib)).replace(os.sep, '/')
            self.save_meta(lib, rel, {'expires': q.get('expires', ''), 'note': q.get('note', ''), 'by': who})
            get_index().refresh(force=True)
            self.send_json({'ok': True, 'path': rel, 'name': os.path.basename(dst)})
        elif path == '/api/meta':
            lib, rel = q.get('lib'), (q.get('path') or '').replace('\\', '/').strip('/')
            if lib == '项目库' or not os.path.exists(safe_join(lib_root(lib), rel)):
                raise Refuse('文件不存在', 404)
            b = self.body_json()
            if not isinstance(b.get('expires'), str) or not isinstance(b.get('note', ''), str):
                raise Refuse('请填写有效期（没有就留空）和备注')        # 缺项的请求不能把已登记的有效期清掉
            if b.get('expires') and not re.match(r'^\d{4}-\d{2}-\d{2}$', b['expires']):
                raise Refuse('有效期格式应为 2027-06-30')
            self.save_meta(lib, rel, {'expires': b.get('expires', ''), 'note': (b.get('note') or '')[:200], 'by': who})
            get_index().refresh(force=True)
            self.send_json({'ok': True})
        elif path == '/api/ledger/preview':
            lib = q.get('lib')
            if lib not in ('资料库', '模板库'):
                raise Refuse('只有资料库和模板库登记有效期')
            name = safe_name(q.get('name'))
            if not name.lower().endswith(('.xlsx', '.csv')):
                raise Refuse('请选择 Excel（.xlsx）或 CSV 文件；老的 .xls 请先另存为 .xlsx。')
            tmp = self.body_to_temp()
            try:
                r = ledger.preview(tmp, name, lib_files(lib), load_meta(lib))
            except ledger.LedgerError as e:
                raise Refuse(str(e))
            finally:
                os.remove(tmp)
            self.send_json(r)
        elif path == '/api/ledger/apply':
            lib, root, done = q.get('lib'), lib_root(q.get('lib')), 0
            if lib not in ('资料库', '模板库'):
                raise Refuse('只有资料库和模板库登记有效期')
            items = self.body_json().get('items') or []
            for it in items:
                rel = str(it.get('path') or '').replace('\\', '/').strip('/')
                if not os.path.isfile(safe_join(root, rel)):
                    raise Refuse('文件不存在：%s' % rel, 404)
                if it.get('expires') and not re.match(r'^\d{4}-\d{2}-\d{2}$', str(it['expires'])):
                    raise Refuse('有效期格式应为 2027-06-30：%s' % rel)
            with LOCK:      # 全部核对过再一次写入，不会只导进去一半
                meta = load_meta(lib)
                for it in items:
                    rel = str(it['path']).replace('\\', '/').strip('/')
                    old = meta.get(rel, {})
                    meta[rel] = {'expires': it.get('expires') or '', 'note': (str(it.get('note') or '') or old.get('note', ''))[:200],
                                 'by': who, 'time': rules.now(), 'from': '台账导入'}
                    done += 1
                save_json(meta_path(lib), meta)
            get_index().refresh(force=True)
            self.send_json({'ok': True, 'count': done})
        elif path == '/api/search/rebuild':
            added, _ = get_index().rebuild()
            self.send_json(dict(get_index().status(), added=added))
        elif path == '/api/project/new':
            b = self.body_json()
            title, deadline = rules.need(b.get('title'), '项目及标段名称'), rules.need(b.get('deadline'), '递交截止日期')
            customer = rules.need(b.get('customer'), '招标方（客户）名称')[:200]
            if not re.match(r'^\d{4}-\d{2}-\d{2}$', deadline):
                raise Refuse('递交截止日期格式应为 2026-12-31')
            pid = uuid.uuid4().hex[:12]
            with LOCK:
                save_json(project_path(pid), rules.new_project(title, deadline, who, customer))
            self.send_json({'id': pid})
        elif path == '/api/project/act':
            self.act(q, who)
        elif path == '/api/customers':
            names = sorted(set(content.split_names(self.body_json().get('names') or '')))[:2000]
            with LOCK:
                save_json(customers_path(), names)
            self.send_json({'ok': True, 'count': len(names)})
        elif path == '/api/vi/check':
            src, name, temp, _ = self.source_file(q, '.docx')
            try:
                self.send_json(dict(vi.check(src), name=name, content=content_check(src, q.get('customer', ''))))
            finally:
                if temp:
                    os.remove(src)
        elif path == '/api/vi/unify':
            self.unify(q, who)
        elif path == '/api/ai/polish':
            b = self.body_json()
            self.send_json(run_ai(ai.polish, b.get('text'), b.get('mode') or '润色', b.get('note') or ''))
        elif path == '/api/ai/read_tender':
            self.read_tender(q)
        elif path == '/api/modules/split':
            self.split_modules(q, who)
        elif path == '/api/module/rewrite':
            b = self.body_json()
            f = module_file(b.get('set'), b.get('file'))
            new = rules.need(b.get('new'), '改后的文字')
            try:
                modules.rewrite_paragraph(f, int(b.get('i', -1)), b.get('old') or '', new)
            except ValueError as e:
                raise Refuse(str(e), 409)
            with LOCK:      # 模块是公共的，谁改了什么要留底
                log_path = os.path.join(os.path.dirname(f), '_修改记录.json')
                try:
                    with open(log_path, encoding='utf-8') as fh:
                        log = json.load(fh)
                except (OSError, ValueError):
                    log = []
                log.append({'time': rules.now(), 'who': who, 'file': b.get('file'), 'old': b.get('old'), 'new': new, 'ai': b.get('ai') or ''})
                save_json(log_path, log)
            get_index().refresh(force=True)
            self.send_json({'ok': True})
        elif path == '/api/project/assemble':
            self.assemble(q, who)
        elif path == '/api/project/rewrite':
            self.rewrite_word(q, who)
        elif path == '/api/project/ai_commitments':
            text = modules.full_text(word_of(load_project(q.get('id'))))
            self.send_json(run_ai(ai.find_commitments, text))
        elif path == '/api/project/ai_check':
            pid = q.get('id')
            p = load_project(pid)
            src, h = word_of(p), p['vi']['hash']
            r = run_ai(ai.consistency, modules.full_text(src))      # 可能要几分钟；期间不锁项目，提交时核对还是不是同一稿
            seq = load_project(pid)['seq']
            view = commit(pid, seq, who, 'set_ai_check', {'hash': h, 'items': r['items'], 'model': '%s %s' % (r['provider'], r['model'])})
            self.send_json({'project': dict(view, id=pid), 'found': len(r['items']), 'dropped': r['dropped'], 'seconds': r['seconds'], 'chars': r['chars']})
        else:
            raise Refuse('没有这个地址', 404)

    def ai_admin(self, path):
        self.host_only()
        if path == '/api/ai/test':
            return self.send_json({'results': ai.test(ai_cfg())})
        old = {p.get('name'): p for p in ai_cfg().get('providers') or []}
        out = []
        for p in (self.body_json().get('providers') or [])[:6]:
            name, url, model = (p.get('name') or '').strip()[:30], (p.get('base_url') or '').strip().rstrip('/'), (p.get('model') or '').strip()[:80]
            if not name or not url and not model:
                continue
            if not re.match(r'^https?://[^\s/]+', url) or not model:
                raise Refuse('“%s”要填齐地址（http:// 或 https:// 开头）和模型名称' % name)
            key = (p.get('key') or '').strip() or old.get(name, {}).get('key', '')
            if not key and name != 'local':
                raise Refuse('“%s”还没有填密钥' % name)
            out.append({'name': name, 'base_url': url, 'model': model, 'key': key, 'vision': bool(p.get('vision'))})
        cfg = dict(CONFIG)
        cfg['ai'] = {'providers': out}
        with LOCK:
            save_json(CONFIG_PATH, cfg)
            load_config()
        self.send_json({'ok': True, 'providers': ai_public()})

    def read_tender(self, q):
        """读招标文件，列出要交的材料（候选，人来勾选）。Word、PDF、文本文件直接读；扫描的 PDF 和图片先做文字识别。
        文字识别用本机的引擎；本机没有、又配了能看图的 AI 时，先问人同不同意把图片发出去（q['ocr']：'ai' 同意，'skip' 不发）。"""
        note = ''
        if q.get('paste') == '1':
            text = self.body_json().get('text') or ''
        else:
            src, name, temp, _ = self.source_file(q)
            ext = os.path.splitext(name)[1].lower()
            if temp:                 # 临时文件没有扩展名，读文字要靠扩展名认类型
                os.rename(src, src + ext)
                src += ext
            try:
                state, how = ocr_state(), q.get('ocr')
                engine = ocr.local_engine() or ('ai' if state['ai'] and how == 'ai' else None)
                can_ask = not engine and state['ai'] and how != 'skip'
                nothing = '主机上没有可用的文字识别引擎（管理员可以在主机的“设置”页看“扫描件文字识别”）。也可以把文字贴到文本框里。'
                if ext == '.pdf':
                    try:
                        r = pdftext.extract(src, ocr=(lambda pages: ocr.recognize_pages(pages, engine, ocr_ai)) if engine else None, ocr_pages=60 if engine == 'ai' else 400)
                    except pdftext.PdfError as e:
                        raise Refuse(str(e))
                    if r['scanned'] and can_ask:
                        return self.send_json({'ask_ocr': {'pages': len(r['scanned']), 'provider': state['ai'], 'rest': len(r['text'].strip())}})
                    text, note = r['text'], pdftext.summary(r)
                    if len(text.strip()) < 50:
                        raise Refuse(('这份 PDF 是扫描件（每页是一张图片，没有文字层），' + ('文字识别没有认出像样的文字。请换一份清楚的，或把文字贴到文本框里。' if engine else nothing))
                                     if r['scanned'] or r['ocr'] else '这份 PDF 里没有读出文字。请把文字复制出来贴到文本框里。')
                elif ext in ocr.IMAGE_EXT:
                    if not engine:
                        if can_ask:
                            return self.send_json({'ask_ocr': {'pages': 1, 'provider': state['ai'], 'rest': 0}})
                        raise Refuse('这是一张图片，' + nothing)
                    try:
                        text = ocr.recognize_image(src, engine, ocr_ai)
                    except ocr.OcrError as e:
                        raise Refuse(str(e))
                    note = '这是图片，文字是识别出来的，可能有错字，请对照原件'
                    if len(text.strip()) < 50:
                        raise Refuse('这张图片里没有认出像样的文字。请换一张清楚的，或把文字贴到文本框里。')
                else:
                    text, kind = search.extract(src) if ext in ('.docx', '.txt', '.md') else ('', '')
                    if kind != '正文可搜':
                        raise Refuse('这个文件读不出文字。支持 Word（.docx）、PDF、图片和文本文件；老的 .doc 请先另存为 .docx。')
            finally:
                if temp:
                    os.remove(src)
        if len(text.strip()) < 50:
            raise Refuse('招标文件的文字太少，读不出要求')
        self.send_json(dict(run_ai(ai.read_tender, text), chars=len(text), note=note))

    def split_modules(self, q, who):
        src, name, temp, _ = self.source_file(q, '.docx')
        try:
            set_name = safe_name((q.get('set') or '').strip() or os.path.splitext(name)[0])
            folder = os.path.join(module_root(), set_name)
            if os.path.exists(folder):
                if q.get('replace') != '1':
                    raise Refuse('模块库里已经有“%s”。换个名字，或者勾选“替换原有的”。' % set_name, 409)
                shutil.move(folder, os.path.join(module_root(), '_旧_%s_%s' % (time.strftime('%m%d-%H%M%S'), set_name)))   # 旧的不删，改名藏起来
            try:
                info = modules.split(src, folder, set_name, {'company': CONFIG.get('company')})
            except (ValueError, KeyError) as e:
                shutil.rmtree(folder, ignore_errors=True)
                raise Refuse(str(e) if isinstance(e, ValueError) else vi.NOT_DOCX)
            info.update(by=who, time=rules.now())
            save_json(os.path.join(folder, '_模块.json'), info)
            get_index().refresh(force=True)
            ms = info['modules']
            self.send_json({'set': set_name, 'count': len(ms), 'images': sum(m['images'] for m in ms), 'tables': sum(m['tables'] for m in ms),
                            'chars': sum(m['chars'] for m in ms), 'content_unchanged': info['unify'].get('content_unchanged')})
        finally:
            if temp and os.path.exists(src):
                os.remove(src)

    def register_word(self, pid, seq, who, dst, report):
        """一份新的 Word 稿进项目：做完内容检查，连同 VI 检查结果一起登记。上传统一、拼装、改段落都走这里。"""
        rel = os.path.relpath(dst, lib_root('项目库')).replace(os.sep, '/')
        report.update(name=os.path.basename(dst), lib='项目库', path=rel)
        report['content'] = content_check(dst, load_project(pid).get('customer', '') if pid else '', pid)
        f = {'name': os.path.basename(dst), 'hash': sha256(dst), 'lib': '项目库', 'path': rel}
        report['project'] = dict(commit(pid, seq, who, 'set_vi', {'total': report['check']['total'], 'content': report['content']}, lambda: f), id=pid)
        return report

    def check_seq(self, pid, seq):
        project_path(pid)
        p = load_project(pid)
        if str(p['seq']) != str(seq):
            raise Refuse('这个项目刚被别人改过，页面已自动刷新，请确认后重试。', 409)
        return p

    def assemble(self, q, who):
        pid, b = q.get('id'), self.body_json()
        p = self.check_seq(pid, q.get('seq'))
        files = [module_file(m.get('set'), m.get('file')) for m in (b.get('modules') or [])[:2000] if isinstance(m, dict)]
        if not files:
            raise Refuse('请至少选择一个模块')
        rename = {str(a).strip(): str(c).strip() for a, c in (b.get('rename') or [])[:50] if str(a).strip() and str(c).strip()}
        meta = {k: str(b.get(k) or '') for k in ('project', 'doc_name', 'part', 'copy', 'project_no', 'subtitle', 'party', 'date')}
        meta.update(company=CONFIG.get('company'), cover='add', project=meta['project'] or p['title'])
        folder = os.path.join(lib_root('项目库'), pid, 'VI统一')
        os.makedirs(folder, exist_ok=True)
        dst = free_path(folder, time.strftime('%m%d-%H%M%S_') + re.sub(r'[<>:"/\\|?*\s]+', '_', p['title'])[:40] + '_拼装.docx')
        try:
            report = modules.assemble(files, dst, meta, rename)
        except (ValueError, KeyError) as e:
            raise Refuse(str(e) if isinstance(e, ValueError) else '有模块文件损坏，无法拼装')
        self.send_json(self.register_word(pid, q.get('seq'), who, dst, report))

    def rewrite_word(self, q, who):
        """改项目 Word 稿里的一段文字：另存一份新稿再改，旧稿留着；新稿重新过一遍全部检查。"""
        pid, b = q.get('id'), self.body_json()
        p = self.check_seq(pid, q.get('seq'))
        src = word_of(p)
        new = rules.need(b.get('new'), '改后的文字')
        stem = re.sub(r'^\d{4}-\d{6}_|（\d+）$', '', os.path.splitext(os.path.basename(src))[0])
        dst = free_path(os.path.join(lib_root('项目库'), pid, 'VI统一'), time.strftime('%m%d-%H%M%S_') + stem + '.docx')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        try:
            modules.rewrite_paragraph(dst, int(b.get('i', -1)), b.get('old') or '', new)
        except ValueError as e:
            os.remove(dst)
            raise Refuse(str(e), 409)
        backup = os.path.join(os.path.dirname(dst), '_改前备份_' + os.path.basename(dst))
        if os.path.exists(backup):      # 旧稿本身就是备份，不用再留一份
            os.remove(backup)
        self.send_json(self.register_word(pid, q.get('seq'), who, dst, {'check': vi.check(dst)}))

    def login_state(self):
        if not configured():
            return {'on': False, 'me': None}
        me = self.me()
        return {'on': login_on(), 'provider': (login_cfg().get('sms') or {}).get('provider', 'host'),
                'me': {'name': me['name'], 'phone': auth.mask(me['phone'])} if me else None}

    def login_post(self, path):
        b, a = self.body_json(), get_auth()
        if path == '/api/login/code':
            if not login_on():
                raise Refuse('尚未开启登录')
            how = a.send_code(b.get('phone'))
            if how == 'host':
                sys.stdout.write('验证码（请告知本人）：%s  %s\n' % (b.get('phone'), a.pending() and next(
                    (x['code'] for x in a.pending() if x['phone'] == (b.get('phone') or '').strip()), '')))
                sys.stdout.flush()
            return self.send_json({'ok': True, 'provider': how})
        if path == '/api/login/verify':
            if not login_on():
                raise Refuse('尚未开启登录')
            token = a.verify(b.get('phone'), b.get('code'))
            return self.send_json({'ok': True, 'me': a.person(token)['name']}, cookie=token)
        if path == '/api/logout':
            a.logout(self.token())
            return self.send_json({'ok': True}, cookie='')
        self.host_only()
        if path == '/api/login/person':
            a.add_person(b.get('phone'), b.get('name'))
        elif path == '/api/login/remove':
            a.remove_person(b.get('phone'))
        elif path == '/api/login/config':
            cfg = dict(CONFIG)
            old = login_cfg().get('sms') or {}
            sms = {'provider': 'aliyun' if b.get('provider') == 'aliyun' else 'host'}
            if sms['provider'] == 'aliyun':
                for k in ('access_key_id', 'sign_name', 'template_code'):
                    sms[k] = (b.get(k) or '').strip()
                sms['access_key_secret'] = (b.get('access_key_secret') or '').strip() or old.get('access_key_secret', '')
                if not all(sms.values()):
                    raise Refuse('用阿里云短信需要填齐 AccessKey ID、AccessKey Secret、短信签名和模板编号')
            if b.get('on') and not a.roster():
                raise Refuse('请先在人员名单里至少加一个人，再开启登录')
            cfg['login'] = {'on': bool(b.get('on')), 'sms': sms}
            with LOCK:
                save_json(CONFIG_PATH, cfg)
                load_config()
        else:
            raise Refuse('没有这个地址', 404)
        self.send_json({'ok': True})

    def save_meta(self, lib, rel, data):
        with LOCK:
            meta = load_meta(lib)
            data['time'] = rules.now()
            meta[rel] = data
            save_json(meta_path(lib), meta)

    def act(self, q, who):
        pid, action = q.get('id'), q.get('action')
        project_path(pid)
        kinds = {'set_evidence': '凭据', 'set_draft': '合卷PDF', 'seal': '签毕件', 'receipt': '回执'}
        if action == 'submit_read':     # 读标结果是多行文字，放在请求体里
            q = dict(q, text=self.body_json().get('text', ''))
        if action not in kinds:
            return self.send_json(dict(commit(pid, q.get('seq'), who, action, q), id=pid))
        src, name, temp, ref = self.source_file(q, '.pdf' if action in ('set_draft', 'seal') else None)
        if action in ('set_draft', 'seal'):
            with open(src, 'rb') as f:
                if b'%PDF-' not in f.read(1024):
                    if temp:
                        os.remove(src)
                    raise Refuse('这不是有效的 PDF 文件')

        def make_file():
            if ref:  # 从库里选的：不复制，记下位置和摘要；有效期默认取台账里的
                if not q.get('expires'):
                    q['expires'] = load_meta(ref[0]).get(ref[1], {}).get('expires', '')
                return {'name': name, 'hash': sha256(src), 'lib': ref[0], 'path': ref[1]}
            return store_project_file(pid, kinds[action], src, name)
        try:
            self.send_json(dict(commit(pid, q.get('seq'), who, action, q, make_file), id=pid))
        finally:
            if temp and os.path.exists(src):
                os.remove(src)

    def unify(self, q, who):
        src, name, temp, _ = self.source_file(q, '.docx')
        pid = q.get('id')
        try:
            if pid:
                project_path(pid)
                if str(load_project(pid)['seq']) != str(q.get('seq')):
                    raise Refuse('这个项目刚被别人改过，页面已自动刷新，请确认后重试。', 409)
            folder = os.path.join(lib_root('项目库'), pid or '_格式统一', 'VI统一' if pid else time.strftime('%Y-%m'))
            os.makedirs(folder, exist_ok=True)
            stem = os.path.splitext(name)[0]
            only_check = q.get('mode') == 'check'
            dst = free_path(folder, time.strftime('%m%d-%H%M%S_') + (name if only_check else stem + '_新版VI.docx'))
            if only_check:
                shutil.copyfile(src, dst)
                report = {'check': vi.check(dst)}
            else:
                meta = {k: q.get(k, '') for k in ('project', 'doc_name', 'part', 'copy', 'cover', 'project_no', 'subtitle', 'party', 'date', 'auto_chapter')}
                meta['company'] = q.get('company') or CONFIG.get('company')
                report = vi.unify(src, dst, meta)
            if pid:
                self.register_word(pid, q.get('seq'), who, dst, report)
            else:
                report.update(name=os.path.basename(dst), lib='项目库', path=os.path.relpath(dst, lib_root('项目库')).replace(os.sep, '/'))
                report['content'] = content_check(dst, q.get('customer', ''))
            self.send_json(report)
        finally:
            if temp and os.path.exists(src):
                os.remove(src)


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """浏览器关页面、刷新时会掐断连接，这不是故障：不往窗口里打印一大段英文报错。别的错误照常打印。"""
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def main():
    ap = argparse.ArgumentParser(description='投标助手局域网服务')
    ap.add_argument('--port', type=int)
    ap.add_argument('--config', help='配置文件位置，默认是程序目录下的 配置.json')
    ap.add_argument('--local-only', action='store_true', help='只允许本机访问，不向局域网开放')
    ap.add_argument('--no-browser', action='store_true', help='启动后不自动打开浏览器')
    a = ap.parse_args()
    global CONFIG_PATH
    if a.config:
        CONFIG_PATH = os.path.abspath(a.config)
    load_config()
    port = a.port or (CONFIG or {}).get('port') or 8765
    try:
        server = QuietServer(('127.0.0.1' if a.local_only else '0.0.0.0', port), Handler)
    except OSError:
        sys.exit('端口 %d 已被占用：投标助手可能已经在运行（直接用浏览器打开 http://127.0.0.1:%d 即可），\n或用 --port 换一个端口。' % (port, port))
    server.daemon_threads = True
    threading.Thread(target=ocr.engines, daemon=True).start()      # 先在后台找一遍识别引擎，第一次打开页面不用等
    print('投标助手已启动。关闭本窗口即停止服务。\n')
    print('  本机打开：      http://127.0.0.1:%d' % port)
    for url in ([] if a.local_only else lan_addresses(port)):
        print('  局域网其他电脑：%s' % url)
    if not configured():
        print('\n首次使用：请在本机浏览器打开上面的地址，按页面提示指定资料库、模板库、图片库的位置。')
    else:
        for k in LIBS:
            print('  %s：%s' % (k, CONFIG['dirs'][k]))
        get_index()   # 后台开始建立搜索索引
    sys.stdout.flush()
    if not a.no_browser:
        import webbrowser
        threading.Timer(0.8, lambda: webbrowser.open('http://127.0.0.1:%d' % port)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止。')


if __name__ == '__main__':
    main()
