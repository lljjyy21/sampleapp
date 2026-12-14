# -*- coding: utf-8 -*-
"""按新版 VI 检查并统一 Word 标书格式。只用 Python 标准库。

两个入口：
  check(docx路径)            -> 偏差报告（不改文件）
  unify(源路径, 目标路径, …) -> 生成按 VI 统一后的新文件，并返回报告

统一时只改“长相”（样式、字体、颜色、页边距、页眉页脚、表格线），
不改任何文字、表格结构和图片；改完会自动核对文字前后一致。
VI 的全部数值在 VI规范/新版VI.json，改 VI 只改那一个文件。
"""
import json, os, re, zipfile, hashlib
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
VI_DIR = os.path.join(HERE, '..', 'VI规范')
W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
REL_T = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
CT = 'application/vnd.openxmlformats-officedocument.wordprocessingml.'
SYMBOL_FONTS = {'wingdings', 'wingdings 2', 'wingdings 3', 'symbol', 'webdings', 'mt extra', 'cambria math'}
NOT_DOCX = '不是有效的 Word 文档（.docx）。老的 .doc 文件请先用 Word 另存为 .docx 再试。'
VISIBLE = re.compile(r'<w:(?:top|left|bottom|right|insideH|insideV) [^>]*w:val="(?!nil|none)\w+"')


def load_vi(path=None):
    with open(path or os.path.join(VI_DIR, '新版VI.json'), encoding='utf-8') as f:
        return json.load(f)


# ---------- 小工具：按层级切 XML 片段（不依赖 XML 库，保持原文一字不动） ----------

def match_close(s, start, tag):
    """s[start] 处是 <w:tag ...> 开标签，返回对应闭标签之后的位置。"""
    pat = re.compile(r'<w:%s(?=[\s>/])[^>]*?(/?)>|</w:%s>' % (tag, tag))
    depth = 0
    for m in pat.finditer(s, start):
        if m.group(0).startswith('</'):
            depth -= 1
        elif m.group(1) != '/':
            depth += 1
        if depth == 0:
            return m.end()
    raise ValueError('XML 结构不完整：' + tag)


def children(inner):
    """把一个元素的内部切成顶层子元素列表 [(标签名, 原文)]。"""
    out, pos = [], 0
    pat = re.compile(r'<([\w:]+)(?=[\s>/])[^>]*?(/?)>')
    while True:
        m = pat.search(inner, pos)
        if not m:
            return out
        tag = m.group(1)
        if m.group(2) == '/':
            end = m.end()
        else:
            depth, end = 0, None
            for mm in re.finditer(r'<%s(?=[\s>/])[^>]*?(/?)>|</%s>' % (tag, tag), inner[m.start():]):
                if mm.group(0).startswith('</'):
                    depth -= 1
                elif mm.group(1) != '/':
                    depth += 1
                if depth == 0:
                    end = m.start() + mm.end()
                    break
            if end is None:
                raise ValueError('XML 结构不完整：' + tag)
        out.append((tag, inner[m.start():end]))
        pos = end


def text_of(xml):
    return ''.join(re.findall(r'<w:t(?:\s[^>]*)?>([^<]*)</w:t>', xml))


def attr(xml, name):
    m = re.search(r'\b%s="([^"]*)"' % re.escape(name), xml)
    return m.group(1) if m else None


# ---------- 生成 VI 样式、页眉页脚 ----------

def fonts_xml(font):
    return '<w:rFonts w:ascii="%s" w:hAnsi="%s" w:eastAsia="%s" w:cs="%s"/>' % ((font,) * 4)


def style_xml(vi, st, sid, normal_id):
    name = st['name']
    ppr = ''
    if st.get('keep_next') or 'outline' in st:
        ppr += '<w:keepNext/>'
    sp = ''.join(' w:%s="%s"' % (k, st[k]) for k in ('before', 'after') if k in st)
    if 'line' in st:
        sp += ' w:line="%s" w:lineRule="auto"' % st['line']
    if sp:
        ppr += '<w:spacing%s/>' % sp
    if name not in ('Normal', 'header', 'footer'):
        ppr += '<w:ind w:left="%s" w:firstLine="%s"/>' % (st.get('left', 0), st.get('first_line', 0))
    if st.get('align'):
        ppr += '<w:jc w:val="%s"/>' % st['align']
    if 'outline' in st:
        ppr += '<w:outlineLvl w:val="%s"/>' % st['outline']
    rpr = fonts_xml(vi['font']) + ('<w:b/><w:bCs/>' if st.get('bold') else '<w:b w:val="0"/>') + '<w:i w:val="0"/>'
    rpr += '<w:color w:val="%s"/><w:sz w:val="%s"/><w:szCs w:val="%s"/>' % (st['color'], st['size'], st['size'])
    head = '<w:style w:type="paragraph"%s w:styleId="%s"><w:name w:val="%s"/>' % (
        ' w:default="1"' if name == 'Normal' else ('' if name.split(' ')[0] in ('heading', 'toc', 'header', 'footer') else ' w:customStyle="1"'),
        sid, name)
    if name != 'Normal':
        head += '<w:basedOn w:val="%s"/><w:next w:val="%s"/>' % (normal_id, sid if name.startswith(('toc', '标书-表')) else normal_id)
    return head + '<w:qFormat/><w:pPr>%s</w:pPr><w:rPr>%s</w:rPr></w:style>' % (ppr, rpr)


def run(vi, text, color, size, bold=False, spacing=None):
    rpr = fonts_xml(vi['font']) + ('<w:b/>' if bold else '<w:b w:val="0"/>') + '<w:color w:val="%s"/><w:sz w:val="%s"/>' % (color, size)
    if spacing:
        rpr += '<w:spacing w:val="%s"/>' % spacing
    return '<w:r><w:rPr>%s</w:rPr>%s</w:r>' % (rpr, text)


def field(vi, code, color, size, bold=False):
    f = lambda t: run(vi, t, color, size, bold)
    return (f('<w:fldChar w:fldCharType="begin"/>') + f('<w:instrText xml:space="preserve">%s</w:instrText>' % code)
            + f('<w:fldChar w:fldCharType="separate"/>') + f('<w:t>1</w:t>') + f('<w:fldChar w:fldCharType="end"/>'))


def t(text):
    return '<w:t xml:space="preserve">%s</w:t>' % escape(text)


