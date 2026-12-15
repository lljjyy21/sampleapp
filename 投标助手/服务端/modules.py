# -*- coding: utf-8 -*-
"""标书模块库：把一份 Word 标书按标题拆成可单独取用的模块，再按任意顺序拼成一份新标书。

拆分 split()：先按新版 VI 统一一遍（保证所有模块样式一致），再在每个 1～5 级标题处切开。
              每个模块是一份能独立打开的 .docx，只带自己用到的图片。
拼装 assemble()：把选中的模块按给定顺序接起来，重排标题编号和章号，插入目录，替换客户名称，
              最后再整体按 VI 统一一遍。
总检 final_check()：对成品做结构检查（编号、目录、图片、待填空白、重复段落）。
"""
import hashlib, json, os, re, shutil, tempfile, zipfile

import vi

CN = '零一二三四五六七八九十'
SPLIT_LEVEL = 5          # 1～5 级标题处切开，6 级留在上级模块里
REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
KEEP_RELS = ('styles', 'numbering', 'settings', 'fontTable', 'theme', 'webSettings')   # 拆出的模块保留这些公共部件
PREFIX = {   # 各级标题开头的编号写法
    1: re.compile(r'^第[一二三四五六七八九十百\d]+部分[：:\s]*'),
    2: re.compile(r'^[一二三四五六七八九十百]+、\s*'),
    3: re.compile(r'^[（(][一二三四五六七八九十百]+[）)]\s*'),
    4: re.compile(r'^\d+[.．]\s*'),
    5: re.compile(r'^[（(]\d+[）)]\s*'),
    6: re.compile(r'^\d+[）)]\s*'),
}


def cn_number(n):
    """1 → 一，12 → 十二，20 → 二十，35 → 三十五（到 99）。"""
    if n <= 10:
        return CN[n]
    tens, ones = divmod(n, 10)
    return ('' if tens == 1 else CN[tens]) + '十' + (CN[ones] if ones else '')


def make_prefix(level, n, old):
    """按原来的写法生成新编号（保留全角/半角括号、点号后的空格等习惯）。"""
    if level == 1:
        return '第%s部分：' % cn_number(n)
    if level == 2:
        return cn_number(n) + '、'
    if level == 3:
        return '（%s）' % cn_number(n)
    if level == 4:
        return '%d. ' % n
    if level == 5:
        return '(%d) ' % n
    return '%d) ' % n


# ---------- 读 docx ----------

def read_package(path):
    if not zipfile.is_zipfile(path):
        raise ValueError(vi.NOT_DOCX)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if 'word/document.xml' not in names:
            raise ValueError(vi.NOT_DOCX)
        return z, names


def style_names(styles_xml):
    """styleId → (样式名, 标题级别或 0)。"""
    out = {}
    for m in re.finditer(r'<w:style\b[^>]*w:styleId="([^"]+)"[^>]*>(.*?)</w:style>', styles_xml, re.S):
        nm = re.search(r'<w:name w:val="([^"]+)"', m.group(2))
        name = nm.group(1) if nm else ''
        lv = re.match(r'^heading (\d)$', name, re.I)
        out[m.group(1)] = (name, int(lv.group(1)) if lv else 0)
    return out


def para_style(xml, names):
    m = re.search(r'<w:pStyle w:val="([^"]+)"', xml)
    return names.get(m.group(1), ('', 0)) if m else ('', 0)


def body_parts(doc):
    m = re.search(r'<w:body>(.*)</w:body>', doc, re.S)
    if not m:
        raise ValueError(vi.NOT_DOCX)
    return doc[:m.start(1)], vi.children(m.group(1)), doc[m.end(1):]


def strip_number(level, title):
    m = PREFIX[level].match(title)
    return title[m.end():].strip() if m else title.strip()


def clean_block(xml):
    """模块里不带原文档的页眉页脚引用和书签（拼装后统一重做）。"""
    xml = re.sub(r'<w:(?:header|footer)Reference\b[^>]*/>', '', xml)
    return re.sub(r'<w:bookmark(?:Start|End)\b[^>]*/>', '', xml)


