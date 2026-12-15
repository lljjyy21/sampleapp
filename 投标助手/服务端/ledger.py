# -*- coding: utf-8 -*-
"""台账表格导入：从档案室的 Excel（.xlsx）或 CSV 台账里读出“资料名称、有效期、备注”，对到库里的文件上。

只出对照结果，不保存；由人确认后再由 server 逐条写进库的台账。
表头不限定写法：有一列像“名称/文件/证书/资料”，有一列像“有效期/到期/截止”就行；可以有“备注”“编号”列。
一个工作簿里的多张表（8 类台账各一张）都会读。"""
import csv, datetime, io, os, re, zipfile
from xml.sax.saxutils import unescape

NAME_HEAD = re.compile(r'文件名|名称|证书|资料|资质|材料|项目')
NAME_BEST = ('文件名', '资料名称', '证书名称', '资质名称', '材料名称', '名称')
EXPIRY_HEAD = re.compile(r'有效期|到期|截止|有效至|失效|届满')
NOTE_HEAD = re.compile(r'备注|说明')
CODE_HEAD = re.compile(r'编号|证号|文号')
FOREVER = re.compile(r'长期|永久|无固定|不限')
DATE = re.compile(r'(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?')
MONTH = re.compile(r'(\d{4})\s*[-/.年]\s*(\d{1,2})\s*月?$')
MAX_ROWS = 5000


class LedgerError(ValueError):
    """这份表格读不了；文字直接显示给用户。"""


def col_index(ref):
    n = 0
    for c in re.match(r'[A-Z]+', ref).group(0):
        n = n * 26 + ord(c) - 64
    return n - 1


def read_xlsx(path):
    """返回 [(表名, [[格, 格…], …]), …]。数字原样给出（日期在 Excel 里是数字，交给 parse_date 认）。"""
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            shared = []
            if 'xl/sharedStrings.xml' in names:
                for si in re.findall(r'<si>(.*?)</si>', z.read('xl/sharedStrings.xml').decode('utf-8', 'replace'), re.S):
                    si = re.sub(r'<rPh>.*?</rPh>', '', si, flags=re.S)        # 拼音注音不算文字
                    shared.append(unescape(''.join(re.findall(r'<t(?:\s[^>]*)?>([^<]*)</t>', si))))
            book = z.read('xl/workbook.xml').decode('utf-8', 'replace')
            rels = z.read('xl/_rels/workbook.xml.rels').decode('utf-8', 'replace') if 'xl/_rels/workbook.xml.rels' in names else ''
            target = {m.group(1): m.group(2) for m in re.finditer(r'<Relationship\b[^>]*\bId="([^"]+)"[^>]*\bTarget="([^"]+)"', rels)}
            target.update({m.group(2): m.group(1) for m in re.finditer(r'<Relationship\b[^>]*\bTarget="([^"]+)"[^>]*\bId="([^"]+)"', rels)})
            sheets = []
            for m in re.finditer(r'<sheet\b[^>]*>', book):
                title = unescape(re.search(r'\bname="([^"]*)"', m.group(0)).group(1))
                rid = re.search(r'\br:id="([^"]+)"', m.group(0))
                t = target.get(rid.group(1), '') if rid else ''
                part = t.lstrip('/') if t.startswith('/') else 'xl/' + t
                if part not in names:
                    continue
                rows = []
                for row in re.findall(r'<row\b[^>]*>(.*?)</row>', z.read(part).decode('utf-8', 'replace'), re.S)[:MAX_ROWS]:
                    cells = []
                    for c in re.finditer(r'<c\b([^>]*?)(?:/>|>(.*?)</c>)', row, re.S):
                        ref = re.search(r'\br="([A-Z]+)\d+"', c.group(1))
                        at = col_index(ref.group(1)) if ref else len(cells)
                        kind = re.search(r'\bt="(\w+)"', c.group(1))
                        inner = c.group(2) or ''
                        v = re.search(r'<v>([^<]*)</v>', inner)
                        if kind and kind.group(1) == 's':
                            text = shared[int(v.group(1))] if v and int(v.group(1)) < len(shared) else ''
                        elif kind and kind.group(1) == 'inlineStr':
                            text = unescape(''.join(re.findall(r'<t(?:\s[^>]*)?>([^<]*)</t>', inner)))
                        else:
                            text = unescape(v.group(1)) if v else ''
                        if at < 200:
                            cells += [''] * (at - len(cells) + 1)
                            cells[at] = text.strip()
                    rows.append(cells)
                sheets.append((title, rows))
            return sheets
    except (zipfile.BadZipFile, KeyError, OSError, ValueError, AttributeError) as e:
        raise LedgerError('这不是有效的 Excel（.xlsx）文件，或者文件已损坏。老的 .xls 请先另存为 .xlsx。')


def read_csv(path):
    with open(path, 'rb') as f:
        raw = f.read(20 * 1024 * 1024)
    for enc in ('utf-8-sig', 'gb18030'):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise LedgerError('这份 CSV 的文字编码认不出来，请用 Excel 另存为 .xlsx 再导入。')
    sep = '\t' if text.count('\t') > text.count(',') else ','
    return [('', [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), delimiter=sep)][:MAX_ROWS])]