def header_footer_parts(vi, meta, ids, text_width, heading_level):
    c = vi['colors']
    root = ' xmlns:w="%s" xmlns:r="%s"' % (W_NS, R_NS)
    tabs = '<w:tabs><w:tab w:val="clear" w:pos="4153"/><w:tab w:val="clear" w:pos="8306"/><w:tab w:val="right" w:pos="%d"/></w:tabs>' % text_width
    right = ''
    if meta.get('auto_chapter') and heading_level:  # 页眉右侧自动显示当前所在的最高一级标题（仅 Word 支持）
        right = '<w:r><w:tab/></w:r>' + field(vi, 'STYLEREF %d' % heading_level, c['gray'], 17).replace('<w:t>1</w:t>', '<w:t></w:t>')
    elif meta.get('part') or meta.get('doc_name'):
        right = '<w:r><w:tab/></w:r>' + run(vi, t(meta.get('part') or meta['doc_name']), c['gray'], 17)
    head = ('<w:p><w:pPr><w:pStyle w:val="%s"/>%s<w:pBdr><w:bottom w:val="single" w:sz="4" w:space="6" w:color="%s"/></w:pBdr></w:pPr>'
            % (ids['header'], tabs, c['line'])
            + run(vi, t('▍'), c['gold'], 18, True) + run(vi, t(vi['header']['brand']), c['ink'], 18, True, 60)
            + run(vi, t('　｜　' + meta.get('project', '')), c['gray'], 17) + right + '</w:p>')
    line2 = '　·　'.join(x for x in (meta.get('company') or vi['company'], meta.get('doc_name', ''), meta.get('copy', '')) if x)
    foot = ('<w:p><w:pPr><w:pStyle w:val="%s"/>%s<w:pBdr><w:top w:val="single" w:sz="6" w:space="6" w:color="%s"/></w:pBdr></w:pPr>'
            % (ids['footer'], tabs, c['gold'])
            + run(vi, t(vi['footer']['slogan']), c['gold'], 17, True, 30) + run(vi, t('　' + vi['footer']['slogan_en']), c['gray'], 14, True, 60)
            + '<w:r><w:tab/></w:r>' + field(vi, 'PAGE', c['gold'], 24, True) + run(vi, t(' / '), c['gray'], 17)
            + field(vi, 'NUMPAGES', c['gray'], 17) + '</w:p>'
            + '<w:p><w:pPr><w:pStyle w:val="%s"/><w:spacing w:before="20"/></w:pPr>%s</w:p>' % (ids['footer'], run(vi, t(line2), c['gray'], 14)))
    blank_h = '<w:p><w:pPr><w:pStyle w:val="%s"/></w:pPr></w:p>' % ids['header']
    blank_f = '<w:p><w:pPr><w:pStyle w:val="%s"/></w:pPr></w:p>' % ids['footer']
    xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    return {
        'word/vi_header.xml': xml + '<w:hdr%s>%s</w:hdr>' % (root, head),
        'word/vi_footer.xml': xml + '<w:ftr%s>%s</w:ftr>' % (root, foot),
        'word/vi_header_blank.xml': xml + '<w:hdr%s>%s</w:hdr>' % (root, blank_h),
        'word/vi_footer_blank.xml': xml + '<w:ftr%s>%s</w:ftr>' % (root, blank_f),
    }


# ---------- 读懂原文档里的样式 ----------

def read_styles(styles):
    """返回 {styleId: {'name','based','outline','xml'}}。"""
    out = {}
    for m in re.finditer(r'<w:style\s[^>]*>.*?</w:style>', styles, re.S):
        x = m.group(0)
        sid = attr(x[:x.index('>')], 'w:styleId')
        nm = re.search(r'<w:name w:val="([^"]*)"', x)
        ol = re.search(r'<w:outlineLvl w:val="(\d+)"', x)
        bo = re.search(r'<w:basedOn w:val="([^"]*)"', x)
        out[sid] = {'name': nm.group(1) if nm else sid, 'based': bo.group(1) if bo else None,
                    'outline': int(ol.group(1)) if ol else None, 'xml': x, 'type': attr(x[:x.index('>')], 'w:type')}
    return out


def canonical(name):
    """把各语言版本 Word 的内置样式名归一：标题 1 -> heading 1，目录 2 -> toc 2。"""
    n = name.strip().lower()
    n = re.sub(r'^标题\s*(\d)$', r'heading \1', n)
    n = re.sub(r'^(?:目录|toc)\s*(\d)$', r'toc \1', n)
    return {'正文': 'normal', '页眉': 'header', '页脚': 'footer'}.get(n, n)


def heading_level(styles, sid, seen=()):
    s = styles.get(sid)
    if not s or sid in seen:
        return None
    m = re.match(r'heading (\d)$', canonical(s['name']))
    if m:
        return int(m.group(1))
    if s['outline'] is not None and s['outline'] < 6:
        return s['outline'] + 1
    return heading_level(styles, s['based'], seen + (sid,)) if s['based'] else None


# ---------- 走一遍正文，记下每个段落和表格所在的位置 ----------

TOK = re.compile(r'<w:(p|tbl|tr|tc|txbxContent)(?=[\s>/])[^>]*?(/?)>|</w:(p|tbl|tr|tc|txbxContent)>')


def walk(doc, start, end):
    paras, tables, stack, box = [], [], [], 0
    for m in TOK.finditer(doc, start, end):
        closing = m.group(0).startswith('</')
        tag = m.group(3) if closing else m.group(1)
        if tag == 'txbxContent':
            box += -1 if closing else (0 if m.group(2) else 1)
            continue
        if box:
            for p in stack:
                if p['tag'] == 'p':
                    p['nested'] = True
            continue
        if not closing:
            cur_tbl = next((x for x in reversed(stack) if x['tag'] == 'tbl'), None)
            node = {'tag': tag, 'start': m.start(), 'open_end': m.end(), 'nested': False}
            if tag == 'p':
                node.update(tbl=cur_tbl, row=len(cur_tbl['rows']) - 1 if cur_tbl else None)
                if m.group(2):
                    node['end'] = m.end(); paras.append(node); continue
            elif tag == 'tbl':
                node.update(rows=[], parent=cur_tbl)
            elif tag == 'tr' and cur_tbl is not None:
                node['cells'] = []; cur_tbl['rows'].append(node)
            elif tag == 'tc' and cur_tbl is not None and cur_tbl['rows']:
                cur_tbl['rows'][-1]['cells'].append(node)
            if m.group(2):
                node['end'] = m.end(); continue
            stack.append(node)
        else:
            while stack:
                node = stack.pop()
                if node['tag'] == tag:
                    break
            else:
                raise ValueError('文档结构异常：多余的 </w:%s>' % tag)
            node['end'] = m.end()
            if tag == 'p':
                paras.append(node)
            elif tag == 'tbl':
                tables.append(node)
    return paras, tables