def used_rids(xml):
    return set(re.findall(r'\br:(?:embed|id|link|pict|href)="([^"]+)"', xml))


# ---------- 拆分 ----------

def has_cover(src):
    """第一节里没有任何标题、后面还有别的节：第一节就是封面（和目录）。"""
    try:
        with zipfile.ZipFile(src) as z:
            doc = z.read('word/document.xml').decode('utf-8')
            styles = style_names(z.read('word/styles.xml').decode('utf-8')) if 'word/styles.xml' in z.namelist() else {}
        _, blocks, _ = body_parts(doc)
    except (KeyError, zipfile.BadZipFile):
        raise ValueError(vi.NOT_DOCX)
    for tag, xml in blocks[:-1]:
        if tag == 'w:p' and para_style(xml, styles)[1] and plain(xml).strip():
            return False
        if '<w:sectPr' in xml:
            return True
    return False


def split(src, out_dir, name=None, meta=None):
    """把 src 拆成模块存到 out_dir。返回索引（同时写到 out_dir/_模块.json）。"""
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp()
    try:
        unified = os.path.join(tmp, 'u.docx')
        report = vi.unify(src, unified, dict(meta or {}, cover='keep' if has_cover(src) else 'none'))   # 统一样式；有封面的话那一节原样保留
        with zipfile.ZipFile(unified) as z:
            names = z.namelist()
            doc = z.read('word/document.xml').decode('utf-8')
            styles = style_names(z.read('word/styles.xml').decode('utf-8'))
            rels_xml = z.read('word/_rels/document.xml.rels').decode('utf-8')
            rels = {m.group(1): m.group(0) for m in re.finditer(r'<Relationship\b[^>]*\bId="([^"]+)"[^>]*/>', rels_xml)}
            head, blocks, tail = body_parts(doc)
            final_sect = blocks.pop()[1] if blocks and blocks[-1][0] == 'w:sectPr' else ''

            # 每个块归哪一节管（它后面最近的那个 sectPr），横向页要靠这个带走
            sect_of, current = [None] * len(blocks), final_sect
            for i in range(len(blocks) - 1, -1, -1):
                m = re.search(r'<w:sectPr\b.*?</w:sectPr>|<w:sectPr\b[^>]*/>', blocks[i][1], re.S)
                if m:
                    current = m.group(0)
                sect_of[i] = current

            # 切分点：1～SPLIT_LEVEL 级标题；紧挨在标题前面的“章号/部分号”装饰段跟着标题走
            starts = []
            for i, (tag, xml) in enumerate(blocks):
                if tag != 'w:p':
                    continue
                sname, level = para_style(xml, styles)
                if 1 <= level <= SPLIT_LEVEL and plain(xml).strip():
                    at = i
                    while at > 0 and blocks[at - 1][0] == 'w:p' and para_style(blocks[at - 1][1], styles)[0] in ('标书-章号', '标书-部分号'):
                        at -= 1
                    starts.append((at, i, level))
            if not starts:
                raise ValueError('这份文档里没有识别出标题，无法拆成模块。请先确认标题用了“标题 1～5”样式，或先用“格式统一”处理一遍。')

            segments, index = [], []
            if starts[0][0] > 0:
                segments.append((0, starts[0][0], None, 0, '封面与目录（拼装时会重新生成，不取用）'))
            for k, (at, hi, level) in enumerate(starts):
                end = starts[k + 1][0] if k + 1 < len(starts) else len(blocks)
                segments.append((at, end, hi, level, plain(blocks[hi][1]).strip()))

            common = [n for n in names if n in ('[Content_Types].xml', '_rels/.rels') or
                      (n.startswith('word/') and n.count('/') == 1 and re.sub(r'\d*\.xml$', '', n[5:]) in KEEP_RELS) or n.startswith('word/theme/')]
            common_data = {n: z.read(n) for n in common}
            keep_rel = [r for r in rels.values() if re.search(r'Type="[^"]*/(%s)"' % '|'.join(KEEP_RELS), r)]

            stack = []   # 祖先标题，用来给模块标路径
            for no, (a, b, hi, level, title) in enumerate(segments):
                xml = ''.join(clean_block(x) for _, x in blocks[a:b])
                tail_sect = sect_of[b - 1] if b > a else final_sect
                rids = used_rids(xml) & set(rels)
                seg_rels = [rels[r] for r in sorted(rids) if 'TargetMode="External"' in rels[r] or
                            'word/' + re.search(r'Target="([^"]+)"', rels[r]).group(1) in names]
                file = '%03d_%s.docx' % (no, re.sub(r'[\\/:*?"<>|\s]+', '_', strip_number(level, title) if level else '封面与目录')[:40] or '模块')
                with zipfile.ZipFile(os.path.join(out_dir, file), 'w', zipfile.ZIP_DEFLATED) as o:
                    for n, raw in common_data.items():
                        o.writestr(n, raw)
                    o.writestr('word/document.xml', head + xml + clean_block(tail_sect or final_sect) + tail)
                    o.writestr('word/_rels/document.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="%s">%s</Relationships>'
                               % (REL_NS, ''.join(keep_rel + [r for r in seg_rels if r not in keep_rel])))
                    for r in seg_rels:
                        if 'TargetMode="External"' in r:
                            continue
                        t = 'word/' + re.search(r'Target="([^"]+)"', r).group(1)
                        if t not in common_data:
                            o.writestr(zipfile.ZipInfo(t), z.read(t), zipfile.ZIP_STORED)   # 图片已是压缩格式，不再压
                text = plain(xml)
                while stack and level and stack[-1][0] >= level:
                    stack.pop()
                entry = {'no': no, 'file': file, 'level': level, 'title': strip_number(level, title) if level else title,
                         'raw_title': title, 'path': [t for _, t in stack], 'chars': len(text),
                         'tables': xml.count('<w:tbl>'), 'images': len(re.findall(r'<(?:pic:pic|v:imagedata)\b', xml)),
                         'landscape': 'w:orient="landscape"' in (tail_sect or ''), 'hash': hashlib.sha256(text.encode('utf-8')).hexdigest()[:16],
                         'preview': re.sub(r'\s+', ' ', text[len(title):])[:120]}
                index.append(entry)
                if level:
                    stack.append((level, entry['title']))
        info = {'schema': 1, 'name': name or os.path.splitext(os.path.basename(src))[0], 'source': os.path.basename(src),
                'modules': index, 'unify': {k: report.get(k) for k in ('paragraphs', 'sections', 'content_unchanged')}}
        with open(os.path.join(out_dir, '_模块.json'), 'w', encoding='utf-8') as f:
            json.dump(info, f, ensure_ascii=False, indent=1)
        return info
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def load_index(folder):
    with open(os.path.join(folder, '_模块.json'), encoding='utf-8') as f:
        return json.load(f)


