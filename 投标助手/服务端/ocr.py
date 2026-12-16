# -*- coding: utf-8 -*-
"""扫描件文字识别（OCR）。

程序自己不认字，只负责三件事：把 PDF 扫描页里的图片取出来、交给识别引擎、把识别结果收拾干净。
识别引擎有三种，哪种能用用哪种：
  tesseract  开源的 Tesseract（Windows 安装包里自带，在程序文件夹的 tesseract 里；别的系统要另装，并带简体中文语言包 chi_sim）
  windows    Windows 10/11 自带的文字识别（主机是中文版 Windows 一般就有）
  ai         能看图的 AI 服务（图片会发给服务商；只在读招标文件时、由人同意后才用）
识别出来的文字可能有错字，凡是用到的地方都要告诉用户“请对照原件”。
"""
import concurrent.futures
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import zlib

IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp')
MIN_SIDE = 300            # 比这还小的图是图标、印章，不识别
MAX_IMAGES = 6            # 一页最多取几张图（有的扫描仪把一页切成几条）
TIMEOUT = 180             # 一张图最多等这么久
CJK = '㐀-鿿　-〿＀-￯'
HERE = os.path.dirname(os.path.abspath(__file__))
TEST_IMAGE = os.path.join(HERE, 'ocr_test.png')
TEST_TEXT = '投标文件文字识别测试'
LABELS = {'windows': 'Windows 自带文字识别', 'tesseract': 'Tesseract', 'ai': 'AI 看图'}
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

_lock = threading.Lock()
_found = None             # 本机引擎的检测结果，查一次记住


class OcrError(Exception):
    """识别不了；文字直接显示给用户。"""


# ---------- 把识别结果收拾干净 ----------

def clean(text):
    """去掉汉字之间多出来的空格、空行和行首行尾的空白。"""
    text = (text or '').replace('\r', '').replace('\x0c', '\n')
    text = re.sub('(?<=[%s])[ \t　]+(?=[%s])' % (CJK, CJK), '', text)
    text = re.sub('(?<=[%s])[ \t]+(?=[，。、；：？！）》”’])|(?<=[（《“‘])[ \t]+(?=[%s])' % (CJK, CJK), '', text)
    return '\n'.join(ln.strip() for ln in text.split('\n') if ln.strip())


def useful(text):
    """识别结果里有没有像样的文字（照片、空白页认出来的是零星乱码）。"""
    return len(re.findall('[%s]|[A-Za-z0-9]' % CJK, text or '')) >= 8


# ---------- 找本机的识别引擎 ----------

WINDOWS_SCRIPT = r'''
param([string]$dir)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$engine = $null
foreach ($tag in @('zh-Hans-CN', 'zh-Hans', 'zh-CN')) {
  $lang = New-Object Windows.Globalization.Language $tag
  if ([Windows.Media.Ocr.OcrEngine]::IsLanguageSupported($lang)) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang); break }
}
if ($engine -eq $null) { Write-Output 'NOLANG'; exit 3 }
if (-not $dir) { Write-Output ('OK ' + $engine.RecognizerLanguage.LanguageTag); exit 0 }
$utf8 = New-Object System.Text.UTF8Encoding $false
Get-ChildItem -LiteralPath $dir -File | Where-Object { $_.Extension -ne '.txt' -and $_.Extension -ne '.err' } | ForEach-Object {
  try {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($_.FullName)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $text = ($result.Lines | ForEach-Object { $_.Text }) -join "`n"
    [System.IO.File]::WriteAllText($_.FullName + '.txt', $text, $utf8)
    $stream.Dispose()
  } catch { [System.IO.File]::WriteAllText($_.FullName + '.err', $_.Exception.Message, $utf8) }
}
Write-Output 'DONE'
'''