# ---------- 段落、文字、表格、分节的改写 ----------

KEEP_RUN = ('w:b', 'w:bCs', 'w:u', 'w:strike', 'w:dstrike', 'w:vertAlign', 'w:em')


def clean_rpr(rpr, drop_bold=False):
    """只保留加粗、下划线、上下标等“含义”，字体、字号、颜色交给样式。"""
    inner = rpr[rpr.index('>') + 1:rpr.rindex('</')]
    keep = []
    for tag, x in children(inner):
        if tag == 'w:rFonts':
            f = attr(x, 'w:ascii') or attr(x, 'w:hAnsi') or ''
            if f.lower() in SYMBOL_FONTS:
                keep.append(x)
        elif tag == 'w:rStyle':
            if re.search(r'foot|endnote|annot|脚注|尾注|批注', attr(x, 'w:val') or '', re.I):
                keep.append(x)
        elif tag in KEEP_RUN and not (drop_bold and tag in ('w:b', 'w:bCs')):
            keep.append(x)
    return '<w:rPr>%s</w:rPr>' % ''.join(keep) if keep else ''


def new_sectpr(vi, sect, refs, first_blank, report, keep_margin=False):
    inner = sect[sect.index('>') + 1:sect.rindex('</')] if not sect.endswith('/>') else ''
    kids = dict()
    for tag, x in children(inner):
        kids.setdefault(tag, x)
    p = vi['page']
    sz = kids.get('w:pgSz', '')
    w, h = int(attr(sz, 'w:w') or p['w']), int(attr(sz, 'w:h') or p['h'])
    a4 = abs(max(w, h) - p['h']) < 900 and abs(min(w, h) - p['w']) < 900
    if not a4:
        report['non_a4'] += 1
        pg = sz
    elif w > h:
        pg = '<w:pgSz w:w="%d" w:h="%d" w:orient="landscape"/>' % (p['h'], p['w'])
    else:
        pg = '<w:pgSz w:w="%d" w:h="%d"/>' % (p['w'], p['h'])
    out = '<w:headerReference w:type="default" r:id="%s"/><w:footerReference w:type="default" r:id="%s"/>' % (refs['h'], refs['f'])
    if first_blank:
        out += '<w:headerReference w:type="first" r:id="%s"/><w:footerReference w:type="first" r:id="%s"/>' % (refs['hb'], refs['fb'])
    out += kids.get('w:footnotePr', '') + kids.get('w:endnotePr', '') + kids.get('w:type', '') + pg
    if keep_margin and 'w:pgMar' in kids:
        out += kids['w:pgMar']
    else:
        out += '<w:pgMar w:top="%(top)d" w:right="%(right)d" w:bottom="%(bottom)d" w:left="%(left)d" w:header="%(header)d" w:footer="%(footer)d" w:gutter="0"/>' % p
    out += kids.get('w:pgNumType', '') + kids.get('w:cols', '<w:cols w:space="720"/>')
    out += ('<w:titlePg/>' if first_blank else '') + '<w:docGrid w:linePitch="360"/>'
    return '<w:sectPr>%s</w:sectPr>' % out


def is_layout_table(doc, tbl, styles):
    """没有任何可见边线的表格是排版用的（如签章栏），保持无边线。"""
    x = doc[tbl['start']:tbl['end']]
    if VISIBLE.search(x):
        return False
    st = re.search(r'<w:tblStyle w:val="([^"]*)"', x)
    if st and st.group(1) in styles and VISIBLE.search(styles[st.group(1)]['xml']):
        return False
    return True


def table_edits(vi, doc, tbl, layout, edits):
    tv, pal = vi['table'], set(vi['colors'].values())
    b = lambda side, d: '<w:%s w:val="single" w:sz="%d" w:space="0" w:color="%s"/>' % (side, d['sz'], d['color'])
    m = re.compile(r'<w:tblPr>').match(doc, tbl['open_end'])
    if m and not layout:
        end = match_close(doc, m.start(), 'tblPr')
        kids = dict()
        for tag, x in children(doc[m.end():end - len('</w:tblPr>')]):
            kids.setdefault(tag, x)
        cm = tv['cell_margin']
        kids.update({
            'w:jc': '<w:jc w:val="center"/>',
            'w:tblBorders': '<w:tblBorders>%s%s%s%s%s%s</w:tblBorders>' % (
                b('top', tv['top']), b('left', tv['side']), b('bottom', tv['bottom']), b('right', tv['side']),
                b('insideH', tv['inside']), b('insideV', tv['inside'])),
            'w:tblCellMar': '<w:tblCellMar>%s</w:tblCellMar>' % ''.join(
                '<w:%s w:w="%d" w:type="dxa"/>' % (k, cm[k]) for k in ('top', 'left', 'bottom', 'right')),
        })
        for k in ('w:tblStyle', 'w:tblInd', 'w:shd', 'w:tblCellSpacing'):
            kids.pop(k, None)
        order = ('w:tblpPr', 'w:tblOverlap', 'w:bidiVisual', 'w:tblStyleRowBandSize', 'w:tblStyleColBandSize', 'w:tblW',
                 'w:jc', 'w:tblBorders', 'w:tblLayout', 'w:tblCellMar', 'w:tblLook')
        edits.append((m.start(), end, '<w:tblPr>%s</w:tblPr>' % ''.join(kids[k] for k in order if k in kids)))
    multi = len(tbl['rows']) > 1
    for ri, row in enumerate(tbl['rows']):
        head = multi and ri == 0 and not layout
        if not layout:
            mm = re.compile(r'(?:<w:tblPrEx>.*?</w:tblPrEx>)?(<w:trPr>)', re.S).match(doc, row['open_end'])
            if mm:
                s = mm.start(1); e = match_close(doc, s, 'trPr')
                kids = [x for tag, x in children(doc[mm.end(1):e - len('</w:trPr>')]) if tag not in ('w:cantSplit', 'w:tblHeader')]
            else:
                s = e = row['open_end']; kids = []
            kids.append('<w:cantSplit/>')
            if head:
                kids.append('<w:tblHeader/>')
            edits.append((s, e, '<w:trPr>%s</w:trPr>' % ''.join(kids)))
        for cell in row['cells']:
            mm = re.compile(r'<w:tcPr>').match(doc, cell['open_end'])
            if mm:
                s = mm.start(); e = match_close(doc, s, 'tcPr')
                kids = children(doc[mm.end():e - len('</w:tcPr>')])
            else:
                s = e = cell['open_end']; kids = []
            d = dict()
            for tag, x in kids:
                d.setdefault(tag, x)
            if not layout:
                d.pop('w:tcBorders', None)
                d.setdefault('w:vAlign', '<w:vAlign w:val="center"/>')
            fill = (attr(d.get('w:shd', ''), 'w:fill') or '').upper()
            if head:
                d['w:shd'] = '<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % tv['header_fill']
            elif fill and fill not in pal:
                d.pop('w:shd', None)
            order = ('w:cnfStyle', 'w:tcW', 'w:gridSpan', 'w:hMerge', 'w:vMerge', 'w:tcBorders', 'w:shd', 'w:noWrap',
                     'w:tcMar', 'w:textDirection', 'w:tcFitText', 'w:vAlign', 'w:hideMark')
            new = ''.join(d[k] for k in order if k in d)
            edits.append((s, e, '<w:tcPr>%s</w:tcPr>' % new if new else ''))