def module_paragraphs(path, q='', limit=0):
    """文档里有文字的段落（给页面显示和 AI 润色用）：[{'i': 段落序号, 'text', 'style', 'in_table'}]。
    q 不为空时只要含这些字的段落；limit 不为 0 时最多给这么多段。对任何 docx 都能用，不限于模块。"""
    with zipfile.ZipFile(path) as z:
        doc = z.read('word/document.xml').decode('utf-8')
        styles = style_names(z.read('word/styles.xml').decode('utf-8')) if 'word/styles.xml' in z.namelist() else {}
    out, words = [], [w for w in (q or '').split() if w]
    for i, m in enumerate(para_iter(doc)):
        text = plain(m[2])
        if text.strip() and all(w in text for w in words):
            out.append({'i': i, 'text': text, 'style': para_style(m[2], styles)[0], 'in_table': m[3]})
            if limit and len(out) >= limit:
                break
    return out


def full_text(path):
    """整份文档的文字，一段一行（给 AI 通读用）。"""
    with zipfile.ZipFile(path) as z:
        doc = z.read('word/document.xml').decode('utf-8')
    return '\n'.join(t for t in (plain(m[2]).strip() for m in para_iter(doc)) if t)


def para_iter(doc):
    """按顺序给出每个最内层段落：(起, 止, 原文, 是否在表格里)。"""
    depth_tbl, out, stack = 0, [], []
    for m in re.finditer(r'<w:(p|tbl)(?=[\s>/])[^>]*?(/?)>|</w:(p|tbl)>', doc):
        closing, tag = m.group(0).startswith('</'), m.group(1) or m.group(3)
        if tag == 'tbl':
            depth_tbl += -1 if closing else (0 if m.group(2) else 1)
        elif not closing and not m.group(2):
            stack.append(m.start())
        elif closing and stack:
            s = stack.pop()
            out.append((s, m.end(), doc[s:m.end()], depth_tbl > 0))
    return sorted(out)


