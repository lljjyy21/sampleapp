# -*- coding: utf-8 -*-
"""Word 标书的内容检查：报价算术、金额大小写、总价前后一致、别的客户名残留。

只读不改。查出来的是“疑点”，由人逐条核对：程序不知道报价应该是多少，只能发现前后对不上的地方。
用法：python content.py 文件.docx --customer 本次招标方 [--others 别的客户1,别的客户2]
"""
import re, zipfile
from collections import OrderedDict

import vi

TOL = 0.011
DIGITS = {c: i for i, c in enumerate('零壹贰叁肆伍陆柒捌玖')}
DIGITS.update({'〇': 0, '两': 2})
UPPER = re.compile(r'[零〇壹贰叁肆伍陆柒捌玖拾佰仟万亿]{2,}[元圆](?:整|正|[零壹贰叁肆伍陆柒捌玖]角(?:[零壹贰叁肆伍陆柒捌玖]分)?|零?[壹贰叁肆伍陆柒捌玖]分)?'
                   r'|[壹贰叁肆伍陆柒捌玖][元圆](?:整|正)')
NUM = r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?'
MONEY = re.compile(r'(?:(?P<pre>[¥￥]|小写[:：]?\s*(?:人民币)?|人民币[:：]?)\s*)?(?P<n>%s)\s*(?P<unit>万元|元)?' % NUM)
TOTAL_WORDS = re.compile(r'投标总价|投标报价|投标总报价|总报价|报价总计|投标金额|总投标价|投标价格')
ORG_END = r'(?:股份有限公司|有限责任公司|有限公司|集团|银行|分行|支行|医院|大学|学院|管理局|委员会|研究院|事务所)'
ORG = re.compile(r'[一-龥]{2,24}?' + ORG_END + r'(?:[一-龥]{2,12}?(?:分公司|分行|支行))?')
CASE_WORDS = re.compile(r'业绩|案例|合同|合作|客户名单|服务过|中标')
STOP = '的为与和及向在是由对给将被从至或、，。；：“”‘’（）()《》 \t'


def upper_value(s):
    """大写金额 → 数值；写法不规范返回 None。"""
    m = re.match(r'^(.*?)[元圆](.*)$', s)
    if not m:
        return None
    total = section = number = 0
    for c in m.group(1):
        if c in DIGITS:
            number = DIGITS[c]
        elif c in '拾佰仟':
            section += (number or (1 if c == '拾' else 0)) * {'拾': 10, '佰': 100, '仟': 1000}[c]
            number = 0
        elif c == '万':
            total += (section + number) * 10000
            section = number = 0
        elif c == '亿':
            total = (total + section + number) * 100000000
            section = number = 0
        else:
            return None
    value = total + section + number
    for d, unit in re.findall(r'([零壹贰叁肆伍陆柒捌玖])([角分])', m.group(2)):
        value += DIGITS[d] * (0.1 if unit == '角' else 0.01)
    return round(value, 2)


def number(text, allow_unit=False):
    """单元格里的数字。allow_unit：数量可带“套”“件”这类单位。带百分号、区间、日期的不算。"""
    t = re.sub(r'[\s¥￥,，]', '', text or '')
    scale = 1
    if t.endswith('万元'):
        t, scale = t[:-2], 10000
    elif t.endswith('元'):
        t = t[:-1]
    elif allow_unit:
        t = re.sub(r'[一-龥]{1,3}$', '', t)
    if not re.match(r'^-?\d+(\.\d+)?$', t):
        return None
    return float(t) * scale


def money_in(text):
    """一段文字里像金额的数字：前面有 ¥/小写/人民币，或后面跟 元/万元。返回 [(数值, 原文)]。"""
    out = []
    for m in MONEY.finditer(text):
        if not (m.group('pre') or m.group('unit')):
            continue
        v = float(m.group('n').replace(',', '')) * (10000 if m.group('unit') == '万元' else 1)
        out.append((round(v, 2), m.group(0).strip()))
    return out


def fmt(v):
    return ('%.2f' % v).rstrip('0').rstrip('.') if abs(v - round(v)) > 1e-9 else '%d' % round(v)


# ---------- 读文档 ----------

def blocks(path):
    """按出现顺序给出正文里的段落和表格：('p', 文字) 或 ('tbl', [[单元格文字, ...], ...])。再加页眉页脚文字。"""
    if not zipfile.is_zipfile(path):
        raise ValueError('这不是有效的 Word 文件（.docx）')
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if 'word/document.xml' not in names:
            raise ValueError('这不是有效的 Word 文件（.docx）')
        doc = z.read('word/document.xml').decode('utf-8')
        extra = [(n, z.read(n).decode('utf-8')) for n in names if re.match(r'word/(header|footer)\d*\.xml$', n)]
    m = re.search(r'<w:body>(.*)</w:body>', doc, re.S)
    out = list(_blocks(m.group(1) if m else doc))
    edge = []
    for n, xml in extra:
        for p in re.findall(r'<w:p[ >].*?</w:p>', xml, re.S):
            t = vi.text_of(p).strip()
            if t:
                edge.append(('页眉' if 'header' in n else '页脚', t))
    return out, edge