def _powershell(args, timeout):
    with tempfile.TemporaryDirectory() as d:
        script = os.path.join(d, 'ocr.ps1')
        with open(script, 'w', encoding='utf-8-sig') as f:      # 带 BOM，Windows PowerShell 才按 UTF-8 读
            f.write(WINDOWS_SCRIPT)
        r = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', script] + args,
                           capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return r.returncode, r.stdout.decode('utf-8', 'replace').strip(), r.stderr.decode('utf-8', 'replace').strip()


def _probe_windows():
    if os.name != 'nt':
        return {'ok': False, 'detail': '主机不是 Windows'}
    try:
        code, out, err = _powershell([], 60)
    except (OSError, subprocess.SubprocessError) as e:
        return {'ok': False, 'detail': '调不起 PowerShell（%s）' % (str(e)[:80] or type(e).__name__)}
    if out.startswith('OK'):
        return {'ok': True, 'detail': '识别语言 ' + out[3:]}
    if 'NOLANG' in out:
        return {'ok': False, 'detail': '这台 Windows 没有装简体中文的识别语言。在“设置 → 时间和语言 → 语言”里添加“中文(简体)”并勾选“光学字符识别”'}
    return {'ok': False, 'detail': '这台 Windows 的文字识别用不了（%s）' % ((err or out)[:120] or '没有输出')}


BUNDLED = os.path.join(os.path.dirname(HERE), 'tesseract')        # 安装包自带的 Tesseract（只有 Windows 安装包里有）


def tesseract_path():
    exe = os.path.join(BUNDLED, 'tesseract.exe')
    if os.name == 'nt' and os.path.isfile(exe):
        return exe
    exe = shutil.which('tesseract')
    if exe:
        return exe
    for base in (os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)'), os.path.join(os.environ.get('LOCALAPPDATA') or '', 'Programs')):
        cand = os.path.join(base or '', 'Tesseract-OCR', 'tesseract.exe')
        if base and os.path.isfile(cand):
            return cand
    return None


def _tess_env(exe):
    env = dict(os.environ, OMP_THREAD_LIMIT='1')        # 几张图同时识别，每个进程只用一个核
    if os.path.dirname(exe) == BUNDLED:
        env['TESSDATA_PREFIX'] = os.path.join(BUNDLED, 'tessdata')       # 自带的语言包；不受主机上别的 Tesseract 设置影响
    return env


def _probe_tesseract():
    exe = tesseract_path()
    if not exe:
        return {'ok': False, 'detail': '没有安装'}
    try:
        r = subprocess.run([exe, '--list-langs'], capture_output=True, timeout=30, env=_tess_env(exe), creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        return {'ok': False, 'detail': '启动不了（%s）' % (str(e)[:80] or type(e).__name__)}
    langs = set((r.stdout + r.stderr).decode('utf-8', 'replace').split())
    if 'chi_sim' not in langs:
        return {'ok': False, 'detail': '已安装，但缺少简体中文语言包（chi_sim）'}
    return {'ok': True, 'detail': '随安装包自带，带简体中文语言包' if os.path.dirname(exe) == BUNDLED else '带简体中文语言包', 'exe': exe, 'osd': 'osd' in langs}


def engines(refresh=False):
    """本机的识别引擎：[{'id', 'label', 'ok', 'detail'}]，能用的排在前面的先用。"""
    global _found
    with _lock:
        if _found is None or refresh:       # 顺序就是优先顺序：Tesseract 在前（安装包自带、实测过），Windows 自带的做后备
            _found = [dict(_probe_tesseract(), id='tesseract'), dict(_probe_windows(), id='windows')]
        return [dict(e, label=LABELS[e['id']]) for e in _found]


def local_engine():
    """能用的本机引擎的 id；没有返回 None。"""
    return next((e['id'] for e in engines() if e['ok']), None)


# ---------- 识别图片文件 ----------

def _tesseract(path):
    e = next(x for x in engines() if x['id'] == 'tesseract')
    # 只用简体中文一种语言：同时开英文时，夹在数字中间的“年、月”会被认成字母
    cmd = [e['exe'], path, 'stdout', '-l', 'chi_sim', '--psm', '1' if e.get('osd') else '3']
    env = _tess_env(e['exe'])
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT, env=env, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return ''
    if r.returncode and not r.stdout.strip() and e.get('osd'):      # 字太少时判断不了方向会失败：不判方向再来一次
        cmd[-1] = '3'
        r = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT, env=env, creationflags=NO_WINDOW)
    return r.stdout.decode('utf-8', 'replace')