CN = '一二三四五六七八九十百'
GUESS = [(1, re.compile(r'^第[%s\d]+(部分|篇|卷)' % CN)), (2, re.compile(r'^(第[%s\d]+[章节]|[%s]+、)' % (CN, CN))),
         (3, re.compile(r'^[（(][%s]+[）)]' % CN))]


def classify(p, x, ppr_kids, styles, ids, layout, vi, guess, report):
    """决定一个段落该用哪个 VI 样式。返回 (样式名, 对齐覆盖或None, 是否去掉加粗)。"""
    sid = attr(ppr_kids.get('w:pStyle', ''), 'w:val')
    name = canonical(styles[sid]['name']) if sid in styles else ''
    jc = attr(ppr_kids.get('w:jc', ''), 'w:val')
    text = text_of(x).strip()
    has_pic = '<w:drawing' in x or '<w:pict' in x or '<w:object' in x
    if re.match(r'toc \d$', name):
        return name, None, False
    if name.startswith('标书-') and name in ids:
        return name, None, False
    lvl = heading_level(styles, sid) if sid else None
    if lvl is None and 'w:outlineLvl' in ppr_kids:
        o = int(attr(ppr_kids['w:outlineLvl'], 'w:val') or 9)
        lvl = o + 1 if o < 6 else None
    if lvl and lvl <= 6 and p['tbl'] is None:
        return 'heading %d' % lvl, None, True
    if p['tbl'] is not None:
        if has_pic and not text:
            return '标书-图片', None, False
        if layout:
            return '标书-表格', {'both': 'left', 'distribute': 'left'}.get(jc, jc or 'left'), False
        if p['row'] == 0 and len(p['tbl']['rows']) > 1:
            return '标书-表头', None, True
        if jc == 'right':
            return '标书-表格', 'right', False
        return '标书-表格', ('left' if len(text) > vi['table']['long_text_left'] else None), False
    if has_pic and not text:
        return '标书-图片', None, False
    if re.match(r'^[图圖]\s*[\d%s]' % CN, text) and len(text) < 60:
        return '标书-图题', None, False
    if re.match(r'^表\s*[\d%s]' % CN, text) and len(text) < 60:
        return '标书-表题', None, False
    if re.match(r'^(注|备注|说明)\s*[:：]', text):
        return '标书-注释', None, False
    if jc == 'right':
        return '标书-签章', None, False
    runs = re.findall(r'<w:r[ >].*?</w:r>', x, re.S)
    bold = bool(runs) and all(re.search(r'<w:b(?: w:val="(?:1|true|on)")?/>', r) for r in runs if '<w:t' in r)
    if guess and text and len(text) <= 40 and (bold or jc == 'center'):
        for lvl, pat in GUESS:
            if pat.match(text):
                report['guessed_headings'].append(text[:30])
                return 'heading %d' % lvl, None, True
    if jc == 'center' and text and len(text) <= 40:
        return ('标书-标题', None, True) if bold else ('标书-正文', 'center', False)
    return '标书-正文', None, False


def already_vi(vi, x):
    pal = {c.upper() for c in vi['colors'].values()}
    ok_fonts = {f.lower() for f in vi['allowed_fonts']}
    return (all(f.lower() in ok_fonts for f in re.findall(r'w:(?:eastAsia|ascii|hAnsi)="([^"]+)"', x))
            and all(c.upper() in pal or c == 'auto' for c in re.findall(r'<w:color w:val="(\w+)"', x))
            and all(int(z) in vi['sizes'] for z in re.findall(r'<w:sz w:val="(\d+)"', x))
            and '<w:sectPr' not in x)