def set_para_text(xml, new_text):
    """把一个段落的文字整体换成 new_text：放进第一个有文字的 run，保留它的格式，其余 run 的文字清空。"""
    done = [False]

    def put(m):
        if done[0]:
            return m.group(1) + m.group(3)
        done[0] = True
        return '<w:t xml:space="preserve">%s</w:t>' % esc(new_text)
    out = re.sub(r'(<w:t(?:\s[^>]*)?>)([^<]*)(</w:t>)', put, xml)
    if not done[0]:
        raise ValueError('这个段落里没有可替换的文字')
    return out


def plain(xml):
    """一段原文里的文字（&amp; 之类的转义已还原成本来的字）。"""
    return unesc(vi.text_of(xml))


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def unesc(s):
    return s.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&apos;', "'").replace('&amp;', '&')


def rewrite_paragraph(path, i, old_text, new_text):
    """改模块里第 i 段的文字。old_text 必须和现在的文字一致（防止改错段或覆盖别人的修改）。原文件先留一份备份。"""
    with zipfile.ZipFile(path) as z:
        items = [(n, z.read(n), z.getinfo(n).compress_type) for n in z.namelist()]
    doc = dict((n, r) for n, r, _ in items)['word/document.xml'].decode('utf-8')
    paras = para_iter(doc)
    if not 0 <= i < len(paras) or plain(paras[i][2]) != old_text:
        raise ValueError('这一段已经被改过了，请刷新后重试')
    s, e, xml, _ = paras[i]
    doc = doc[:s] + set_para_text(xml, new_text) + doc[e:]
    backup = os.path.join(os.path.dirname(path), '_改前备份_' + os.path.basename(path))   # 下划线开头：库的列表和搜索里不显示
    if not os.path.exists(backup):
        shutil.copyfile(path, backup)
    tmp = path + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as o:
        for n, raw, ct in items:
            o.writestr(zipfile.ZipInfo(n), doc.encode('utf-8') if n == 'word/document.xml' else raw, ct)
    os.replace(tmp, path)


# ---------- 拼装 ----------

def replace_in_paragraphs(xml, mapping, counts):
    """段落内替换文字（客户名等）。名字被拆在几个 run 里时也能换：把整段文字接起来找，再写回各 run。"""
    if not mapping:
        return xml

    def one(m):
        p = m.group(0)
        ts = list(re.finditer(r'(<w:t(?:\s[^>]*)?>)([^<]*)(</w:t>)', p))
        if not ts:
            return p
        texts = [unesc(t.group(2)) for t in ts]
        full = ''.join(texts)
        if not any(k in full for k in mapping):
            return p
        if any(k in t for k in mapping for t in texts) and not any(k in full and all(k not in t for t in texts) for k in mapping):
            new = []
            for t in texts:   # 名字都完整地在某个 run 里：各 run 自己换，格式不动
                for k, v in mapping.items():
                    counts[k] = counts.get(k, 0) + t.count(k)
                    t = t.replace(k, v)
                new.append(t)
        else:             # 名字跨 run：整段文字换好后放进第一个 run
            for k, v in mapping.items():
                counts[k] = counts.get(k, 0) + full.count(k)
                full = full.replace(k, v)
            new = [full] + [''] * (len(texts) - 1)
        out, pos = [], 0
        for t, text in zip(ts, new):
            out.append(p[pos:t.start()] + '<w:t xml:space="preserve">%s</w:t>' % esc(text))
            pos = t.end()
        return ''.join(out) + p[pos:]
    return re.sub(r'<w:p(?=[\s>])(?:(?!<w:p[\s>]).)*?</w:p>', one, xml, flags=re.S)


