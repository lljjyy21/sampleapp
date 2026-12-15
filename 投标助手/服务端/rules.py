# -*- coding: utf-8 -*-
"""投标项目的全部业务规则。页面、接口只显示这里给出的结果，不另写判断。

一个项目 = 一张交付物清单 + 当前稿的核验链（VI 格式 → 合卷 PDF → 检查 → 双人复核 → 签章 → 放行 → 回执）。
清单或证据一变，当前稿的核验全部作废，旧记录留在 history。
"""
import datetime, re

CHANNELS = ('电子', '纸件', '样衣')
RESULTS = ('中标', '未中标', '废标或流标')


class RuleError(Exception):
    """操作不被允许；文字直接显示给用户。"""


def now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def new_project(title, deadline, who, customer=''):
    p = {'schema': 2, 'title': title, 'deadline': deadline, 'customer': customer, 'seq': 0, 'revision': 1, 'items': [],
         'vi': None, 'draft': None, 'checked': None, 'reviewers': [], 'sealed': None, 'released': None,
         'receipts': [], 'history': [], 'reads': {}, 'read_dropped': {}}
    record(p, who, '建立项目，递交截止 ' + deadline + ('，招标方 ' + customer if customer else ''))
    return p


def record(p, who, action):
    p['history'].append({'time': now(), 'who': who, 'action': action, 'revision': p['revision']})


def revise(p, who, reason, keep_vi=False):
    """内容或稿件变了：稿次加一，本稿的核验从头再来。"""
    if p.get('result'):
        raise RuleError('这个项目已经登记了开标结果（%s），标书不能再改' % p['result']['kind'])
    p['revision'] += 1
    if not keep_vi:
        p['vi'] = None
    p.update(draft=None, checked=None, reviewers=[], sealed=None, released=None, receipts=[])
    record(p, who, reason)


def read_key(title):
    return re.sub(r'[\s，。、；：:（）()《》“”"\'·\-—_/|｜]+', '', title or '').lower()


def same_item(a, b):
    """两个名称说的是不是同一件东西：去掉空格标点后相同，或一个包含另一个（“营业执照”和“营业执照复印件”）。"""
    a, b = read_key(a), read_key(b)
    return bool(a and b) and (a == b or (len(a) >= 3 and a in b) or (len(b) >= 3 and b in a))


def read_table(p):
    """两人各自读标的结果并在一起：每项要求谁读到了、现在有没有着落。
    着落只有两种：在必交件清单里，或者有人写明了为什么不需要。"""
    out = []
    for who in sorted(p.get('reads') or {}):
        for t in p['reads'][who]['items']:
            row = next((o for o in out if same_item(o['title'], t['title'])), None)
            if row:
                if who not in row['by']:
                    row['by'].append(who)
                continue
            listed = next((i['title'] for i in p['items'] if same_item(i['title'], t['title'])), None)
            dropped = next((dict(v, title=k) for k, v in (p.get('read_dropped') or {}).items() if same_item(k, t['title'])), None)
            out.append({'title': t['title'], 'source': t.get('source', ''), 'by': [who], 'listed': listed, 'dropped': None if listed else dropped})
    return out


def read_gaps(p):
    return [r for r in read_table(p) if not r['listed'] and not r['dropped']]


def item_status(item, deadline):
    ev = item.get('evidence')
    if ev:
        if ev.get('expires') and ev['expires'] < deadline:
            return '凭据将过期'
        return '已收件'
    return '等回件' if item.get('requested') else '待申请'


def print_blockers(p):
    """还差什么才能送去签章。返回原因列表，空表示可以。"""
    r = []
    if not p.get('customer'):
        r.append('尚未填写招标方（客户）名称，无法检查别的客户名残留')
    if not p['items']:
        r.append('交付清单为空')
    if 'reads' in p:        # 0.8 以前建的项目没有读标登记，不拦
        if len(p['reads']) < 2:
            r.append('读标要两个人各自登记自己读到的要求（已有 %d 人）' % len(p['reads']))
        elif read_gaps(p):
            r.append('两人读标读到的要求里有 %d 项还没有着落（加入清单，或写明为什么不需要）' % len(read_gaps(p)))
    for it in p['items']:
        st = item_status(it, p['deadline'])
        if st == '凭据将过期':
            r.append('%s的凭据 %s 到期，早于递交截止日 %s' % (it['title'], it['evidence']['expires'], p['deadline']))
        elif st != '已收件':
            r.append(it['title'] + ('已申请，等回件' if st == '等回件' else '尚未收件'))
    vi = p['vi']
    if not vi:
        r.append('合卷 Word 稿尚未做新版 VI 格式检查')
    elif vi['total'] and not vi.get('waived'):
        r.append('合卷 Word 稿还有 %d 处不符合新版 VI' % vi['total'])
    if vi:
        c = vi.get('content')
        if c is None:
            r.append('合卷 Word 稿尚未做内容检查（请重新上传 Word 稿）')
        elif c['total'] and not vi.get('content_ok'):
            r.append('合卷 Word 稿有 %d 处内容疑点尚未核对（报价、客户名、结构、前后不一致）' % c['total'])
    if not p['draft']:
        r.append('尚未登记合卷 PDF')
    if not p['checked']:
        r.append('当前稿尚未完成人工检查')
    if len(set(p['reviewers'])) < 2:
        r.append('当前稿需要两位不同的复核人（已有 %d 位）' % len(set(p['reviewers'])))
    return r