def transform_body(vi, doc, styles, ids, refs, meta, report):
    b0 = doc.index('<w:body>') + len('<w:body>')
    b1 = doc.rindex('</w:body>')
    paras, tables = walk(doc, b0, b1)
    edits = []
    # 分节：页边距、纸张、页眉页脚
    first, cover_end = True, 0
    keep_cover = meta.get('cover') == 'keep'
    for m in re.finditer(r'<w:sectPr(?=[\s>/])[^>]*?(?:/>|>.*?</w:sectPr>)', doc[b0:b1], re.S):
        blank = first and keep_cover
        edits.append((b0 + m.start(), b0 + m.end(), new_sectpr(vi, m.group(0), refs, blank, report, keep_margin=blank)))
        if blank:
            cover_end = b0 + m.start()   # 第一节是已有封面：内容保持原样，只去掉页眉页脚
        first = False
        report['sections'] += 1
    if keep_cover and report['sections'] < 2:
        raise ValueError('选择了“保留原封面”，但文档没有分节，无法判断封面到哪里结束。请在封面末尾插入“分节符（下一页）”后重试。')
    sect_spans = [(s, e) for s, e, _ in edits]
    layouts = {}
    paras = [p for p in paras if p['end'] > cover_end or p['start'] <= cover_end < p['end']]
    ok_fonts = {f.lower() for f in vi['allowed_fonts']}
    for m in re.finditer(r'<w:rFonts [^>]*/>', doc[b0:cover_end]):   # 保留的封面：版式不动，只把 VI 以外的字体换掉
        if any(f.lower() not in ok_fonts for f in re.findall(r'w:(?:eastAsia|ascii|hAnsi)="([^"]+)"', m.group(0))):
            edits.append((b0 + m.start(), b0 + m.end(), fonts_xml(vi['font'])))
    for tbl in tables:
        if tbl['end'] <= cover_end:
            continue
        layouts[id(tbl)] = is_layout_table(doc, tbl, styles)
        table_edits(vi, doc, tbl, layouts[id(tbl)], edits)
        report['layout_tables' if layouts[id(tbl)] else 'data_tables'] += 1
    has_headings = any(heading_level(styles, s) for s in set(re.findall(r'<w:pStyle w:val="([^"]*)"', doc)))
    used_levels = set()
    for p in paras:
        x = doc[p['start']:p['end']]
        m = re.compile(r'<w:pPr>').match(doc, p['open_end']) if not x.endswith('/>') else None
        if m:
            ppr_s, ppr_e = m.start(), match_close(doc, m.start(), 'pPr')
            kid_list = children(doc[m.end():ppr_e - len('</w:pPr>')])
        else:
            ppr_s = ppr_e = p['open_end']; kid_list = []
        kids = dict()
        for tag, kx in kid_list:
            kids.setdefault(tag, kx)
        layout = layouts.get(id(p['tbl']), False) if p['tbl'] is not None else False
        if p['start'] < cover_end:   # 封面最后一个段落：只带着分节走，其余不动
            continue
        sid = attr(kids.get('w:pStyle', ''), 'w:val')
        if sid in styles and canonical(styles[sid]['name']).startswith(('标书-', 'toc ')) and already_vi(vi, x):
            name = canonical(styles[sid]['name'])   # 已经按 VI 排好的段落原样保留（含作者的微调）
            report['styles'][name] = report['styles'].get(name, 0) + 1
            report['kept'] += 1
            continue
        style, jc, drop_bold = classify(p, x, kids, styles, ids, layout, vi, not has_headings, report)
        report['styles'][style] = report['styles'].get(style, 0) + 1
        if style.startswith('heading'):
            used_levels.add(int(style[-1]))
        new = '<w:pStyle w:val="%s"/>' % ids[style]
        for k in ('w:keepNext', 'w:keepLines', 'w:pageBreakBefore', 'w:numPr'):
            new += kids.get(k, '')
        if style.startswith('toc'):
            new += kids.get('w:tabs', '')
        if jc:
            new += '<w:jc w:val="%s"/>' % jc
        sect = kids.get('w:sectPr')
        if sect:  # 分节已在上面单独改写，这里原样带回（稍后由分节那条修改覆盖）
            for s, e in sect_spans:
                if ppr_s <= s and e <= ppr_e:
                    new += next(r for a, b_, r in edits if a == s and b_ == e)
                    edits[:] = [t_ for t_ in edits if not (t_[0] == s and t_[1] == e)]
                    break
        if x.endswith('/>'):
            edits.append((p['start'], p['end'], '<w:p><w:pPr>%s</w:pPr></w:p>' % new))
            continue
        edits.append((ppr_s, ppr_e, '<w:pPr>%s</w:pPr>' % new))
        if p['nested']:
            report['textbox_paragraphs'] += 1
            continue
        for mm in re.finditer(r'<w:rPr>.*?</w:rPr>', doc[ppr_e:p['end']], re.S):
            if 'rPrChange' in mm.group(0):
                continue
            cleaned = clean_rpr(mm.group(0), drop_bold)
            if cleaned != mm.group(0):
                edits.append((ppr_e + mm.start(), ppr_e + mm.end(), cleaned))
                report['runs_cleaned'] += 1
    edits.sort()
    out, pos = [], 0
    for s, e, r in edits:
        if s < pos:
            raise ValueError('内部错误：修改区间重叠')
        out.append(doc[pos:s]); out.append(r); pos = e
    out.append(doc[pos:])
    report['paragraphs'] = len(paras)
    new = ''.join(out)
    body_at = new.index('<w:body>')
    new, report['symbols_replaced'] = replace_symbols(vi, new, new.index('<w:sectPr', body_at) if keep_cover else body_at)
    return new, (min(used_levels) if used_levels else None)


FILLED = '■'


def paired_free_symbols(vi, doc):
    """正文里应当替换而没替换的复选框符号。"""
    chars = '[%s]' % re.escape(''.join(vi['symbols']))
    return [c for para in re.findall(r'<w:p[ >].*?</w:p>', doc, re.S) for c in re.findall(chars, text_of(para)) if FILLED not in text_of(para)]


def replace_symbols(vi, doc, start):
    """把 □ ☑ 等复选框换成两个系统都自带的符号字体。返回 (新文档, 替换处数)。"""
    table = vi.get('symbols') or {}
    if not table:
        return doc, 0
    chars = re.compile('[%s]' % re.escape(''.join(table)))
    count = 0

    def one(m):
        nonlocal count
        if not chars.search(m.group(2)):
            return m.group(0)
        p_at = max(doc.rfind('<w:p>', 0, m.start()), doc.rfind('<w:p ', 0, m.start()))
        if FILLED in text_of(doc[p_at:doc.find('</w:p>', m.start())]):   # 与 ■ 成对使用的 □（如“■ 正本 □ 副本”）保持同一字体
            return m.group(0)
        run_at = max(doc.rfind('<w:r>', 0, m.start()), doc.rfind('<w:r ', 0, m.start()))
        between = doc[run_at:m.start()]
        if run_at < start or '</w:r>' in between:   # 找不到所属的那段文字（极少见），保持原样
            return m.group(0)
        pr = re.search(r'<w:rPr>.*?</w:rPr>', between, re.S)
        pr = pr.group(0) if pr and 'rPrChange' not in pr.group(0) else ''
        out, pos = [], 0
        for c in chars.finditer(m.group(2)):
            if c.start() > pos:
                out.append('<w:t xml:space="preserve">%s</w:t>' % m.group(2)[pos:c.start()])
            out.append('</w:r><w:r>%s<w:sym w:font="%s" w:char="%s"/></w:r><w:r>%s' % (pr, vi['symbol_font'], table[c.group(0)], pr))
            pos = c.end()
            count += 1
        if pos < len(m.group(2)):
            out.append('<w:t xml:space="preserve">%s</w:t>' % m.group(2)[pos:])
        return ''.join(out)

    body = re.sub(r'<w:t(\s[^>]*)?>([^<]*)</w:t>', lambda m: one(m) if m.start() >= start else m.group(0), doc)
    return body, count


