# -*- coding: utf-8 -*-
"""交接清单：把一个项目“标书里答应了什么、交了什么、还有什么没办完”导出成一份 Word，版式按新版 VI。
只读项目数据，不改项目。"""
import os, zipfile

import rules, vi

W = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
     'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
esc = lambda s: str(s if s is not None else '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def para(text, style=None):
    return '<w:p><w:pPr>%s</w:pPr><w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % ('<w:pStyle w:val="%s"/>' % style if style else '', esc(text))


def table(rows, widths):
    grid = '<w:tblGrid>%s</w:tblGrid>' % ''.join('<w:gridCol w:w="%d"/>' % w for w in widths)
    cell = lambda text, w: '<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/></w:tcPr>%s</w:tc>' % (w, para(text))
    edge = ''.join('<w:%s w:val="single" w:sz="4" w:space="0" w:color="auto"/>' % k for k in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'))
    body = ''.join('<w:tr>%s</w:tr>' % ''.join(cell(c, w) for c, w in zip(r, widths)) for r in rows)
    return '<w:tbl><w:tblPr><w:tblW w:w="%d" w:type="dxa"/><w:tblBorders>%s</w:tblBorders></w:tblPr>%s%s</w:tbl>' % (sum(widths), edge, grid, body)


def blocks(p):
    """交接清单的内容：[('h', 标题) | ('p', 一段话) | ('t', 行列表, 列宽)]。"""
    res = p.get('result') or {}
    short = lambda f: '%s（摘要 %s）' % (f['name'], f['hash'][:12]) if f else '—'
    out = [('title', '交接清单'), ('h', '一、项目概况'),
           ('t', [['事项', '内容'], ['项目及标段', p['title']], ['招标方', p.get('customer') or '—'], ['递交截止', p['deadline']],
                  ['开标结果', '%s%s（%s 于 %s 登记）' % (res['kind'], '，' + res['note'] if res.get('note') else '', res['who'], res['time'][:16]) if res else '尚未登记'],
                  ['递交的稿次', '第 %d 稿' % p['revision']], ['签毕件', short(p.get('sealed'))], ['授权放行', p.get('released') or '—']], [2200, 6800]),
           ('h', '二、承诺清单')]
    cs = p.get('commitments') or []
    if cs:
        out += [('p', '以下是标书里向招标方作出的承诺，由责任人负责兑现。'),
                ('t', [['序号', '承诺内容', '标书出处', '责任人', '期限']] + [[str(n), c['text'], c['source'] or '—', c['owner'], c['due'] or '—'] for n, c in enumerate(cs, 1)],
                 [700, 3600, 2300, 1100, 1300])]
    else:
        out.append(('p', '本项目没有登记承诺。'))
    out += [('h', '三、交付物与凭据'),
            ('t', [['序号', '章节或交付物', '出处', '负责人', '凭据', '有效期至']]
             + [[str(n), i['title'], i['source'], i['owner'], (i.get('evidence') or {}).get('name', '—'), (i.get('evidence') or {}).get('expires') or '—']
                for n, i in enumerate(p['items'], 1)], [700, 2300, 1700, 1100, 2000, 1200]),
            ('h', '四、递交回执')]
    out.append(('t', [['介质', '回执文件']] + [[r['channel'], short(r['file'])] for r in p['receipts']], [1500, 7500]) if p['receipts'] else ('p', '尚未登记回执。'))
    out.append(('h', '五、收尾事项'))
    fs = p.get('followups') or []
    if fs:
        out.append(('t', [['序号', '事项', '负责人', '期限', '办理情况']]
                    + [[str(n), f['title'], f['owner'] or '未指定', f['due'] or '—',
                        '%s（%s，%s）' % (f['done']['note'], f['done']['who'], f['done']['time'][:10]) if f['done'] else '未办结'] for n, f in enumerate(fs, 1)],
                    [700, 2800, 1100, 1300, 3100]))
    else:
        out.append(('p', '登记开标结果后列出。'))
    notes = []
    for k, v in (p.get('read_dropped') or {}).items():
        notes.append(['读标时读到、未列入必交件', k, '%s（%s）' % (v['reason'], v['who'])])
    v_ = p.get('vi') or {}
    if v_.get('waived'):
        notes.append(['保留的格式偏差', '%d 处不符合新版 VI' % v_['total'], v_['waived']])
    if v_.get('content_ok'):
        notes.append(['内容疑点的核对结论', '%d 处' % (v_.get('content') or {}).get('total', 0), '%s（%s）' % (v_['content_ok'].get('note', ''), v_['content_ok'].get('by', ''))])
    if notes:
        out += [('h', '六、制作过程中的决定'), ('t', [['类别', '对象', '决定和理由']] + notes, [2400, 2600, 4000])]
    return out


def build(p, dst, company=''):
    """生成交接清单 Word（新版 VI）。返回 VI 检查结果里的偏差数（应为 0）。"""
    body = ''.join(para(b[1], '1') if b[0] == 'title' else para(b[1], '2') if b[0] == 'h' else para(b[1]) if b[0] == 'p' else table(b[1], b[2]) + para('')
                   for b in blocks(p))
    body += '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="851" w:footer="992" w:gutter="0"/></w:sectPr>'
    files = {
        '[Content_Types].xml': '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                               '<Default Extension="xml" ContentType="application/xml"/>'
                               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                               '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>',
        '_rels/.rels': '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                       'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        'word/_rels/document.xml.rels': '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                                        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        'word/document.xml': '<w:document %s><w:body>%s</w:body></w:document>' % (W, body),
        'word/styles.xml': ('<w:styles %s><w:style w:type="paragraph" w:default="1" w:styleId="a"><w:name w:val="Normal"/></w:style>'
                            '<w:style w:type="paragraph" w:styleId="1"><w:name w:val="heading 1"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
                            '<w:style w:type="paragraph" w:styleId="2"><w:name w:val="heading 2"/><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style></w:styles>' % W),
    }
    raw = dst + '.raw'
    with zipfile.ZipFile(raw, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + data)
    try:
        meta = {'project': p['title'], 'doc_name': '交接清单', 'cover': 'none'}
        if company:
            meta['company'] = company
        vi.unify(raw, dst, meta)
    finally:
        os.remove(raw)
    return vi.check(dst)['total']