def renumber_heading(xml, level, n):
    """把标题开头的编号换成第 n 个。标题本来没有编号就不动。返回 (新原文, 新标题文字)。"""
    ts = list(re.finditer(r'(<w:t(?:\s[^>]*)?>)([^<]*)(</w:t>)', xml))
    full = ''.join(unesc(t.group(2)) for t in ts)
    m = PREFIX[level].match(full)
    if not m:
        return xml, full.strip()
    new_prefix, cut = make_prefix(level, n, m.group(0)), m.end()
    out, pos, first = [], 0, True
    for t in ts:
        text = unesc(t.group(2))
        drop = min(cut, len(text))
        cut -= drop
        text = (new_prefix if first else '') + text[drop:]
        first = False
        out.append(xml[pos:t.start()] + '<w:t xml:space="preserve">%s</w:t>' % esc(text))
        pos = t.end()
    return ''.join(out) + xml[pos:], (new_prefix + full[m.end():]).strip()


def set_first_text(xml, text):
    done = [False]

    def put(m):
        if done[0]:
            return '<w:t></w:t>'
        done[0] = True
        return '<w:t xml:space="preserve">%s</w:t>' % esc(text)
    return re.sub(r'<w:t(?:\s[^>]*)?>[^<]*</w:t>', put, xml)


def sect_break(sect):
    return '<w:p><w:pPr>%s</w:pPr></w:p>' % sect


def toc_xml(entries, ids):
    """目录：一个 TOC 域，里面先放好各级标题（没有页码）；Word 打开时更新域就会补上页码。"""
    def para(level, text, first=False, last=False):
        begin = ('<w:r><w:fldChar w:fldCharType="begin" w:dirty="true"/></w:r><w:r><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>'
                 '<w:r><w:fldChar w:fldCharType="separate"/></w:r>') if first else ''
        end = '<w:r><w:fldChar w:fldCharType="end"/></w:r>' if last else ''
        style = ids.get('toc %d' % level)
        return '<w:p><w:pPr>%s</w:pPr>%s<w:r><w:t xml:space="preserve">%s</w:t></w:r>%s</w:p>' % (
            '<w:pStyle w:val="%s"/>' % style if style else '', begin, esc(text), end)
    title = '<w:p><w:pPr>%s<w:jc w:val="center"/></w:pPr><w:r><w:t>目  录</w:t></w:r></w:p>' % (
        '<w:pStyle w:val="%s"/>' % ids['标书-标题'] if ids.get('标书-标题') else '')
    rows = [e for e in entries if e[0] <= 3] or [(1, '（没有标题）')]
    return title + ''.join(para(lv, text, i == 0, i == len(rows) - 1) for i, (lv, text) in enumerate(rows))