def without_symbols(vi, text):
    return re.sub('[%s]' % re.escape(''.join(vi.get('symbols') or {'\x00': 0})), '', text)


def build_cover(vi, meta, image_rid, refs):
    with open(os.path.join(VI_DIR, '封面.xml'), encoding='utf-8') as f:
        c = f.read()
    original = meta.get('copy', '正本') != '副本'
    values = {'项目名称': meta.get('project', ''), '文件名称': meta.get('doc_name', '投标文件'), '副标题': meta.get('subtitle', ''),
              '项目编号': meta.get('project_no', ''), '公司': meta.get('company') or vi['company'],
              '主体': meta.get('party', '投标人'), '日期': meta.get('date', ''),
              '正本框': '■' if original else '□', '副本框': '□' if original else '■', '封面图': image_rid,
              '页脚引用': '<w:headerReference w:type="default" r:id="%s"/><w:footerReference w:type="default" r:id="%s"/>' % (refs['hb'], refs['fb'])}
    for k, v in values.items():
        c = c.replace('{{%s}}' % k, v if k in ('封面图', '页脚引用') else escape(v))
    return c


def add_rel(rels, rid, typ, target):
    if 'Id="%s"' % rid in rels:
        return rels
    return rels.replace('</Relationships>', '<Relationship Id="%s" Type="%s%s" Target="%s"/></Relationships>' % (rid, REL_T, typ, target))


