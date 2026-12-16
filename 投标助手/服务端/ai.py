# -*- coding: utf-8 -*-
"""AI 接口：只有这一处和外部模型打交道。任何兼容 OpenAI“chat/completions”写法的服务都能接：
Kimi、DeepSeek，或局域网里另一台电脑上的本地模型（Ollama、LM Studio 等）。

AI 只出“候选”：润色稿、疑点、必交件清单都要人看过、点了采用才生效。
程序对 AI 的输出再做一道硬检查（不许新增数字、引用的原文必须真的在文档里），不过关的直接标出来或丢掉。
"""
import base64, json, re, time, urllib.error, urllib.request

PRESETS = {
    'kimi': {'label': 'Kimi（月之暗面）', 'base_url': 'https://api.moonshot.cn/v1', 'model': 'kimi-k3.1-pro', 'vision': True},
    'deepseek': {'label': 'DeepSeek', 'base_url': 'https://api.deepseek.com', 'model': 'deepseek-v4-pro'},
    'local': {'label': '局域网里的本地模型', 'base_url': 'http://192.168.1.10:11434/v1', 'model': ''},
}
MODES = {
    '润色': '把文字改得通顺、专业、书面，适合正式投标文件。',
    '精简': '在不丢信息的前提下把文字压短，去掉重复和空话。',
    '扩写': '把文字写得更充实、更有条理，但只能展开原文已有的意思，不得编造任何事实。',
    '统一口径': '按“补充说明”里给的用词和说法，把文字里的称谓、术语、表述改成一致。',
    '改错': '只改错别字、病句、标点和明显的语法问题，其他一律不动。',
}
RULES = ('你是投标文件的文字编辑。硬性要求：\n'
         '1. 不得新增、删除或改动任何数字、金额、日期、期限、数量、型号、证书编号。\n'
         '2. 不得新增原文没有的公司名、客户名、人名、资质、业绩、承诺。\n'
         '3. 不改变原文的意思和承诺的范围。\n'
         '4. 只输出改好的文字本身，不要解释，不要加引号，不要加标题，段落数与原文一致。')


class AIError(Exception):
    """AI 服务不可用或返回了没法用的内容；文字直接显示给用户。"""


def providers(cfg):
    """配置里可用的服务，按优先顺序。本地模型可以没有密钥。"""
    out = []
    for p in (cfg or {}).get('providers') or []:
        if p.get('base_url') and p.get('model') and (p.get('key') or p.get('name') == 'local'):
            out.append(p)
    return out


def sees_images(p):
    """这个服务的模型能不能看图（用来识别扫描件）。老配置里没有这一项：Kimi 默认能，其他默认不能。"""
    return bool(p.get('vision', p.get('name') == 'kimi'))


def vision_providers(cfg):
    return [p for p in providers(cfg) if sees_images(p)]


OCR_RULES = ('你是文字识别工具。把图片里的文字按阅读顺序原样抄出来：不要解释、不要改写、不要翻译、不要补充图片里没有的内容；'
             '表格按行抄，单元格之间用空格隔开；实在看不清的字用“□”代替；图片里没有文字就只回复“（无文字）”。只输出抄出来的文字。')
MIME = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png'}


def ocr_image(cfg, data, ext):
    """让能看图的服务把一张图片里的文字抄出来。图片会发给服务商。"""
    if ext not in MIME:
        return ''               # 传真那种黑白压缩的扫描页（TIFF）AI 服务不收
    ps = vision_providers(cfg)
    if not ps:
        raise AIError('没有配置能看图的 AI 服务')
    user = [{'type': 'image_url', 'image_url': {'url': 'data:%s;base64,%s' % (MIME[ext], base64.b64encode(data).decode('ascii'))}},
            {'type': 'text', 'text': '请把这张图片里的文字抄出来。'}]
    errors = []
    for p in ps:
        try:
            text = call(p, OCR_RULES, user, 6000, 240)['text']
            return '' if '无文字' in text[:12] else text
        except AIError as e:
            errors.append(str(e))
    raise AIError('AI 看图没有成功：' + '；'.join(errors))