def _blocks(inner):
    for tag, xml in vi.children(inner):
        if tag == 'w:p':
            yield 'p', vi.text_of(xml)
        elif tag == 'w:tbl':
            rows = []
            for rtag, rxml in vi.children(xml[xml.index('>') + 1:xml.rindex('<')]):
                if rtag != 'w:tr':
                    continue
                cells = []
                for ctag, cxml in vi.children(rxml[rxml.index('>') + 1:rxml.rindex('<')]):
                    if ctag == 'w:sdt':   # 内容控件包着的单元格
                        cells += [(c, 1) for c in re.findall(r'<w:tc[ >].*?</w:tc>', cxml, re.S)]
                    elif ctag == 'w:tc':
                        cells.append((cxml, 1))
                row = []
                for cxml, _ in cells:
                    span = re.search(r'<w:gridSpan w:val="(\d+)"', cxml)
                    row.append(vi.text_of(cxml).strip())
                    row += [''] * (int(span.group(1)) - 1 if span else 0)   # 合并的列补空，保证列对齐
                rows.append(row)
            yield 'tbl', rows
        elif tag == 'w:sdt':
            m = re.search(r'<w:sdtContent>(.*)</w:sdtContent>', xml, re.S)
            if m:
                yield from _blocks(m.group(1))


# ---------- 报价 ----------

def find_columns(rows):
    """在前几行里找表头：数量、单价、金额三列。找不到或有歧义就不查这张表。"""
    for r, row in enumerate(rows[:4]):
        heads = [re.sub(r'\s', '', c) for c in row]
        qty = [i for i, h in enumerate(heads) if re.search(r'数量|件数|套数|人数', h) and len(h) <= 12]
        price = [i for i, h in enumerate(heads) if '单价' in h and len(h) <= 16]
        amount = [i for i, h in enumerate(heads) if re.search(r'小计|合价|金额|总价|合计', h) and '单价' not in h and len(h) <= 16]
        if len(qty) == 1 and len(price) == 1 and amount:
            after = [i for i in amount if i > price[0]] or amount
            scale = lambda i: 10000 if '万元' in heads[i] else 1
            return r, qty[0], price[0], after[0], scale(price[0]), scale(after[0])
    return None


def check_table(rows, where, out, stats):
    cols = find_columns(rows)
    if not cols:
        return
    head, qi, pi, ai, pscale, ascale = cols
    stats['tables'] += 1
    group = total = 0.0
    seen = False
    for r in range(head + 1, len(rows)):
        row = rows[r]
        if len(row) <= max(qi, pi, ai):
            continue
        label = re.sub(r'\s', '', ''.join(row[:min(qi, pi, ai)]) or row[0])
        amount = number(row[ai])
        amount = None if amount is None else amount * ascale
        at = '%s第 %d 行' % (where, r + 1)
        is_sub, is_total = re.search(r'小计', label), re.search(r'合计|总计|总价|总金额', label)
        if is_sub or is_total:
            expect = group if is_sub and not is_total else total
            if amount is not None and seen:
                stats['totals'] += 1
                if abs(amount - expect) > TOL:
                    out.append({'kind': '合计不等于各行之和', 'where': at,
                                'text': '“%s”写的是 %s，上面各行相加是 %s，差 %s' % (label[:12], fmt(amount), fmt(expect), fmt(amount - expect))})
            if is_sub:
                group = 0.0
            continue
        q, p = number(row[qi], True), number(row[pi])
        if q is not None and p is not None and amount is not None:
            stats['rows'] += 1
            expect = q * p * pscale
            if abs(expect - amount) > TOL:
                out.append({'kind': '数量×单价不等于金额', 'where': at,
                            'text': '%s：%s × %s = %s，表里写的是 %s' % ((' '.join(c for c in row[:min(qi, pi, ai)] if c) or row[0])[:16], fmt(q), fmt(p * pscale), fmt(expect), fmt(amount))})
        if amount is not None:
            group += amount
            total += amount
            seen = True


def check_upper(text, where, out, stats):
    for m in UPPER.finditer(text):
        v = upper_value(m.group(0))
        if v is None:
            continue
        nums = money_in(text[:m.start()] + ' ' + text[m.end():])
        if not nums:
            stats['upper_alone'] += 1
            continue
        stats['upper'] += 1
        if not any(abs(n - v) <= 0.005 for n, _ in nums):
            out.append({'kind': '金额大小写不一致', 'where': where,
                        'text': '大写“%s”是 %s，同一处的小写是 %s' % (m.group(0), fmt(v), '、'.join(s for _, s in nums[:4]))})