def parse_date(value):
    """返回 (日期 'YYYY-MM-DD' 或 '', 说明)。说明为 '长期' 表示写明了没有到期日；为 '看不懂' 表示有字但认不出日期。
    “2024.1.1-2027.1.1”“2024年1月至2027年1月”这类起止日期取后一个；只写到月的按当月最后一天。"""
    s = (value or '').strip()
    if not s:
        return '', ''
    if re.match(r'^\d{5}(\.\d+)?$', s) and 20000 < float(s) < 80000:      # Excel 里的日期是从 1899-12-30 起的天数
        return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(s)))).isoformat(), ''
    found = [m.groups() for m in DATE.finditer(s)]
    if found:
        y, mo, d = map(int, found[-1])
        try:
            return datetime.date(y, mo, d).isoformat(), ''
        except ValueError:
            return '', '看不懂'
    m = MONTH.search(s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            nxt = datetime.date(y + (mo == 12), mo % 12 + 1, 1)
            return (nxt - datetime.timedelta(days=1)).isoformat(), ''
    if FOREVER.search(s):
        return '', '长期'
    return '', '看不懂'


def find_columns(rows):
    """在前 15 行里找表头。返回 (表头行号, 名称列, 有效期列, 备注列或 None, 编号列或 None)；找不到返回 None。"""
    for at, row in enumerate(rows[:15]):
        heads = [re.sub(r'\s+', '', c) for c in row]
        expiry = [i for i, h in enumerate(heads) if EXPIRY_HEAD.search(h) and len(h) <= 14]
        names = [i for i, h in enumerate(heads) if NAME_HEAD.search(h) and not EXPIRY_HEAD.search(h) and not CODE_HEAD.search(h) and len(h) <= 14]
        if not expiry or not names:
            continue
        name = min(names, key=lambda i: next((k for k, w in enumerate(NAME_BEST) if w in heads[i]), len(NAME_BEST)))
        late = [i for i in expiry if re.search(r'至|止|到期|截止|失效|届满', heads[i])]       # “有效期起”“有效期止”两列时取后一列
        note = next((i for i, h in enumerate(heads) if NOTE_HEAD.search(h)), None)
        code = next((i for i, h in enumerate(heads) if CODE_HEAD.search(h)), None)
        return at, name, (late or expiry)[-1], note, code
    return None


def squash(s):
    return re.sub(r'[\s\-_—·.,，。、（）()《》\[\]【】]+', '', s or '').lower()


def match(name, code, files):
    """台账里的一行对到库里的哪个文件。files 是 [(库内位置, 去掉扩展名并压紧的文件名)]。返回 [库内位置…]：一个是对上了，多个要人挑。"""
    key = squash(os.path.splitext(name)[0] if re.search(r'\.\w{2,5}$', name) else name)
    if len(key) < 2:
        return []
    exact = [p for p, stem in files if stem == key]
    if exact:
        return exact
    near = [p for p, stem in files if (key in stem) or (len(stem) >= 4 and stem in key)]
    if near:
        return near
    code = squash(code)
    return [p for p, stem in files if len(code) >= 6 and code in stem]


def preview(path, name, files, current):
    """读台账、对文件。files 同 match；current 是库里现有的 {库内位置: {'expires', 'note'}}。
    返回 {'rows': [...], 'sheets': [读了哪几张表], 'skipped': [没认出表头的表]}。
    每行：sheet, line, name, raw（台账里的原样）, expires, note, status（匹配 / 多个文件 / 没找到文件 / 日期看不懂 / 没填有效期）,
    paths（候选文件）, now（库里现在登记的有效期）, same（和现在登记的一样，不用改）。"""
    sheets = read_csv(path) if name.lower().endswith(('.csv', '.txt')) else read_xlsx(path)
    out, used, skipped = [], [], []
    for title, rows in sheets:
        cols = find_columns(rows)
        if not cols:
            if any(any(r) for r in rows):
                skipped.append(title or '表格')
            continue
        head, nc, ec, oc, cc = cols
        used.append(title or '表格')
        get = lambda row, i: row[i] if i is not None and i < len(row) else ''
        for at, row in enumerate(rows[head + 1:], head + 2):
            item = get(row, nc)
            if not item or re.match(r'^(合计|小计|总计|备注|说明)', item):
                continue
            raw = get(row, ec)
            expires, why = parse_date(raw)
            paths = match(item, get(row, cc), files)
            status = ('日期看不懂' if why == '看不懂' else '没找到文件' if not paths else '多个文件' if len(paths) > 1
                      else '没填有效期' if not expires and why != '长期' and not get(row, oc) else '匹配')
            note = get(row, oc)[:200]
            if why == '长期' and '长期' not in note:
                note = ('长期有效；' + note).rstrip('；')[:200]
            now = current.get(paths[0], {}) if len(paths) == 1 else {}
            out.append({'sheet': title, 'line': at, 'name': item, 'raw': raw, 'expires': expires, 'note': note, 'status': status,
                        'paths': paths[:8], 'now': now.get('expires', ''),
                        'same': status == '匹配' and now.get('expires', '') == expires and (not note or now.get('note', '') == note)})
            if len(out) >= MAX_ROWS:
                break
    if not used:
        raise LedgerError('没有认出台账的表头。表格里要有一列写资料名称（如“名称”“证书名称”“文件名”），一列写有效期（如“有效期至”“到期日”）。')
    return {'rows': out, 'sheets': used, 'skipped': skipped}


def expiring(entries, today, days=90):
    """entries: [(库, 库内位置, 有效期)]。返回到期提醒：已过期和 days 天内到期的，最紧的在前。"""
    t = datetime.date.fromisoformat(today)
    out = []
    for lib, path, expires in entries:
        try:
            left = (datetime.date.fromisoformat(expires) - t).days
        except (ValueError, TypeError):
            continue
        if left <= days:
            out.append({'lib': lib, 'path': path, 'name': os.path.basename(path), 'expires': expires, 'days': left})
    out.sort(key=lambda e: e['days'])
    return {'list': out, 'expired': sum(1 for e in out if e['days'] < 0), 'd30': sum(1 for e in out if 0 <= e['days'] <= 30),
            'd90': sum(1 for e in out if 30 < e['days'] <= days)}