def assemble(module_files, dst, meta=None, rename=None, toc=True):
    """把模块按顺序拼成一份标书写到 dst。module_files 是模块 docx 的路径列表（已按想要的顺序排好）。
    meta 同 vi.unify（项目名称、文件名称、封面字段等）；rename 是 {旧客户名: 新客户名}。返回报告。"""
    if not module_files:
        raise ValueError('请至少选择一个模块')
    meta = dict(meta or {})
    rename = dict(sorted(((k, v) for k, v in (rename or {}).items() if k and k != v), key=lambda kv: -len(kv[0])))   # 长的名字先换
    parts, media, rel_lines, numbering, counts = {}, {}, [], None, {}
    bodies, outline, counters, num_maps = [], [], [0] * 8, {}
    head = tail = styles_xml = None
    doc_pr = [1000]
    for n, path in enumerate(module_files):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            doc = z.read('word/document.xml').decode('utf-8')
            rels_xml = z.read('word/_rels/document.xml.rels').decode('utf-8')
            if head is None:   # 第一个模块提供样式、主题、设置
                for nm in names:
                    if nm not in ('word/document.xml', 'word/_rels/document.xml.rels') and not nm.startswith('word/media/') and nm != 'word/numbering.xml':
                        parts[nm] = z.read(nm)
                styles_xml = parts['word/styles.xml'].decode('utf-8')
            styles = style_names(z.read('word/styles.xml').decode('utf-8'))
            h, blocks, t = body_parts(doc)
            if head is None:
                head, tail = h, t
            module_sect = blocks.pop()[1] if blocks and blocks[-1][0] == 'w:sectPr' else ''
            xml = ''.join(x for _, x in blocks)

            # 图片等关系：换成全篇唯一的编号；同一张图只存一份
            remap = {}
            for m in re.finditer(r'<Relationship\b[^>]*/>', rels_xml):
                r = m.group(0)
                rid, target, typ = vi.attr(r, 'Id'), vi.attr(r, 'Target'), vi.attr(r, 'Type').rsplit('/', 1)[-1]
                if typ in KEEP_RELS or rid not in used_rids(xml):
                    continue
                new = 'rIdM%d_%d' % (n, len(remap))
                if 'TargetMode="External"' in r:
                    rel_lines.append(re.sub(r'\bId="[^"]+"', 'Id="%s"' % new, r))
                else:
                    raw = z.read('word/' + target)
                    key = hashlib.sha256(raw).hexdigest()
                    if key not in media:
                        media[key] = ('media/m%04d%s' % (len(media) + 1, os.path.splitext(target)[1].lower()), raw)
                    rel_lines.append('<Relationship Id="%s" Type="%s" Target="%s"/>' % (new, vi.attr(r, 'Type'), media[key][0]))
                remap[rid] = new
            xml = re.sub(r'(\br:(?:embed|id|link|pict|href)=")([^"]+)(")', lambda m: m.group(1) + remap.get(m.group(2), m.group(2)) + m.group(3), xml)

            # 自动编号：不同来源的编号定义并到一起，编号各自错开
            if 'word/numbering.xml' in names:
                raw = z.read('word/numbering.xml').decode('utf-8')
                key = hashlib.sha256(raw.encode('utf-8')).hexdigest()
                if numbering is None:
                    numbering, num_maps[key] = raw, 0
                elif key not in num_maps:
                    off = num_maps[key] = (len(num_maps)) * 10000
                    body = re.search(r'<w:numbering\b[^>]*>(.*)</w:numbering>', raw, re.S).group(1)
                    body = re.sub(r'(w:abstractNumId(?: w:val)?=")(\d+)', lambda m: m.group(1) + str(int(m.group(2)) + off), body)
                    body = re.sub(r'(<w:num w:numId=")(\d+)', lambda m: m.group(1) + str(int(m.group(2)) + off), body)
                    absn = ''.join(re.findall(r'<w:abstractNum\b.*?</w:abstractNum>', body, re.S))
                    nums = ''.join(re.findall(r'<w:num\b.*?</w:num>', body, re.S))
                    at = numbering.index('<w:num ') if '<w:num ' in numbering else numbering.index('</w:numbering>')
                    numbering = numbering[:at] + absn + numbering[at:]
                    numbering = numbering.replace('</w:numbering>', nums + '</w:numbering>')
                off = num_maps[key]
                if off:
                    xml = re.sub(r'(<w:numId w:val=")(\d+)', lambda m: m.group(1) + (str(int(m.group(2)) + off) if m.group(2) != '0' else '0'), xml)

            xml = re.sub(r'(<wp:docPr\b[^>]*?\bid=")\d+', lambda m: m.group(1) + str(doc_pr.__setitem__(0, doc_pr[0] + 1) or doc_pr[0]), xml)
            xml = replace_in_paragraphs(xml, rename, counts)

            # 逐块处理：重排标题编号、章号；一二级标题前保证另起一页
            out = []
            for tag, bx in vi.children(xml):
                sname, level = para_style(bx, styles) if tag == 'w:p' else ('', 0)
                if level and plain(bx).strip():
                    counters[level] += 1
                    for deeper in range(level + 1, 8):
                        counters[deeper] = 0
                    bx, title = renumber_heading(bx, level, counters[level])
                    outline.append((level, title))
                    # 前面紧挨着的章号/部分号改成新的序号
                    for back in range(len(out) - 1, max(len(out) - 3, -1), -1):
                        bname = para_style(out[back], styles)[0]
                        if bname == '标书-章号' and level == 2:
                            out[back] = set_first_text(out[back], '%02d' % counters[2])
                        elif bname == '标书-部分号' and level == 1:
                            out[back] = set_first_text(out[back], 'PART %02d' % counters[1])
                out.append(bx)
            seg = ''.join(out)
            first_level = next((para_style(bx, styles)[1] for tag, bx in vi.children(xml) if tag == 'w:p' and para_style(bx, styles)[1]), 0)
            if bodies and first_level in (1, 2) and not re.search(r'<w:sectPr\b', bodies[-1][-1600:]):
                bodies.append(sect_break(prev_sect or PORTRAIT))   # 上一个模块没以分节结束：补一个，让新的一章另起一页
            bodies.append(seg)
            prev_sect = module_sect
            if 'w:orient="landscape"' in module_sect and not seg.rstrip().endswith('</w:sectPr></w:pPr></w:p>'):
                bodies.append(sect_break(module_sect))   # 横向页的模块：自己带上分节，免得后面的内容也变横向
    ids = {name: sid for sid, (name, _) in style_names(styles_xml).items()}
    front = toc_xml(outline, ids) + sect_break(PORTRAIT) if toc else ''
    final_sect = prev_sect if prev_sect and 'w:orient="landscape"' not in prev_sect else PORTRAIT
    document = head + front + ''.join(bodies) + final_sect + tail

    tmp = tempfile.mkdtemp()
    try:
        raw_path = os.path.join(tmp, 'raw.docx')
        base_rels = ''.join(m.group(0) for m in re.finditer(r'<Relationship\b[^>]*/>', rels_first(module_files[0]))
                            if vi.attr(m.group(0), 'Type').rsplit('/', 1)[-1] in KEEP_RELS and (numbering is not None or 'numbering' not in m.group(0)))
        if numbering is not None and '/numbering"' not in base_rels:
            base_rels += '<Relationship Id="rIdMnum" Type="%snumbering" Target="numbering.xml"/>' % vi.REL_T
        ct = parts['[Content_Types].xml'].decode('utf-8')
        for ext, mime in (('png', 'image/png'), ('jpg', 'image/jpeg'), ('jpeg', 'image/jpeg'), ('gif', 'image/gif'), ('emf', 'image/x-emf'), ('wmf', 'image/x-wmf'), ('bmp', 'image/bmp'), ('tif', 'image/tiff'), ('tiff', 'image/tiff')):
            if 'Extension="%s"' % ext not in ct and any(t.endswith('.' + ext) for t, _ in media.values()):
                ct = ct.replace('</Types>', '<Default Extension="%s" ContentType="%s"/></Types>' % (ext, mime))
        if numbering is not None and '/word/numbering.xml' not in ct:
            ct = ct.replace('</Types>', '<Override PartName="/word/numbering.xml" ContentType="%snumbering+xml"/></Types>' % vi.CT)
        parts['[Content_Types].xml'] = ct.encode('utf-8')
        with zipfile.ZipFile(raw_path, 'w', zipfile.ZIP_DEFLATED) as o:
            for nm, raw in parts.items():
                o.writestr(nm, raw)
            o.writestr('word/document.xml', document)
            if numbering is not None:
                o.writestr('word/numbering.xml', numbering)
            o.writestr('word/_rels/document.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="%s">%s</Relationships>' % (REL_NS, base_rels + ''.join(rel_lines)))
            for target, raw in media.values():
                o.writestr(zipfile.ZipInfo('word/' + target), raw, zipfile.ZIP_STORED)
        meta.setdefault('cover', 'add')
        report = vi.unify(raw_path, dst, meta)   # 全文再统一一遍：页眉页脚、分节、封面
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    report.update(modules=len(module_files), headings=len(outline), images=len(media), renamed=counts,
                  outline=[{'level': lv, 'title': t} for lv, t in outline if lv <= 3])
    return report