def recognize_files(paths, engine, ai_fn=None):
    """识别一批图片文件，返回和 paths 一一对应的文字（认不出的是空字符串）。"""
    if not paths:
        return []
    if engine == 'tesseract':
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(4, (os.cpu_count() or 2) - 1))) as pool:
            return [clean(t) for t in pool.map(_tesseract, paths)]
    if engine == 'windows':
        folder = os.path.dirname(paths[0])
        try:
            code, out, err = _powershell([folder], TIMEOUT + 20 * len(paths))
        except (OSError, subprocess.SubprocessError) as e:
            raise OcrError('Windows 文字识别没有跑起来（%s）' % (str(e)[:80] or type(e).__name__))
        if 'DONE' not in out:
            raise OcrError('Windows 文字识别出错（%s）' % ((err or out)[:160] or '没有输出'))
        texts = []
        for p in paths:
            try:
                with open(p + '.txt', encoding='utf-8') as f:
                    texts.append(clean(f.read()))
            except OSError:
                texts.append('')
        return texts
    if engine == 'ai':
        out = []
        for p in paths:
            with open(p, 'rb') as f:
                out.append(clean(ai_fn(f.read(), os.path.splitext(p)[1].lower())))
        return out
    raise OcrError('没有可用的文字识别引擎')


def recognize_image(path, engine=None, ai_fn=None):
    """识别一张图片文件。"""
    engine = engine or local_engine()
    if not engine:
        raise OcrError('主机上没有可用的文字识别引擎')
    with tempfile.TemporaryDirectory() as d:        # 复制到临时文件夹：名字里不带中文，识别结果也不写到库里
        tmp = os.path.join(d, 'img' + os.path.splitext(path)[1].lower())
        shutil.copyfile(path, tmp)
        return recognize_files([tmp], engine, ai_fn)[0]


def self_test(engine, ai_fn=None):
    """用自带的测试图片试一次，返回 {'ok', 'text', 'seconds'}。"""
    t = time.time()
    try:
        text = recognize_image(TEST_IMAGE, engine, ai_fn)
    except Exception as e:
        return {'ok': False, 'text': '', 'error': str(e)[:200] or type(e).__name__, 'seconds': round(time.time() - t, 1)}
    got = re.sub(r'\s', '', text)
    return {'ok': sum(c in got for c in TEST_TEXT) >= len(TEST_TEXT) - 1, 'text': text[:200], 'seconds': round(time.time() - t, 1)}


# ---------- 从 PDF 的扫描页里取出图片 ----------

def _chunk(tag, data):
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)


def _png(width, height, bits, color_type, raw, palette=None):
    row = (width * bits * {0: 1, 2: 3, 3: 1}[color_type] + 7) // 8
    if len(raw) < row * height:
        return None
    lines = b''.join(b'\x00' + raw[i * row:(i + 1) * row] for i in range(height))
    out = b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, bits, color_type, 0, 0, 0))
    if palette is not None:
        out += _chunk(b'PLTE', palette[:768])
    return out + _chunk(b'IDAT', zlib.compress(lines, 1)) + _chunk(b'IEND', b'')


def _resolve(obj):
    return obj.get_object() if hasattr(obj, 'get_object') else obj


