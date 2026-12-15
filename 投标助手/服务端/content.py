# -*- coding: utf-8 -*-
"""Word 标书的内容检查：报价算术、金额大小写、总价前后一致、别的客户名残留。

只读不改。查出来的是“疑点”，由人逐条核对：程序不知道报价应该是多少，只能发现前后对不上的地方。
用法：python content.py 文件.docx --customer 本次招标方 [--others 别的客户1,别的客户2]
"""
import re, zipfile
from xml.sax.saxutils import unescape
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


def plain(xml):
    """一段原文里的文字（&amp; 之类的转义已还原成本来的字）。"""
    return unescape(vi.text_of(xml))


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
            t = plain(p).strip()
            if t:
                edge.append(('页眉' if 'header' in n else '页脚', t))
    return out, edge


def _blocks(inner):
    for tag, xml in vi.children(inner):
        if tag == 'w:p':
            yield 'p', plain(xml)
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
                    row.append(plain(cxml).strip())
                    row += [''] * (int(span.group(1)) - 1 if span else 0)   # 合并的列补空，保证列对齐
                rows.append(row)
            yield 'tbl', rows
        elif tag == 'w:sdt':
            m = re.search(r'<w:sdtContent>(.*)</w:sdtContent>', xml, re.S)
            if m:
                yield from _blocks(m.group(1))


# ---------- 报价 ----------

def tax_kind(head):
    """表头说的是含税还是不含税；没说就是 ''。"""
    if re.search(r'不含税|未税|除税|税前|裸价', head):
        return '不含税'
    return '含税' if re.search(r'含税|税后', head) else ''


def find_columns(rows):
    """在前几行里找表头：一列数量，一到两列单价（含税、不含税），若干金额列，可能有税率列。找不到或有歧义就不查这张表。"""
    for r, row in enumerate(rows[:4]):
        heads = [re.sub(r'\s', '', c) for c in row]
        col = lambda i: {'i': i, 'kind': tax_kind(heads[i]), 'scale': 10000 if '万元' in heads[i] else 1, 'head': heads[i]}
        qty = [i for i, h in enumerate(heads) if re.search(r'数量|件数|套数|人数', h) and len(h) <= 12]
        price = [col(i) for i, h in enumerate(heads) if '单价' in h and len(h) <= 16]
        amount = [col(i) for i, h in enumerate(heads) if re.search(r'小计|合价|金额|总价|合计', h) and not re.search(r'单价|税额|税金(?!额)|税率', h) and len(h) <= 16]
        rate = [i for i, h in enumerate(heads) if re.match(r'^(增值税)?税率', h) and len(h) <= 10]
        tax = [col(i) for i, h in enumerate(heads) if re.search(r'税额|税金(?!额)', h) and not re.search(r'单价|单件|单位|每件|每套', h) and not re.match(r'^(增值税)?税率', h) and len(h) <= 14]
        unit_tax = [col(i) for i, h in enumerate(heads) if re.search(r'(单件|单位|单价|每件|每套).{0,3}(税额|税金(?!额))', h) and len(h) <= 14]
        price = [c for c in price if c['i'] not in [u['i'] for u in unit_tax]]   # “单价税额”不是单价
        if len(qty) != 1 or not price or not amount:
            continue
        kinds = [c['kind'] for c in price]
        if len(set(kinds)) != len(kinds) or len(set(c['kind'] for c in amount)) != len(amount):
            return None   # 同一种单价或金额出现两列，分不清谁对谁
        fixed = re.search(r'税率[:：为]?(\d+(?:\.\d+)?)[%％]', ''.join(heads))
        return {'head': r, 'qty': qty[0], 'price': price, 'amount': amount, 'rate': rate[0] if rate else None, 'tax': tax[0] if len(tax) == 1 else None, 'unit_tax': unit_tax[0] if len(unit_tax) == 1 else None,
                'fixed_rate': float(fixed.group(1)) / 100 if fixed else None}
    return None


UNIT_TAX = -1   # 每行的“单件税额”记在这个键下，不参与合计