def submission_blockers(p):
    """还差什么才算递交完成。"""
    r = print_blockers(p)
    if not p['sealed']:
        r.append('尚未登记核验后的签毕件')
    if not p['released']:
        r.append('尚未记录授权放行')
    for ch in sorted({i['channel'] for i in p['items']}, key=CHANNELS.index):
        if not any(x['channel'] == ch for x in p['receipts']):
            r.append('缺少%s回执' % ch)
    return r


def seed_followups(p, kind):
    """登记开标结果时自动列出的收尾事项（之后可以增删）。"""
    deposit = any('保证金' in i['title'] for i in p['items'])
    sample = any(i['channel'] == '样衣' for i in p['items'])
    if kind == '中标':
        out = ['领取中标通知书', '签订合同', '把承诺清单交接给履约负责人']
        out += ['投标保证金：转为履约保证金或办理退还'] if deposit else []
        out += ['样衣：按招标方要求封存留样或取回'] if sample else []
    else:
        out = (['投标保证金退还'] if deposit else []) + (['样衣取回'] if sample else []) + ['复盘：记下本次未中标或流标的原因']
    return [{'title': t, 'owner': '', 'due': '', 'done': None} for t in out]


def after_blockers(p):
    """递交之后还差什么才算结案。"""
    left = submission_blockers(p)
    if left:
        return left
    if not p.get('result'):
        return ['等开标结果（出结果后请登记）']
    return ['收尾：%s%s' % (f['title'], '（%s）' % f['owner'] if f['owner'] else '') for f in p.get('followups', []) if not f['done']]


def need(value, label):
    value = (value or '').strip()
    if not value:
        raise RuleError('请填写' + label)
    return value