def _components(cs):
    """颜色空间 → (每个像素几个分量, 调色板或 None)。认不出的返回 (0, None)。"""
    cs = _resolve(cs)
    if cs in ('/DeviceGray', '/G', '/CalGray'):
        return 1, None
    if cs in ('/DeviceRGB', '/RGB', '/CalRGB'):
        return 3, None
    if isinstance(cs, list) and cs:
        kind = _resolve(cs[0])
        if kind == '/ICCBased':
            n = int(_resolve(cs[1]).get('/N', 0))
            return (n, None) if n in (1, 3) else (0, None)
        if kind in ('/CalGray',):
            return 1, None
        if kind in ('/CalRGB',):
            return 3, None
        if kind in ('/Indexed', '/I') and len(cs) >= 4 and _components(cs[1])[0] == 3:
            look = _resolve(cs[3])
            data = look.get_data() if hasattr(look, 'get_data') else (look.original_bytes if hasattr(look, 'original_bytes') else bytes(look))
            return 1, bytes(data)
    return 0, None


def image_file(x):
    """把 PDF 里的一个图片对象变成识别引擎能读的图片文件：返回 (扩展名, 字节)，变不了返回 None。"""
    try:
        width, height = int(x['/Width']), int(x['/Height'])
        mask = _resolve(x.get('/ImageMask'))
        if min(width, height) < MIN_SIDE or getattr(mask, 'value', mask) is True:      # 太小的是图标印章；ImageMask 是镂空图案
            return None
        f = _resolve(x.get('/Filter'))
        last = str(_resolve(f[-1]) if isinstance(f, list) and f else f or '')
        if last in ('/JBIG2Decode',):           # 这种压缩要另外的解码程序，不支持
            return None
        data = x.get_data()
        if last in ('/DCTDecode', '/DCT'):
            return '.jpg', data
        if last in ('/JPXDecode',):
            return '.jp2', data
        if last in ('/CCITTFaxDecode', '/CCF'):
            return '.tif', data                  # 已经包成 TIFF 了
        bits = int(x.get('/BitsPerComponent', 8))
        n, palette = _components(x.get('/ColorSpace', '/DeviceGray'))
        decode = [float(v) for v in _resolve(x.get('/Decode', [])) or []]
        if n == 1 and palette is None and bits in (1, 8) and decode[:2] == [1.0, 0.0]:
            data = bytes(data).translate(bytes(255 - i for i in range(256)))        # 黑白是反着存的
        if palette is not None and bits in (1, 2, 4, 8):
            png = _png(width, height, bits, 3, data, palette)
        elif n == 1 and bits in (1, 2, 4, 8, 16):
            png = _png(width, height, bits, 0, data)
        elif n == 3 and bits in (8, 16):
            png = _png(width, height, bits, 2, data)
        else:
            png = None
        return ('.png', png) if png else None
    except Exception:
        return None


def page_images(page):
    """一页里够大的图片，按出现顺序。"""
    out = []

    def walk(resources, depth):
        xo = _resolve((_resolve(resources) or {}).get('/XObject')) or {}
        for k in xo:
            if len(out) >= MAX_IMAGES:
                return
            x = _resolve(xo[k])
            sub = x.get('/Subtype')
            if sub == '/Image':
                f = image_file(x)
                if f:
                    out.append(f)
            elif sub == '/Form' and depth < 3:
                walk(x.get('/Resources'), depth + 1)
    try:
        walk(page.get('/Resources'), 0)
    except Exception:
        pass
    return out


def recognize_pages(pages, engine=None, ai_fn=None):
    """pages：{页码: pypdf 的页对象}。返回 {页码: 识别出的文字}（认不出的页不在里面）。"""
    engine = engine or local_engine()
    if not engine or not pages:
        return {}
    with tempfile.TemporaryDirectory() as d:
        files = []
        for n in sorted(pages):
            for k, (ext, data) in enumerate(page_images(pages[n])):
                path = os.path.join(d, 'p%05d_%d%s' % (n, k, ext))
                with open(path, 'wb') as f:
                    f.write(data)
                files.append((n, path))
        texts = recognize_files([p for _, p in files], engine, ai_fn)
    out = {}
    for (n, _), t in zip(files, texts):
        if t:
            out[n] = (out[n] + '\n' + t) if n in out else t
    return {n: t for n, t in out.items() if useful(t)}