def unify(src, dst, meta=None, vi=None):
    """按 VI 统一 src，写到 dst。meta: project, doc_name, part, copy, company, auto_chapter, cover(none|keep|add), 以及封面字段。"""
    vi = vi or load_vi()
    meta = dict(meta or {})
    report = {'sections': 0, 'data_tables': 0, 'layout_tables': 0, 'runs_cleaned': 0, 'textbox_paragraphs': 0,
              'non_a4': 0, 'kept': 0, 'styles': {}, 'guessed_headings': [], 'notes': []}
    if not zipfile.is_zipfile(src):
        raise ValueError(NOT_DOCX)
    with zipfile.ZipFile(src) as zin:
        names = set(zin.namelist())
        need = ('word/document.xml', 'word/styles.xml', '[Content_Types].xml', 'word/_rels/document.xml.rels')
        if not all(n in names for n in need):
            raise ValueError(NOT_DOCX)
        rd = lambda n: zin.read(n).decode('utf-8')
        doc, styles_xml, ctypes, rels = rd(need[0]), rd(need[1]), rd(need[2]), rd(need[3])
        before = text_of(doc)
        counts = lambda d: (d.count('<w:tbl>'), len(re.findall(r'<w:tr[ >]', d)), len(re.findall(r'<w:tc[ >]', d)), d.count('<w:drawing'))
        before_counts = counts(doc)

        # 样式表：已有的内置样式沿用原编号，没有的新建
        styles = read_styles(styles_xml)
        by_name = {canonical(s['name']): sid for sid, s in styles.items() if s['type'] == 'paragraph'}
        ids, new_styles = {}, {}
        normal_id = by_name.get('normal', 'Normal')
        for st in vi['styles']:
            key = canonical(st['name'])
            sid = by_name.get(key) or st.get('id') or st['name']
            if sid in styles and key not in by_name:  # 编号被别的样式占用
                sid = 'VI' + hashlib.md5(st['name'].encode()).hexdigest()[:8]
            ids[st['name'] if st['name'].startswith('标书-') else key] = sid
            new_styles[sid] = style_xml(vi, st, sid, normal_id)
        for sid, x in new_styles.items():
            if sid in styles:
                styles_xml = styles_xml.replace(styles[sid]['xml'], x)
            else:
                styles_xml = styles_xml.replace('</w:styles>', x + '</w:styles>')
        defaults = ('<w:docDefaults><w:rPrDefault><w:rPr>%s<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="en-US" w:eastAsia="zh-CN" w:bidi="ar-SA"/></w:rPr></w:rPrDefault>'
                    '<w:pPrDefault><w:pPr><w:spacing w:after="200" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>' % fonts_xml(vi['font']))
        if '<w:docDefaults>' in styles_xml:
            styles_xml = re.sub(r'<w:docDefaults>.*?</w:docDefaults>', lambda m: defaults, styles_xml, count=1, flags=re.S)
        else:
            styles_xml = re.sub(r'(<w:styles[^>]*>)', lambda m: m.group(1) + defaults, styles_xml, count=1)

        refs = {'h': 'rIdViHeader', 'f': 'rIdViFooter', 'hb': 'rIdViHeaderBlank', 'fb': 'rIdViFooterBlank'}
        if '<w:sectPr' not in doc[doc.rindex('</w:p>') if '</w:p>' in doc else 0:]:
            doc = doc.replace('</w:body>', '<w:sectPr/></w:body>')
        doc, top_level = transform_body(vi, doc, styles, ids, refs, meta, report)
        kept_symbols = len(without_symbols(vi, before)) + report['symbols_replaced'] + sum(text_of(doc).count(c) for c in vi.get('symbols', {}))
        if without_symbols(vi, text_of(doc)) != without_symbols(vi, before) or kept_symbols != len(before) or counts(doc) != before_counts:
            raise ValueError('统一后文字或表格结构与原稿不一致，已放弃输出。请把该文件交给开发人员排查。')
        report['content_unchanged'] = True

        extra = {}
        if meta.get('cover') == 'add':
            rels = add_rel(rels, 'rIdViCover', 'image', 'media/vi_cover.png')
            with open(os.path.join(VI_DIR, '封面底图.png'), 'rb') as f:
                extra['word/media/vi_cover.png'] = f.read()
            if 'Extension="png"' not in ctypes:
                ctypes = ctypes.replace('</Types>', '<Default Extension="png" ContentType="image/png"/></Types>')
            head = doc[:doc.index('>', doc.index('<w:document')) + 1]
            add_ns = ''.join(' xmlns:%s="%s"' % (k, v) for k, v in (
                ('wp', 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing'), ('r', R_NS)) if 'xmlns:%s=' % k not in head)
            if add_ns:
                doc = doc.replace(head, head[:-1] + add_ns + '>', 1)
            doc = doc.replace('<w:body>', '<w:body>' + build_cover(vi, meta, 'rIdViCover', refs), 1)
        p = vi['page']
        parts = header_footer_parts(vi, meta, ids, p['w'] - p['left'] - p['right'], top_level)
        for rid, typ, target in ((refs['h'], 'header', 'vi_header.xml'), (refs['f'], 'footer', 'vi_footer.xml'),
                                 (refs['hb'], 'header', 'vi_header_blank.xml'), (refs['fb'], 'footer', 'vi_footer_blank.xml')):
            rels = add_rel(rels, rid, typ, target)
            if '/word/' + target not in ctypes:
                ctypes = ctypes.replace('</Types>', '<Override PartName="/word/%s" ContentType="%s%s+xml"/></Types>' % (target, CT, typ))
        extra.update({k: v.encode('utf-8') for k, v in parts.items()})
        extra.update({need[0]: doc.encode('utf-8'), need[1]: styles_xml.encode('utf-8'), need[2]: ctypes.encode('utf-8'), need[3]: rels.encode('utf-8')})
        if 'word/numbering.xml' in names:  # 编号文字的颜色、字体也交给样式
            num = rd('word/numbering.xml')
            extra['word/numbering.xml'] = re.sub(r'<w:rPr>.*?</w:rPr>', lambda m: clean_rpr(m.group(0)), num, flags=re.S).encode('utf-8')
        if 'word/settings.xml' in names:  # 让 Word 打开时刷新目录和页码
            st = rd('word/settings.xml')
            if '<w:updateFields' not in st:
                st = re.sub(r'(<w:settings[^>]*>)', lambda m: m.group(1) + '<w:updateFields w:val="true"/>', st, count=1)
            extra['word/settings.xml'] = st.encode('utf-8')

        tmp = dst + '.part'
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                if info.filename in extra:
                    continue
                img = info.filename.lower().endswith(('.jpg', '.jpeg', '.png', '.gif'))
                out = zipfile.ZipInfo(info.filename, info.date_time)
                out.compress_type = zipfile.ZIP_STORED if img else zipfile.ZIP_DEFLATED  # 图片已压缩过，直接存
                with zin.open(info) as fi, zout.open(out, 'w', force_zip64=True) as fo:
                    while True:
                        chunk = fi.read(1 << 20)
                        if not chunk:
                            break
                        fo.write(chunk)
            for name, data in extra.items():
                zout.writestr(name, data)
        os.replace(tmp, dst)
    if report['guessed_headings']:
        report['notes'].append('原稿没有使用标题样式，已按“第X章 / 一、 /（一）”等写法推断出 %d 处标题，请人工核对目录。' % len(report['guessed_headings']))
    if report['textbox_paragraphs']:
        report['notes'].append('有 %d 个段落含文本框，文本框内的文字未改动，请在 Word 里人工查看。' % report['textbox_paragraphs'])
    if report.get('symbols_replaced'):
        report['notes'].append('已把 %d 个复选框符号（□ ☑ 等）换成 %s 字体，Windows 和 Mac 显示一致。' % (report['symbols_replaced'], vi['symbol_font']))
    if report['non_a4']:
        report['notes'].append('有 %d 个分节不是 A4 纸，纸张大小保持原样，只统一了页边距。' % report['non_a4'])
    report['notes'].append('用 Word 打开时会提示“是否更新域”，请选“是”，目录和页码才会刷新。')
    report['check'] = check(dst, vi)
    return report


# ---------- 检查 ----------

def check(path, vi=None):
    """返回 {'ok', 'total', 'items': [{'label','count','examples'}]}，total 为 0 即完全符合 VI。"""
    vi = vi or load_vi()
    items = []

    def add(label, found):
        found = list(found)
        if found:
            ex = []
            for f in found:
                if f not in ex:
                    ex.append(f)
                if len(ex) == 5:
                    break
            items.append({'label': label, 'count': len(found), 'examples': ex})

    if not zipfile.is_zipfile(path):
        raise ValueError(NOT_DOCX)
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if 'word/document.xml' not in names or 'word/styles.xml' not in names:
            raise ValueError(NOT_DOCX)
        doc = z.read('word/document.xml').decode('utf-8')
        styles_xml = z.read('word/styles.xml').decode('utf-8')
        footers = [z.read(n).decode('utf-8') for n in names if re.match(r'word/[\w]*footer\w*\.xml$', n)]
    styles = read_styles(styles_xml)
    by_name = {canonical(s['name']): s for s in styles.values() if s['type'] == 'paragraph'}
    bad = []
    for st in vi['styles']:
        s = by_name.get(canonical(st['name']))
        if not s:
            bad.append(st['name'] + '（缺少）'); continue
        x = s['xml']
        if st['name'] in ('header', 'footer'):
            continue
        if (attr(re.search(r'<w:rFonts[^>]*/>', x).group(0) if '<w:rFonts' in x else '', 'w:eastAsia') != vi['font']
                or not re.search(r'<w:sz w:val="%d"/>' % st['size'], x)
                or (st['name'] != 'Normal' and not re.search(r'<w:color w:val="%s"/>' % st['color'], x, re.I))):
            bad.append(st['name'] + '（字体、字号或颜色不符）')
    add('样式定义与 VI 不符', bad)
    allowed_styles = {canonical(st['name']) for st in vi['styles']}
    add('段落使用了 VI 以外的样式', (styles[s]['name'] if s in styles else s for s in re.findall(r'<w:pStyle w:val="([^"]*)"', doc)
                           if canonical(styles[s]['name'] if s in styles else s) not in allowed_styles))
    fonts_ok = {f.lower() for f in vi['allowed_fonts']}
    add('文字直接指定了 VI 以外的字体', (f for f in re.findall(r'w:(?:eastAsia|ascii|hAnsi)="([^"]+)"', doc) if f.lower() not in fonts_ok))
    pal = {c.upper() for c in vi['colors'].values()}
    add('文字颜色不在 VI 色板内', ('#' + c for c in re.findall(r'<w:color w:val="(\w+)"', doc) if c.upper() not in pal and c != 'auto'))
    add('底色不在 VI 色板内', ('#' + c for c in re.findall(r'<w:shd [^>]*w:fill="(\w+)"', doc) if c.upper() not in pal | {'FFFFFF'} and c != 'auto'))
    add('边线颜色不在 VI 色板内', ('#' + c if c != 'auto' else '黑色（自动）' for c in re.findall(
        r'<w:(?:top|bottom|left|right|insideH|insideV) (?=[^>]*w:val="(?!nil|none))[^>]*w:color="(\w+)"', doc) if c.upper() not in pal))
    add('表格沿用了旧的表格样式', re.findall(r'<w:tblStyle w:val="([^"]*)"', doc))
    if vi.get('symbols'):
        add('复选框符号没有用两个系统通用的字体', paired_free_symbols(vi, doc))
    sizes = set(vi['sizes'])
    add('字号不在 VI 字号表内', ('%g 磅' % (int(s) / 2) for s in re.findall(r'<w:sz w:val="(\d+)"', doc) if int(s) not in sizes))
    pages = [vi['page']] + vi.get('page_alt', [])
    keys = ('top', 'right', 'bottom', 'left', 'header', 'footer')
    margins = re.findall(r'<w:pgMar [^>]*/>', doc)
    add('页边距与 VI 不符', ('上%s 右%s 下%s 左%s' % tuple(attr(m, 'w:' + k) for k in keys[:4]) for m in margins
                       if not any(all(str(pg[k]) == attr(m, 'w:' + k) for k in keys) for pg in pages)))
    if not margins:
        add('页边距与 VI 不符', ['文档没有页面设置'])
    if not any(vi['footer']['slogan'] in text_of(f) for f in footers):
        add('页脚不是 VI 页脚', ['未找到“%s”' % vi['footer']['slogan']])
    total = sum(i['count'] for i in items)
    return {'ok': total == 0, 'total': total, 'items': items}


# ---------- 生成一份 VI 标准模板（放进模板库，新标书从它开始写） ----------

def make_template(dst, meta=None, vi=None):
    vi = vi or load_vi()
    ns = 'xmlns:w="%s" xmlns:r="%s"' % (W_NS, R_NS)
    sid = lambda st: st.get('id') or st['name']
    P = lambda style, text: '<w:p><w:pPr><w:pStyle w:val="%s"/></w:pPr><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % (style, escape(text))
    tc = lambda style, text, w: '<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/></w:tcPr>%s</w:tc>' % (w, P(style, text))
    row = lambda style, cells: '<w:tr>%s</w:tr>' % ''.join(tc(style, c, w) for c, w in zip(cells, (1200, 4985, 3000)))
    grid = '<w:tblPr><w:tblW w:w="9185" w:type="dxa"/><w:tblBorders><w:top w:val="single" w:sz="4" w:color="auto"/></w:tblBorders><w:tblLayout w:type="fixed"/></w:tblPr>'
    body = (P('标书-部分号', 'PART 01') + P('Heading1', '第一部分：商务部分（一级标题）')
            + P('标书-章号', '01') + P('Heading2', '一、章标题（二级标题）')
            + P('标书-正文', '正文用“标书-正文”样式：思源黑体 10.5 磅，首行缩进两字，两端对齐。写新内容时只选样式，不要手动改字体、字号和颜色。')
            + P('Heading3', '（一）节标题（三级标题）') + P('Heading4', '1. 小节标题（四级标题，品牌金）')
            + P('标书-三级', '正文内的小标题用“标书-三级”') + P('标书-要点', '需要强调的要点用“标书-要点”。')
            + P('标书-表题', '表 1 表格标题用“标书-表题”')
            + '<w:tbl>%s%s%s%s</w:tbl>' % (grid, row('标书-表头', ('序号', '内容（表头用“标书-表头”）', '备注')),
                                           row('标书-表格', ('1', '表格文字用“标书-表格”', '')), row('标书-表格', ('2', '', '')))
            + P('标书-注释', '注：注释用“标书-注释”。') + P('标书-图片', '（图片所在段落用“标书-图片”）') + P('标书-图题', '图 1 图片标题用“标书-图题”')
            + P('标书-签章', '投标人：　　　　　　　　（盖单位公章）') + P('标书-签章', '日期：　　年　　月　　日') + '<w:sectPr/>')
    stub = ''.join('<w:style w:type="paragraph"%s w:styleId="%s"><w:name w:val="%s"/></w:style>'
                   % (' w:default="1"' if st['name'] == 'Normal' else '', sid(st), st['name']) for st in vi['styles'])
    pkg = 'http://schemas.openxmlformats.org/package/2006/'
    files = {
        '[Content_Types].xml': '<Types xmlns="%scontent-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="%sdocument.main+xml"/>'
                               '<Override PartName="/word/styles.xml" ContentType="%sstyles+xml"/><Override PartName="/word/settings.xml" ContentType="%ssettings+xml"/></Types>' % (pkg, CT, CT, CT),
        '_rels/.rels': '<Relationships xmlns="%srelationships"><Relationship Id="rId1" Type="%sofficeDocument" Target="word/document.xml"/></Relationships>' % (pkg, REL_T),
        'word/_rels/document.xml.rels': '<Relationships xmlns="%srelationships"><Relationship Id="rId1" Type="%sstyles" Target="styles.xml"/>'
                                        '<Relationship Id="rId2" Type="%ssettings" Target="settings.xml"/></Relationships>' % (pkg, REL_T, REL_T),
        'word/document.xml': '<w:document %s><w:body>%s</w:body></w:document>' % (ns, body),
        'word/styles.xml': '<w:styles %s>%s</w:styles>' % (ns, stub),
        'word/settings.xml': '<w:settings %s></w:settings>' % ns,
    }
    raw = dst + '.raw'
    with zipfile.ZipFile(raw, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + data)
    try:
        m = {'project': '（项目名称）', 'doc_name': '投标文件', 'copy': '正本', 'cover': 'add', 'project_no': '（项目编号）',
             'date': '　　年　　月　　日', 'subtitle': '商务部分 · 技术部分 · 报价部分'}
        m.update(meta or {})
        return unify(raw, dst, m, vi)
    finally:
        os.remove(raw)


if __name__ == '__main__':
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == 'check':
        print(json.dumps(check(sys.argv[2]), ensure_ascii=False, indent=1))
    elif len(sys.argv) >= 4 and sys.argv[1] == 'unify':
        m = dict(a.split('=', 1) for a in sys.argv[4:])
        print(json.dumps(unify(sys.argv[2], sys.argv[3], m), ensure_ascii=False, indent=1))
    elif len(sys.argv) == 3 and sys.argv[1] == 'template':
        print(json.dumps(make_template(sys.argv[2])['check'], ensure_ascii=False))
    else:
        print('用法：python vi.py check 文件.docx\n      python vi.py unify 原稿.docx 输出.docx project=项目名 doc_name=投标文件 copy=正本 cover=add\n      python vi.py template 新版VI标准模板.docx')