def check_table(rows, where, out, stats):
    cols = find_columns(rows)
    if not cols:
        return
    found = []   # 先收集，最后按行号排好再交出去
    row_of = lambda at: int(re.search(r'第 (\d+) 行$', at).group(1))
    stats['tables'] += 1
    qi, first = cols['qty'], min([cols['qty']] + [c['i'] for c in cols['price'] + cols['amount']])
    width = max([qi] + [c['i'] for c in cols['price'] + cols['amount']] + [c['i'] for c in (cols['tax'], cols['unit_tax']) if c])
    by_kind = {c['kind']: c for c in cols['price']}
    data = []   # (行号, 名称, 数量, {单价种类: 值}, {金额列号: 值})
    summed = cols['amount'] + ([cols['tax']] if cols['tax'] else [])   # 这些列都要核对小计、合计
    sums = {c['i']: {'group': 0.0, 'total': 0.0, 'seen': False} for c in summed}
    for r in range(cols['head'] + 1, len(rows)):
        row = rows[r]
        if len(row) <= width:
            continue
        label = re.sub(r'\s', '', ''.join(row[:first]) or row[0])
        name = (' '.join(c for c in row[:first] if c) or row[0])[:16]
        at = '%s第 %d 行' % (where, r + 1)
        amounts = {}
        for c in summed:
            v = number(row[c['i']])
            if v is not None:
                amounts[c['i']] = v * c['scale']
        is_sub, is_total = re.search(r'小计', label), re.search(r'合计|总计|总价|总金额', label)
        if is_sub or is_total:
            for c in summed:
                sm = sums[c['i']]
                if c['i'] in amounts and sm['seen']:
                    stats['totals'] += 1
                    expect = sm['group'] if is_sub and not is_total else sm['total']
                    if abs(amounts[c['i']] - expect) > TOL:
                        found.append({'kind': '合计不等于各行之和', 'where': at,
                                    'text': '“%s”的%s写的是 %s，上面各行相加是 %s，差 %s' % (label[:12], c['head'][:10], fmt(amounts[c['i']]), fmt(expect), fmt(amounts[c['i']] - expect))})
                if is_sub:
                    sm['group'] = 0.0
            continue
        q = number(row[qi], True)
        if cols['unit_tax']:
            v = number(row[cols['unit_tax']['i']])
            if v is not None:
                amounts[UNIT_TAX] = v * cols['unit_tax']['scale']
        prices = {}
        for c in cols['price']:
            v = number(row[c['i']])
            if v is not None:
                prices[c['kind']] = v * c['scale']
        rate = cols['fixed_rate']
        if cols['rate'] is not None:
            m = re.match(r'^(\d+(?:\.\d+)?)[%％]$', re.sub(r'\s', '', row[cols['rate']]))
            rate = float(m.group(1)) / 100 if m else rate
        data.append((at, name, q, prices, amounts, rate))
        for i, v in amounts.items():
            if i not in sums:
                continue
            sums[i]['group'] += v
            sums[i]['total'] += v
            sums[i]['seen'] = True

    # 每个金额列对哪一列单价：含税对含税、不含税对不含税；金额没写含不含税、单价有两列时，看多数行按哪个算
    for c in cols['amount']:
        cand = [c['kind']] if c['kind'] in by_kind else ([k for k in by_kind] if not c['kind'] else ([''] if '' in by_kind else []))
        usable = [(at, name, q, prices, amounts[c['i']]) for at, name, q, prices, amounts, _ in data if q is not None and c['i'] in amounts]
        if not cand or not usable:
            continue
        fits = {k: sum(1 for _, _, q, prices, a in usable if k in prices and abs(q * prices[k] - a) <= TOL) for k in cand}
        basis = max(cand, key=lambda k: fits[k])
        for at, name, q, prices, a in usable:
            if basis not in prices:
                continue
            stats['rows'] += 1
            expect = q * prices[basis]
            if abs(expect - a) > TOL:
                other = [k for k in cand if k != basis and k in prices and abs(q * prices[k] - a) <= TOL]
                note = '（这一行是按%s单价算的，其他行按%s单价）' % (other[0] or '另一列', basis) if other else ''
                found.append({'kind': '数量×单价不等于金额', 'where': at,
                            'text': '%s：%s × %s%s = %s，%s写的是 %s%s' % (name, fmt(q), basis + '单价 ' if basis else '', fmt(prices[basis]), fmt(expect), c['head'][:10], fmt(a), note)})

    # 含税单价 = 不含税单价 ×（1 + 税率）。税率取表里写的；没写就按多数行算出来的整数税率
    pairs = [(at, name, prices['含税'], prices['不含税'], rate) for at, name, _, prices, _, rate in data if '含税' in prices and '不含税' in prices and prices['不含税'] > 0]
    common = None
    if pairs:
        guess = [round((inc / ex - 1) * 100) / 100 for _, _, inc, ex, _ in pairs]
        common = max(set(guess), key=guess.count)
        for at, name, inc, ex, rate in pairs:
            stats['tax'] += 1
            r = common if rate is None else rate
            if abs(ex * (1 + r) - inc) > TOL:
                found.append({'kind': '含税与不含税单价对不上', 'where': at,
                            'text': '%s：不含税 %s ×（1 + %s%%）= %s，含税单价写的是 %s%s' % (name, fmt(ex), fmt(r * 100), fmt(ex * (1 + r)), fmt(inc), '' if rate is not None else '（税率按本表多数行推算）')})
    # 税额：两列金额都有时 = 含税金额 − 不含税金额；否则按税率从有的那列金额算
    tc = cols['tax']
    if tc:
        akind = {c['kind']: c['i'] for c in cols['amount']}
        if common is None:   # 没有两列单价可推算时，用两列金额推算多数行的税率
            g = [round((a[akind['含税']] / a[akind['不含税']] - 1) * 100) / 100 for _, _, _, _, a, _ in data
                 if '含税' in akind and '不含税' in akind and akind['含税'] in a and a.get(akind['不含税'], 0) > 0]
            common = max(set(g), key=g.count) if g else None
        for at, name, _, _, amounts, rate in data:
            if tc['i'] not in amounts:
                continue
            tax, inc, ex, plain = amounts[tc['i']], amounts.get(akind.get('含税')), amounts.get(akind.get('不含税')), amounts.get(akind.get(''))
            r, guessed = (rate, '') if rate is not None else (common, '（税率按本表多数行推算）')
            if inc is not None and ex is not None:
                expect, how = [inc - ex], '含税金额 %s − 不含税金额 %s' % (fmt(inc), fmt(ex))
            elif r is None:
                continue   # 不知道税率，也没有两列金额可相减
            elif ex is not None:
                expect, how = [ex * r], '不含税金额 %s × %s%%%s' % (fmt(ex), fmt(r * 100), guessed)
            elif inc is not None:
                expect, how = [inc / (1 + r) * r], '含税金额 %s ÷（1 + %s%%）× %s%%%s' % (fmt(inc), fmt(r * 100), fmt(r * 100), guessed)
            elif plain is not None:   # 金额没写含不含税：两种算法对上一种就算对
                expect, how = [plain * r, plain / (1 + r) * r], '金额 %s 按 %s%% 税率%s' % (fmt(plain), fmt(r * 100), guessed)
            else:
                continue
            stats['tax_amount'] += 1
            if all(abs(e - tax) > TOL for e in expect):
                found.append({'kind': '税额对不上', 'where': at,
                              'text': '%s：%s = %s，%s写的是 %s' % (name, how, ' 或 '.join(fmt(round(e, 2)) for e in expect), tc['head'][:10], fmt(tax))})
    # 单件税额：两列单价都有时 = 含税单价 − 不含税单价；否则按税率从有的那列单价算；再乘数量应等于整行税额
    ut = cols['unit_tax']
    if ut:
        for at, name, q, prices, amounts, rate in data:
            if UNIT_TAX not in amounts:
                continue
            u, inc, ex, plain = amounts[UNIT_TAX], prices.get('含税'), prices.get('不含税'), prices.get('')
            r, guessed = (rate, '') if rate is not None else (common, '（税率按本表多数行推算）')
            expect = None
            if inc is not None and ex is not None:
                expect, how = [inc - ex], '含税单价 %s − 不含税单价 %s' % (fmt(inc), fmt(ex))
            elif r is not None and ex is not None:
                expect, how = [ex * r], '不含税单价 %s × %s%%%s' % (fmt(ex), fmt(r * 100), guessed)
            elif r is not None and inc is not None:
                expect, how = [inc / (1 + r) * r], '含税单价 %s ÷（1 + %s%%）× %s%%%s' % (fmt(inc), fmt(r * 100), fmt(r * 100), guessed)
            elif r is not None and plain is not None:
                expect, how = [plain * r, plain / (1 + r) * r], '单价 %s 按 %s%% 税率%s' % (fmt(plain), fmt(r * 100), guessed)
            if expect:
                stats['tax_amount'] += 1
                if all(abs(e - u) > TOL for e in expect):
                    found.append({'kind': '税额对不上', 'where': at,
                                  'text': '%s：%s = %s，%s写的是 %s' % (name, how, ' 或 '.join(fmt(round(e, 2)) for e in expect), ut['head'][:10], fmt(u))})
            if tc and tc['i'] in amounts and q is not None:
                stats['tax_amount'] += 1
                if abs(q * u - amounts[tc['i']]) > max(TOL, q * 0.005 + 0.001):   # 单件税额四舍五入到分，乘数量后允许相应的出入
                    found.append({'kind': '税额对不上', 'where': at,
                                  'text': '%s：数量 %s × %s %s = %s，%s写的是 %s' % (name, fmt(q), ut['head'][:10], fmt(u), fmt(q * u), tc['head'][:10], fmt(amounts[tc['i']]))})
    out += sorted(found, key=lambda x: row_of(x['where']))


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
        u = t
        for n in sorted(known, key=len, reverse=True):   # 长的先找，找到后遮掉：全称里含的简称不再重复报
            if n not in u:
                continue
            for m in re.finditer(re.escape(n), u):
                h = hits.setdefault(n, {'count': 0, 'case': 0, 'at': [], 'where': where})
                h['count'] += 1
                h['case'] += bool(CASE_WORDS.search(where + t))
                if len(h['at']) < 3:
                    h['at'].append('%s：…%s…' % (where, t[max(0, m.start() - 12):m.end() + 12].replace('□', '＊')))
            u = u.replace(n, '\x00' * len(n))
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
    stats = {'tables': 0, 'rows': 0, 'totals': 0, 'tax': 0, 'tax_amount': 0, 'upper': 0, 'upper_alone': 0}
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