def apply(p, who, action, a, file=None):
    """执行一个操作。a 是参数字典，file 是已存好的文件 {'name','hash','path'}（如有）。"""
    who = need(who, '你的姓名（页面右上角）')
    if action == 'add_item':
        ch = a.get('channel')
        if ch not in CHANNELS:
            raise RuleError('递交介质只能是：' + '、'.join(CHANNELS))
        item = {'title': need(a.get('title'), '章节或交付物'), 'source': need(a.get('source'), '条款或模板出处'),
                'owner': need(a.get('owner'), '负责人'), 'due': need(a.get('due'), '内部截止日期'), 'channel': ch,
                'requested': None, 'evidence': None}
        if any(i['title'] == item['title'] for i in p['items']):
            raise RuleError('清单里已有“%s”' % item['title'])
        revise(p, who, '添加必交件 ' + item['title'])
        p['items'].append(item)
        return
    if action in ('add_commitment', 'remove_commitment'):       # 承诺清单：标书里答应了什么、谁负责兑现。随时可登记，不影响稿次
        cs = p.setdefault('commitments', [])
        if action == 'add_commitment':
            c = {'text': need(a.get('text'), '承诺内容')[:200], 'source': (a.get('source') or '').strip()[:200],
                 'owner': need(a.get('owner'), '履约责任人')[:20], 'due': (a.get('due') or '').strip()[:40]}
            if any(same_item(c['text'], x['text']) and len(read_key(c['text'])) == len(read_key(x['text'])) for x in cs):
                raise RuleError('承诺清单里已有这一条')
            cs.append(c)
            record(p, who, '登记承诺：%s（责任人 %s）' % (c['text'][:40], c['owner']))
        else:
            try:
                c = cs.pop(int(a.get('index')))
            except (TypeError, ValueError, IndexError):
                raise RuleError('承诺清单已变化，请刷新后重试')
            record(p, who, '移除承诺：' + c['text'][:40])
        return
    if action == 'set_result':
        if submission_blockers(p):
            raise RuleError('递交完成（各介质回执齐备）之后才能登记开标结果')
        kind = a.get('kind')
        if kind not in RESULTS:
            raise RuleError('开标结果只能是：' + '、'.join(RESULTS))
        first = not p.get('result')
        p['result'] = {'kind': kind, 'who': who, 'time': now(), 'note': (a.get('note') or '').strip()[:200]}
        if first or not p.get('followups'):
            p['followups'] = seed_followups(p, kind)
        record(p, who, '登记开标结果：%s%s' % (kind, '，' + p['result']['note'] if p['result']['note'] else ''))
        return
    if action in ('add_followup', 'set_followup', 'done_followup', 'remove_followup'):
        if not p.get('result'):
            raise RuleError('请先登记开标结果')
        fs = p.setdefault('followups', [])
        if action == 'add_followup':
            f = {'title': need(a.get('title'), '收尾事项')[:60], 'owner': need(a.get('owner'), '负责人')[:20], 'due': (a.get('due') or '').strip()[:10], 'done': None}
            if any(x['title'] == f['title'] for x in fs):
                raise RuleError('已有这一项')
            fs.append(f)
            record(p, who, '添加收尾事项：%s（%s）' % (f['title'], f['owner']))
            return
        try:
            f = fs[int(a.get('index'))]
        except (TypeError, ValueError, IndexError):
            raise RuleError('收尾事项已变化，请刷新后重试')
        if action == 'set_followup':
            f.update(owner=need(a.get('owner'), '负责人')[:20], due=(a.get('due') or '').strip()[:10])
            record(p, who, '收尾事项“%s”交给 %s%s' % (f['title'], f['owner'], '，%s 前完成' % f['due'] if f['due'] else ''))
        elif action == 'done_followup':
            if f['done']:
                raise RuleError('这一项已经办结')
            if not f['owner']:
                raise RuleError('请先指定负责人')
            f['done'] = {'who': who, 'time': now(), 'note': need(a.get('note'), '办理结果（如：保证金 5 万元已于 12 月 20 日退回）')[:200]}
            record(p, who, '收尾事项办结：%s——%s' % (f['title'], f['done']['note']))
        else:
            if f['done']:
                raise RuleError('已办结的事项不能移除')
            fs.remove(f)
            record(p, who, '移除收尾事项：' + f['title'])
        return
    if action in ('submit_read', 'drop_read', 'undrop_read'):
        if 'reads' not in p:
            p.update(reads={}, read_dropped={})
        if p['sealed']:
            raise RuleError('这一稿已经签章，读标登记不能再改。确有遗漏请直接添加必交件（会回到新的一稿）')
        if action == 'submit_read':
            items = []
            for line in str(a.get('text') or '').splitlines():
                parts = [x.strip() for x in re.split(r'[|｜\t]', line.strip(), 1)]
                if parts[0] and not any(same_item(parts[0], i['title']) for i in items):
                    items.append({'title': parts[0][:80], 'source': (parts[1] if len(parts) > 1 else '')[:120]})
            if not items:
                raise RuleError('请把你读到的要求一行一项写下来')
            again = who in p['reads']
            p['reads'][who] = {'time': now(), 'items': items}
            record(p, who, '%s读标结果：%d 项要求' % ('更新' if again else '登记', len(items)))
        elif action == 'drop_read':
            title, reason = need(a.get('title'), '要求名称'), need(a.get('reason'), '不需要的原因')
            if not any(same_item(title, r['title']) for r in read_gaps(p)):
                raise RuleError('这一项已经有着落了，请刷新')
            p['read_dropped'][title] = {'who': who, 'reason': reason[:200], 'time': now()}
            record(p, who, '读标核对：“%s”不列入必交件，原因：%s' % (title, reason[:200]))
        else:
            title = need(a.get('title'), '要求名称')
            if p['read_dropped'].pop(title, None) is None:
                raise RuleError('没有这一项')
            record(p, who, '读标核对：“%s”恢复为待处理' % title)
        return
    if action in ('remove_item', 'request_item', 'set_evidence'):
        try:
            it = p['items'][int(a.get('index'))]
        except (TypeError, ValueError, IndexError):
            raise RuleError('清单已变化，请刷新后重试')
        if action == 'remove_item':
            revise(p, who, '移除 ' + it['title'])
            p['items'].remove(it)
        elif action == 'request_item':
            it['requested'] = now()
            record(p, who, '已向%s申请资料：%s（收到可用文件才算到件）' % (it['owner'], it['title']))
        else:
            if not file:
                raise RuleError('请选择凭据文件')
            file['expires'] = (a.get('expires') or '').strip()
            revise(p, who, '登记凭据 %s：%s %s' % (it['title'], file['name'], file['hash'][:12]))
            it['evidence'] = file
        return
    if action == 'set_vi':
        if not file:
            raise RuleError('缺少 Word 稿')
        revise(p, who, 'VI 格式检查 %s：%s' % (file['name'], '符合新版 VI' if not a['total'] else '%d 处偏差' % a['total']))
        c = a.get('content')
        if c and c['total']:
            record(p, who, '内容检查 %s：%d 处报价疑点，%d 处别的客户名，%d 处结构问题' % (file['name'], len(c['price']), len(c['names']), len(c.get('structure') or [])))
        p['vi'] = dict(file, total=a['total'], waived=None, content=c, content_ok=None)
        return
    if action == 'confirm_content':
        c = (p['vi'] or {}).get('content')
        if not c or not c['total']:
            raise RuleError('当前稿没有需要核对的内容疑点')
        note = need(a.get('reason'), '核对结论（如：业绩表里的客户名属正常；第 3 行金额已与报价负责人确认）')
        p['vi']['content_ok'] = {'by': who, 'note': note, 'time': now()}
        record(p, who, '已逐条核对 %d 处内容疑点：%s' % (c['total'], note))
        return
    if action == 'set_ai_check':
        c = (p['vi'] or {}).get('content')
        if c is None:
            raise RuleError('请先上传或拼装 Word 稿')
        if a.get('hash') != p['vi']['hash']:
            raise RuleError('AI 通读期间 Word 稿已经换了，请对新稿重新通读')
        items = list(a.get('items') or [])
        c['total'] += len(items) - len(c.get('ai') or [])
        c['ai'] = items
        c['ai_by'] = {'by': who, 'time': now(), 'model': a.get('model', '')}
        p['vi']['content_ok'] = None       # 疑点变了，之前的核对结论不再算数
        record(p, who, 'AI 通读全文（%s）：%s' % (a.get('model', ''), '%d 处前后不一致' % len(items) if items else '没有发现前后不一致'))
        return
    if action == 'set_customer':
        name = need(a.get('customer'), '招标方（客户）名称')
        if name == p.get('customer'):
            return
        p['customer'] = name
        revise(p, who, '招标方名称改为 ' + name)
        return
    if action == 'waive_vi':
        if not p['vi'] or not p['vi']['total']:
            raise RuleError('只有检查出偏差的稿件才需要说明原因')
        p['vi']['waived'] = need(a.get('reason'), '保留偏差的原因（如：招标方指定表式）')
        record(p, who, 'VI 偏差经确认保留：' + p['vi']['waived'])
        return
    if action == 'set_draft':
        if not file:
            raise RuleError('请选择合卷 PDF')
        revise(p, who, '登记合卷 %s %s' % (file['name'], file['hash'][:12]), keep_vi=True)
        p['draft'] = dict(file, by=who)
        return
    if action == 'check':
        if not p['draft']:
            raise RuleError('请先登记合卷 PDF')
        p['checked'] = who
        record(p, who, '完成人工检查（条款、报价、证书、格式、附件）')
        return
    if action == 'review':
        if not p['checked']:
            raise RuleError('请先完成人工检查')
        if who in p['reviewers']:
            raise RuleError('你已复核过本稿')
        if who == p['draft']['by']:
            raise RuleError('复核人不能是登记本稿的经办人，请换一位同事在自己的电脑上复核')
        p['reviewers'].append(who)
        record(p, who, '复核通过 ' + p['draft']['name'])
        return
    if action == 'seal':
        if p.get('result'):
            raise RuleError('这个项目已经登记了开标结果（%s），不能再重新签章' % p['result']['kind'])
        if print_blockers(p):
            raise RuleError('当前稿尚未具备签署条件')
        if not file:
            raise RuleError('请选择签毕 PDF')
        p.update(sealed=file, released=None, receipts=[])
        record(p, who, '登记已核签毕件 %s %s' % (file['name'], file['hash'][:12]))
        return
    if action == 'release':
        if not p['sealed']:
            raise RuleError('请先登记签毕件')
        p['released'] = who
        record(p, who, '授权放行')
        return
    if action == 'receipt':
        if not p['released']:
            raise RuleError('尚未授权放行')
        ch = a.get('channel')
        if ch not in {i['channel'] for i in p['items']}:
            raise RuleError('该介质不在本标段要求内')
        if not file:
            raise RuleError('请选择回执文件')
        p['receipts'].append({'channel': ch, 'file': file})
        record(p, who, '登记%s回执 %s %s' % (ch, file['name'], file['hash'][:12]))
        return
    raise RuleError('未知操作 ' + str(action))


def view(p):
    """给页面用的完整状态：项目本身 + 规则算出的结论。"""
    out = dict(p)
    out['item_status'] = [item_status(i, p['deadline']) for i in p['items']]
    out['read_table'] = read_table(p)
    out['print_blockers'] = print_blockers(p)
    out['submission_blockers'] = submission_blockers(p)
    out['channels'] = sorted({i['channel'] for i in p['items']}, key=CHANNELS.index)
    out['after_blockers'] = after_blockers(p)
    out['closed'] = not out['after_blockers']
    out['results'] = list(RESULTS)
    return out