def check_totals(mentions, out):
    """标了“投标总价/投标报价”的金额，全文应该是同一个数。"""
    values = OrderedDict()
    for v, where in mentions:
        values.setdefault(v, []).append(where)
    if len(values) > 1:
        out.append({'kind': '投标总价前后不一致', 'where': '全文',
                    'text': '；'.join('%s（%s%s）' % (fmt(v), w[0], '等 %d 处' % len(w) if len(w) > 1 else '') for v, w in values.items())
                            + '。分标段分别报价时属正常，请核对。'})


# ---------- 客户名 ----------

def split_names(s):
    return [x for x in (re.sub(r'\s', '', n) for n in re.split(r'[、,，;；\n]', s or '')) if len(x) >= 2]


def check_names(texts, customer, others, company, out):
    """texts: [(位置, 文字)]。others 里的名字只要出现就报；另外列出文中其他单位名称供参考。"""
    mine = split_names(customer) + split_names(company)
    known = [n for n in OrderedDict.fromkeys(sum((split_names(o) for o in others), [])) if not any(n in m or m in n for m in mine)]
    cores = [c[-3:] for c in (re.sub(ORG_END, '', m) for m in split_names(company)) if len(c) >= 3]   # 本公司的子公司、简称不列
    hits, orgs = OrderedDict(), {}
    for where, text in texts:
        t = re.sub(r'\s', '', text)
        if not t:
            continue
        for m in sorted(mine, key=len, reverse=True):   # 本次客户和本公司的名字先遮掉，免得被别的名字的片段误中
            t = t.replace(m, '□' * len(m))
        for n in known:
            for m in re.finditer(re.escape(n), t):
                h = hits.setdefault(n, {'count': 0, 'case': 0, 'at': [], 'where': where})
                h['count'] += 1
                h['case'] += bool(CASE_WORDS.search(where + t))
                if len(h['at']) < 3:
                    h['at'].append('%s：…%s…' % (where, t[max(0, m.start() - 12):m.end() + 12].replace('□', '＊')))
        for m in ORG.finditer(t):
            name = m.group(0)
            cut = max(name.rfind(c, 0, len(name) - 2) for c in STOP)
            name = name[cut + 1:]
            if not re.fullmatch(ORG_END, name) and not any(c in name for c in cores) and len(name) >= 4 and '□' not in name and not any(name in k or k in name for k in known):
                orgs[name] = orgs.get(name, 0) + 1
    for n, h in hits.items():
        out.append({'kind': '出现别的客户名称', 'where': h['where'],
                    'text': '“%s”出现 %d 次%s。%s' % (n, h['count'], '（其中 %d 次所在位置提到业绩、案例或合同，可能属正常引用）' % h['case'] if h['case'] else '', '　'.join(h['at']))})
    return [{'name': n, 'count': c} for n, c in sorted(orgs.items(), key=lambda x: -x[1])[:30]]


# ---------- 入口 ----------

def check(path, customer='', others=(), company=''):
    body, edge = blocks(path)
    price, names, mentions, texts = [], [], [], list(edge)
    stats = {'tables': 0, 'rows': 0, 'totals': 0, 'upper': 0, 'upper_alone': 0}
    last, tno = '', 0
    for kind, data in body:
        if kind == 'p':
            t = data.strip()
            if not t:
                continue
            where = '正文“%s”' % t[:18]
            texts.append((where, t))
            check_upper(t, where, price, stats)
            if TOTAL_WORDS.search(t):
                mentions += [(v, where) for v, _ in money_in(t) if v >= 100]
            if len(t) <= 40:
                last = t
        else:
            tno += 1
            where = '第 %d 个表格%s' % (tno, '（%s）' % last[:18] if last else '')
            check_table(data, where, price, stats)
            for r, row in enumerate(data):
                line = ' '.join(c for c in row if c)
                if not line:
                    continue
                at = '%s第 %d 行' % (where, r + 1)
                texts.append((at, line))
                check_upper(line, at, price, stats)
                if TOTAL_WORDS.search(line):
                    mentions += [(v, at) for v, _ in money_in(line) if v >= 100]
    check_totals(mentions, price)
    orgs = check_names(texts, customer, others, company, names)
    return {'total': len(price) + len(names), 'price': price, 'names': names, 'other_orgs': orgs, 'stats': stats,
            'customer': customer, 'known': len(set(sum((split_names(o) for o in others), [])))}


if __name__ == '__main__':
    import argparse, json
    ap = argparse.ArgumentParser(description='标书内容检查：报价与客户名残留')
    ap.add_argument('file')
    ap.add_argument('--customer', default='')
    ap.add_argument('--others', default='')
    a = ap.parse_args()
    print(json.dumps(check(a.file, a.customer, [a.others], vi.load_vi()['company']), ensure_ascii=False, indent=1))