def rels_first(path):
    with zipfile.ZipFile(path) as z:
        return z.read('word/_rels/document.xml.rels').decode('utf-8')


# ---------- 成品结构检查 ----------

PORTRAIT = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'
BLANK = re.compile(r'_{4,}|＿{3,}|[Xx×]{2,}(?:公司|银行|单位|项目)|【\s*】|\{\{|\}\}|待补充|待定|TODO')


def final_check(path):
    """成品的结构检查。返回 {'total', 'items': [{'kind', 'where', 'text'}], 'info': [...]}。info 是提醒，不算问题。"""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        doc = z.read('word/document.xml').decode('utf-8')
        styles = style_names(z.read('word/styles.xml').decode('utf-8')) if 'word/styles.xml' in names else {}
        rels_xml = z.read('word/_rels/document.xml.rels').decode('utf-8') if 'word/_rels/document.xml.rels' in names else ''
        rels = {vi.attr(m.group(0), 'Id'): m.group(0) for m in re.finditer(r'<Relationship\b[^>]*/>', rels_xml)}
    items, info = [], []
    _, blocks, _ = body_parts(doc)

    # 标题编号：同一级里应从一开始、连续
    counters, last = [0] * 8, ''
    headings = 0
    for tag, xml in blocks:
        if tag != 'w:p':
            continue
        _, level = para_style(xml, styles)
        text = plain(xml).strip()
        if not level or not text:
            continue
        headings += 1
        counters[level] += 1
        for deeper in range(level + 1, 8):
            counters[deeper] = 0
        m = PREFIX[level].match(text)
        if m:
            expect = make_prefix(level, counters[level], m.group(0)).strip()
            if re.sub(r'\s', '', m.group(0)) != re.sub(r'\s', '', expect):
                items.append({'kind': '标题编号不连续', 'where': '标题“%s”' % text[:24], 'text': '这里应该是“%s”，上一个同级标题是“%s”' % (expect, last[:20] or '（无）')})
                nums = re.findall(r'\d+', m.group(0))
                counters[level] = int(nums[0]) if nums else counters[level]
        last = text
    if not headings:
        items.append({'kind': '没有标题', 'where': '全文', 'text': '没有识别出任何标题，目录无法生成'})

    if not re.search(r'<w:instrText[^>]*>[^<]*TOC\b', doc):
        info.append({'kind': '没有目录', 'where': '全文', 'text': '文档里没有自动目录。从模块库拼装的稿子会自动带目录；自己上传的稿子请在 Word 里插入目录。'})

    # 图片：引用的每张图都要真的在文件里
    missing = sorted({r for r in re.findall(r'\br:(?:embed|pict)="([^"]+)"', doc)
                      if r not in rels or ('TargetMode="External"' not in rels[r] and 'word/' + vi.attr(rels[r], 'Target') not in names)})
    if missing:
        items.append({'kind': '图片缺失', 'where': '全文', 'text': '有 %d 处图片在文件里找不到（%s）' % (len(missing), '、'.join(missing[:5]))})

    # 待填空白、重复段落：只提醒
    blanks, seen, dup = [], {}, []
    for s, e, xml, _ in para_iter(doc):
        text = plain(xml).strip()
        if BLANK.search(text):
            blanks.append(text[:30])
        if len(text) >= 60:
            key = hashlib.md5(text.encode('utf-8')).hexdigest()
            seen[key] = seen.get(key, 0) + 1
            if seen[key] == 2:
                dup.append(text[:30])
    if blanks:
        info.append({'kind': '待填空白', 'where': '%d 处' % len(blanks), 'text': '有下划线空白或占位符，请确认是留给签字盖章的还是漏填：' + '；'.join(blanks[:6])})
    if dup:
        info.append({'kind': '重复段落', 'where': '%d 段' % len(dup), 'text': '下面这些长段落在文中出现了不止一次，请确认不是拼装时取重了：' + '；'.join(dup[:6])})
    return {'total': len(items), 'items': items, 'info': info, 'headings': headings}
