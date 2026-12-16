# -*- coding: utf-8 -*-
"""从 PDF 里取文字（招标文件、资料库里的 PDF）。解析用随程序带的 pypdf（服务端/vendor），不用另外安装。

能读：有文字层的 PDF，包括带“禁止复制、禁止打印”限制的（这类文件内容是加密的，但打开不需要密码）。
不能读：扫描件（每页是一张图片，要先做文字识别）；打开就要输密码的 PDF。"""
import collections, logging, os, re, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vendor'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))    # vendor 里改过的 pypdf 要找到 aes.py
try:
    import pypdf
    from pypdf._text_extraction._text_extractor import TextExtraction
    from pypdf.errors import PyPdfError
except Exception:           # pypdf 要 Python 3.10 以上；更老的 Python 上其余功能照常，只是不能读 PDF
    pypdf, TextExtraction, PyPdfError = None, None, ValueError

logging.getLogger('pypdf').setLevel(logging.ERROR)   # 不规范的 PDF 很多，解析时的提醒不往主机窗口刷
SCAN_CHARS = 20          # 一页不到这么多字，又有图片：当作扫描页
EDGE = 4                 # 每页最上、最下各看这么多行，找页眉页脚
CJK = '\u4e00-\u9fff'
JOIN_END = re.compile('[%s，、：“”‘’（）《》]$' % CJK)
JOIN_START = re.compile('^[%s“‘（《]' % CJK)
TITLE = re.compile(r'^(第[一二三四五六七八九十百\d]+[章节部分篇卷]|[一二三四五六七八九十]+、|（[一二三四五六七八九十]+）)')


def unwrap(text):
    """PDF 里一行就是版面上的一行，一句话常被拦腰折断。把断在汉字中间的行接起来，搜索和核对原话才对得上。
    以句号、分号结尾的行，以数字、编号开头的行，和短的章节标题不接。"""
    out = []
    for line in text.split('\n'):
        line = line.strip()
        prev = out[-1] if out else ''
        title = TITLE.match(prev) and len(prev) <= 25 and prev[-1] not in '，、：（'
        if prev and JOIN_END.search(prev) and JOIN_START.search(line) and not title and not TITLE.match(line):
            out[-1] = prev + line
        else:
            out.append(line)
    return '\n'.join(out)


class PdfError(ValueError):
    """这份 PDF 读不了；文字直接显示给用户。"""


def extract(path, max_pages=2000, max_chars=2000000, ocr=None, ocr_pages=400):
    """返回 {'text', 'pages', 'read', 'scanned': [读不出的扫描页], 'ocr': [靠文字识别读出来的页], 'encrypted'}。
    text 里已去掉重复的页眉页脚，折断的句子已接回。
    ocr：可选的文字识别函数，收 {页码: 页对象}，回 {页码: 文字}；给了就用它读扫描页（最多 ocr_pages 页）。"""
    if pypdf is None:
        raise PdfError('这台主机的 Python 版本太旧（读 PDF 需要 3.10 或更高）。请用安装程序安装，或升级 Python；也可以把文字复制出来贴进来。')
    try:
        reader = pypdf.PdfReader(path)
        encrypted = bool(reader.is_encrypted)
        if encrypted and not reader.decrypt(''):
            raise PdfError('这份 PDF 打开时要输入密码，程序读不了。请用能打开它的软件另存一份不带密码的，或把文字复制出来贴进来。')
        total = len(reader.pages)
    except PdfError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, RecursionError) as e:
        raise PdfError('这不是有效的 PDF 文件，或者文件已损坏（%s）' % (str(e)[:80] or type(e).__name__))
    texts, scans, size, read = {}, {}, 0, 0
    for n in range(min(total, max_pages)):
        try:
            page = reader.pages[n]
            text = page_text(page)
            if len(text) < SCAN_CHARS and has_image(page):
                scans[n + 1] = page
        except Exception:      # 个别页坏了不影响别的页
            text = ''
        read += 1
        if text:
            texts[n + 1] = text
            size += len(text)
            if size >= max_chars * 2:      # 页眉页脚还没去掉，先多读一些
                break
    recognised = []
    if ocr and scans:
        try:
            got = ocr({n: scans[n] for n in sorted(scans)[:ocr_pages]})
        except Exception:      # 识别引擎出了问题：这些页按读不出处理，别的页照常
            got = {}
        for n, t in got.items():
            if t.strip():
                texts[n] = (texts[n] + '\n' + t) if n in texts else t
                recognised.append(n)
    left = [n for n in sorted(scans) if n not in recognised]
    return {'text': compose([texts[n] for n in sorted(texts)])[:max_chars], 'pages': total, 'read': read,
            'scanned': left, 'ocr': sorted(recognised), 'encrypted': encrypted}