def call(p, system, user, max_tokens=4000, timeout=180, retry=True):
    body = {'model': p['model'], 'max_tokens': max_tokens,
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]}
    req = urllib.request.Request(p['base_url'].rstrip('/') + '/chat/completions', data=json.dumps(body).encode('utf-8'),
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + (p.get('key') or 'none')})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8', 'replace')[:200]
        hint = {401: '密钥不对或已失效', 402: '账户余额不足', 429: '请求太频繁或额度用完'}.get(e.code, '服务返回错误 %d' % e.code)
        raise AIError('%s：%s。%s' % (p.get('name'), hint, detail))
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise AIError('%s：连不上（%s）' % (p.get('name'), getattr(e, 'reason', e)))
    try:
        choice = data['choices'][0]
        text = (choice['message'].get('content') or '').strip()
    except (KeyError, IndexError, TypeError):
        raise AIError('%s：返回的内容格式不对' % p.get('name'))
    if not text and retry:      # 会“先思考再回答”的模型偶尔把额度全用在思考上，正文是空的：放宽额度再试一次
        return call(p, system, user, max_tokens * 2, timeout, False)
    if not text:
        raise AIError('%s：没有返回内容%s' % (p.get('name'), '（输出长度到上限了）' if choice.get('finish_reason') == 'length' else ''))
    return {'text': text, 'provider': p.get('name'), 'model': p['model'], 'seconds': round(time.time() - t, 1),
            'tokens': (data.get('usage') or {}).get('total_tokens'), 'cut': choice.get('finish_reason') == 'length'}


def chat(cfg, system, user, max_tokens=4000, timeout=180):
    """按顺序试各个服务，第一个成功的为准。全都失败才报错。"""
    ps = providers(cfg)
    if not ps:
        raise AIError('还没有配置 AI 服务。请在主机的“设置”页填写。')
    errors = []
    for p in ps:
        try:
            return call(p, system, user, max_tokens, timeout)
        except AIError as e:
            errors.append(str(e))
    raise AIError('AI 服务都没有成功：' + '；'.join(errors))


def find_commitments(cfg, text):
    """从我方标书里找出向招标方作出的承诺。只留下原话能在标书里找到的。"""
    system = ('你是履约专员。下面是我方的投标文件。找出其中向招标方作出的、中标后必须兑现的承诺：交货期、质保期、售后响应和到场时间、'
              '驻场或专人服务、备品备件、培训、免费修改或更换、违约责任等。不要列资质、业绩介绍和报价金额。\n'
              '输出一个 JSON 数组，每项形如 {"承诺": "一句话概括承诺的内容", "原话": "从标书逐字摘录的原文，10 到 60 个字", "期限": "承诺里的期限或时点，没有就留空"}。'
              '摘录必须一字不差。同一件事只列一次。只输出 JSON。')
    r = chat(cfg, system, text[:600000], 8000, 600)
    flat, out, seen, dropped = squash(text), [], set(), 0
    for x in parse_json_list(r['text']):
        what, quote = str(x.get('承诺', '')).strip()[:200], str(x.get('原话', '')).strip()
        if not what or squash(what) in seen:
            continue
        if len(squash(quote)) < 6 or squash(quote) not in flat:
            dropped += 1
            continue
        seen.add(squash(what))
        out.append({'text': what, 'source': quote[:120], 'due': str(x.get('期限', '') or '').strip()[:40]})
    return {'items': out[:80], 'dropped': dropped, 'provider': r['provider'], 'model': r['model'], 'seconds': r['seconds'], 'chars': len(text)}


def test(cfg):
    """逐个服务发一句最短的话，看通不通。"""
    out = []
    for p in (cfg or {}).get('providers') or []:
        if not (p.get('base_url') and p.get('model')):
            continue
        try:
            r = call(p, '只回复一个字：通', '测试', 200, 60)
            out.append({'name': p.get('name'), 'ok': True, 'seconds': r['seconds'], 'model': r['model']})
        except AIError as e:
            out.append({'name': p.get('name'), 'ok': False, 'error': str(e)})
    return out


# ---------- 硬检查 ----------

def numbers(text):
    """文字里所有的数（阿拉伯数字和大写金额里的数字字），去掉千分位。"""
    plain = [n.replace(',', '').rstrip('.') for n in re.findall(r'\d[\d,]*\.?\d*', text)]
    return sorted(set(plain)), sorted(set(re.findall(r'[零壹贰叁肆伍陆柒捌玖拾佰仟][零壹贰叁肆伍陆柒捌玖拾佰仟万亿元角分整]+', text)))


def squash(s):
    return re.sub(r'\s+', '', s or '')