def _exact_positions():
    """让解析库每显示一小块字（一次 Tj，或 TJ 数组里的一项）就报一次位置。
    库本来只在换行、换字体时才报一次，一行里靠“往右挪多少”留出的空档就看不出来了，引号之类另存的符号排不回原位。
    这里不改库的文件，只在它的入口外面包一层。"""
    original = TextExtraction.process_operation
    if getattr(original, 'bid_assistant', False):
        return

    def process_operation(self, operator, operands):
        mark = getattr(self.visitor_text, 'mark', None)
        if operator != b'Tj' or mark is None:
            return original(self, operator, operands)
        if self._pending_move is not None:      # 库自己本来也是先做这一步；提前做，位置才是这块字真正的起点
            move, self._pending_move = self._pending_move, None
            self._post_process_text_operation(move.str_widths, move.font_state)
        tm, cm = self.tm_matrix, self.cm_matrix
        record = mark(len(self.text), self._actual_str_size['str_widths'] / 1000, tm, cm, self.font_size)
        result = original(self, operator, operands)
        record[4] = record[0] + (self._actual_str_size['str_widths'] / 1000 - record[5]) * (tm[0] * cm[0] + tm[1] * cm[2])
        return result
    process_operation.bid_assistant = True
    TextExtraction.process_operation = process_operation


def page_text(page):
    """一页的文字。PDF 内部常把同一行里不同字体的字分开存放（先存一种字体的，再存另一种），
    照存放顺序读，引号、破折号、数字会跑到别处。所以取每一小块字在页面上的位置，同一行里按横向位置重新排。"""
    _exact_positions()
    frags, marks = [], []

    def mark(offset, advance, tm, cm, size):
        x, y = tm[4] + advance * tm[0], tm[5] + advance * tm[1]
        record = [x * cm[0] + y * cm[2] + cm[4], x * cm[1] + y * cm[3] + cm[5], offset,
                  abs(size * (tm[3] or 1) * (cm[3] or 1)) or 10, None, advance]      # 横、纵、在这段字里的起点、字号、右端、起笔处
        marks.append(record)
        return record

    def visit(text, cm, tm, font, size):
        if text.strip() and not marks:      # 库没有逐块报位置（不是从 Tj 来的字）：用整段的位置
            frags.append((tm[4] * cm[0] + tm[5] * cm[2] + cm[4], tm[4] * cm[1] + tm[5] * cm[3] + cm[5], text.replace('\n', ''),
                          abs(size * (tm[3] or 1) * (cm[3] or 1)) or 10, None))
        for n, m in enumerate(marks):
            piece = text[m[2]:marks[n + 1][2] if n + 1 < len(marks) else len(text)].replace('\n', '')
            if piece.strip():
                frags.append((m[0], m[1], piece, m[3], m))
        del marks[:]
    visit.mark = mark
    plain = page.extract_text(visitor_text=visit) or ''
    if not frags:
        return plain.strip()
    frags = [(x, y, text, size, m[4] if m else None) for x, y, text, size, m in frags]      # 右端是事后才填上的
    lines, line = [], [frags[0]]
    for f in frags[1:]:
        if abs(f[1] - line[-1][1]) <= 0.3 * max(f[3], line[-1][3]):     # 还在同一行（上下标略有高低也算）
            line.append(f)
        else:
            lines.append(line)
            line = [f]
    lines.append(line)
    out = [merge_line(line) for line in lines]
    return '\n'.join(t for t in out if t)