def parse_json_list(text):
    """从回答里取出 JSON 数组（模型有时会在前后多写几句话或加代码块标记）。"""
    m = re.search(r'\[.*\]', text, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return []
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


# ---------- 三件事 ----------

def polish(cfg, text, mode='润色', note=''):
    """改写一段文字。返回 {'text', 'warnings', 'provider', ...}；warnings 非空说明 AI 动了不该动的东西。"""
    text = (text or '').strip()
    if not text:
        raise AIError('没有要处理的文字')
    if len(text) > 6000:
        raise AIError('一次最多处理 6000 字，请分段')
    if mode not in MODES:
        raise AIError('不支持的处理方式')
    user = '任务：%s\n%s\n原文：\n%s' % (MODES[mode], '补充说明：%s\n' % note.strip() if note.strip() else '', text)
    r = chat(cfg, RULES, user, max(4000, len(text) * 4))
    out = re.sub(r'^["“「]|["”」]$', '', r['text'].strip())
    warnings = []
    n0, u0 = numbers(text)
    n1, u1 = numbers(out)
    added, lost = [x for x in n1 if x not in n0], [x for x in n0 if x not in n1]
    if added:
        warnings.append('新增了原文没有的数字：' + '、'.join(added[:8]))
    if lost:
        warnings.append('原文里的这些数字不见了：' + '、'.join(lost[:8]))
    if u0 != u1:
        warnings.append('大写金额有变化')
    if mode in ('润色', '精简', '改错') and len(out) > len(text) * 1.6 + 30:
        warnings.append('改后比原文长了很多，请确认没有添加内容')
    if r['cut']:
        warnings.append('输出被截断，不完整')
    return dict(r, text=out, warnings=warnings, mode=mode)


def consistency(cfg, text):
    """全文一致性检查：找前后说法对不上的地方。每条疑点引用的两处原文必须真的在文档里，否则丢弃。"""
    system = ('你是投标文件的审校。通读全文，找出前后矛盾或不一致的地方：同一事项的数字、日期、期限、数量、金额、'
              '公司或项目名称、承诺条款在不同位置说法不同。不要评价文风，不要提建议，只报确定的矛盾。\n'
              '输出一个 JSON 数组，每项形如 {"问题": "一句话说明矛盾在哪", "原文1": "从文档里逐字摘录的一小段", "原文2": "另一处逐字摘录的一小段"}。'
              '摘录必须与文档一字不差，每段 8 到 40 个字。没有发现矛盾就输出 []。只输出 JSON。')
    r = chat(cfg, system, text, 6000, 600)
    flat, kept, dropped = squash(text), [], 0
    for x in parse_json_list(r['text']):
        q1, q2 = squash(str(x.get('原文1', ''))), squash(str(x.get('原文2', '')))
        if len(q1) >= 4 and len(q2) >= 4 and q1 in flat and q2 in flat and q1 != q2:
            kept.append({'kind': 'AI：前后说法不一致', 'where': '“%s”与“%s”' % (q1[:20], q2[:20]),
                         'text': '%s　原文一：%s　原文二：%s' % (str(x.get('问题', ''))[:120], q1[:60], q2[:60])})
        else:
            dropped += 1
    return {'items': kept[:50], 'dropped': dropped, 'provider': r['provider'], 'model': r['model'], 'seconds': r['seconds'], 'chars': len(text)}


def read_tender(cfg, text):
    """读招标文件，列出要交的东西。只留下出处能在原文里找到的条目。"""
    system = ('你是投标专员。从招标文件里找出投标人必须提交的每一项材料（资格证明、承诺函、报价表、样品、保证金凭证等）。\n'
              '输出一个 JSON 数组，每项形如 {"名称": "材料名称", "出处": "从招标文件逐字摘录的要求原文，10 到 50 个字", "介质": "电子、纸件、样衣 三选一"}。'
              '摘录必须一字不差。只输出 JSON。')
    r = chat(cfg, system, text[:600000], 8000, 600)
    flat, out, seen = squash(text), [], set()
    for x in parse_json_list(r['text']):
        title, source = str(x.get('名称', '')).strip()[:60], str(x.get('出处', '')).strip()
        channel = x.get('介质') if x.get('介质') in ('电子', '纸件', '样衣') else '电子'
        if title and title not in seen and len(squash(source)) >= 6 and squash(source) in flat:
            seen.add(title)
            out.append({'title': title, 'source': source[:80], 'channel': channel})
    return {'items': out[:120], 'provider': r['provider'], 'model': r['model'], 'seconds': r['seconds']}