def width(text, size):
    return sum(size * (0.5 if c < '⺀' and c not in '—…' else 1.0) for c in text)      # 估算：汉字一个字宽，字母数字半个


def merge_line(frags):
    """把同一行的小块字按横向位置从左到右拼成一行。每块是（横坐标, 纵坐标, 文字, 字号, 右端）；右端不知道时按字数估。
    两块之间隔得远（表格的另一格、英文单词之间）才加空格；汉字之间为了两端对齐拉开的小空隙不加。"""
    out, prev_end, prev_size = '', None, 0
    for x, _, text, size, *rest in sorted(frags, key=lambda f: f[0]):
        lead, text = text[:1].isspace(), text.strip()
        if not text:
            continue
        if out:
            gap = x - prev_end
            latin = out[-1].isascii() and out[-1].isalnum() and text[0].isascii() and text[0].isalnum()
            if gap > (0.2 if latin else 0.8) * max(size, prev_size) or (latin and lead and gap > -0.5 * size):
                out += ' '
        out += text
        prev_end = max(prev_end or x, rest[0] if rest and rest[0] is not None else x + width(text, size))
        prev_size = size
    return out


def compose(pages):
    """把各页的文字接成一篇：去掉每页都重复的页眉页脚，再把被版面（包括换页）折断的句子接回去。"""
    pages = [[ln for ln in p.split('\n') if ln.strip()] for p in pages]
    if len(pages) >= 4:
        norm = lambda ln: re.sub(r'\d+', '#', re.sub(r'\s+', '', ln))       # 页码不同也算同一行
        tops = collections.Counter(k for lines in pages for k in {norm(x) for x in lines[:EDGE]})
        ends = collections.Counter(k for lines in pages for k in {norm(x) for x in lines[-EDGE:]})
        need = max(3, len(pages) * 0.3)
        # 页眉常带着章节名，只在那一章的各页上重复，所以页面顶上的行重复 8 页就算页眉；页脚要在三成以上的页上重复才算
        common = {0: {k for k, c in tops.items() if c >= min(need, 8)}, -1: {k for k, c in ends.items() if c >= need}}
        kept = set()        # 每种重复行留下第一次出现的那一行（也可能是每页都重复的表头），其余的去掉
        for lines in pages:
            for edge in (0, -1):
                for _ in range(EDGE):
                    if not lines or norm(lines[edge]) not in common[edge]:
                        break
                    if edge == 0 and norm(lines[edge]) not in kept:
                        kept.add(norm(lines[edge]))     # 页面顶上重复的行留第一次出现的（可能是跨页重复的表头）；页脚全去掉
                        break
                    lines.pop(edge)
    return unwrap('\n'.join('\n'.join(lines) for lines in pages if lines))


def has_image(page):
    try:
        xo = (page.get('/Resources') or {}).get('/XObject') or {}
        return any((xo[k].get('/Subtype') == '/Image') for k in xo)
    except Exception:
        return False


def _page_list(pages):
    return '第 %s 页%s' % ('、'.join(map(str, pages[:8])), ' 等' if len(pages) > 8 else '')


def summary(r):
    """给人看的一句话：读了多少页、哪些页是识别出来的、有没有读不出的扫描页。没什么可说的返回空字符串。"""
    notes = []
    if r['read'] < r['pages']:
        notes.append('共 %d 页，只读了前 %d 页' % (r['pages'], r['read']))
    if r.get('ocr'):
        notes.append('有 %d 页是扫描图片，文字是识别出来的，可能有错字，请对照原件（%s）' % (len(r['ocr']), _page_list(r['ocr'])))
    if r['scanned']:
        notes.append('有 %d 页是扫描图片，读不出文字（%s），这几页里的内容没有读到' % (len(r['scanned']), _page_list(r['scanned'])))
    return '；'.join(notes)
