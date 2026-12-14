# -*- coding: utf-8 -*-
"""批量按新版 VI 统一 Word 标书格式的命令行工具。只用 Python 标准库，不需要启动投标助手服务。

用法：
  python vi_tool.py 文件或文件夹 [更多文件或文件夹 ...]      统一格式
  python vi_tool.py --check 文件或文件夹 ...                 只检查，不生成文件

  Windows 上可以直接把文件或文件夹拖到“一键统一格式.bat”上。

输出：
  单个文件   -> 同一文件夹下的  原名_新版VI.docx
  一个文件夹 -> 旁边新建的      文件夹名_新版VI/（保持里面的子文件夹结构）
  原文件一律不改。每次运行都会在输出位置写一份“格式统一报告.md”。
"""
import argparse, os, sys, time
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '服务端'))
import vi

SUFFIX = '_新版VI'


def collect(paths, out):
    """把输入整理成 [(源文件, 目标文件)]。"""
    jobs, missing = [], []
    for raw in paths:
        p = os.path.abspath(raw.strip('"'))
        if os.path.isdir(p):
            target = os.path.join(out, os.path.basename(p) + SUFFIX) if out else p.rstrip('\\/') + SUFFIX
            for base, dirs, files in os.walk(p):
                dirs[:] = [d for d in dirs if not d.startswith(('.', '_')) and not d.endswith(SUFFIX)]
                for n in sorted(files):
                    if n.lower().endswith('.docx') and not n.startswith('~$') and not os.path.splitext(n)[0].endswith(SUFFIX):
                        src = os.path.join(base, n)
                        jobs.append((src, os.path.join(target, os.path.relpath(src, p))))
        elif os.path.isfile(p) and p.lower().endswith('.docx'):
            stem = os.path.splitext(os.path.basename(p))[0]
            jobs.append((p, os.path.join(out or os.path.dirname(p), stem + SUFFIX + '.docx')))
        else:
            missing.append(raw)
    return jobs, missing


def work(job):
    src, dst, meta, only_check = job
    t = time.time()
    try:
        if only_check:
            c = vi.check(src)
            return {'src': src, 'ok': True, 'before': c['total'], 'after': None, 'items': c['items'], 'notes': [], 'sec': time.time() - t}
        before = vi.check(src)['total']
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        m = dict(meta)
        m.setdefault('project', os.path.splitext(os.path.basename(src))[0])
        r = vi.unify(src, dst, m)
        return {'src': src, 'dst': dst, 'ok': True, 'before': before, 'after': r['check']['total'], 'items': r['check']['items'],
                'notes': r['notes'][:-1], 'sec': time.time() - t}
    except Exception as e:
        return {'src': src, 'ok': False, 'error': str(e) or type(e).__name__, 'sec': time.time() - t}


def main(argv=None):
    ap = argparse.ArgumentParser(description='批量按新版 VI 统一 Word 标书格式', add_help=True)
    ap.add_argument('paths', nargs='*', help='.docx 文件或文件夹，可以多个')
    ap.add_argument('--check', action='store_true', help='只检查偏差，不生成文件')
    ap.add_argument('--out', help='输出到这个文件夹（默认放在原文件旁边）')
    ap.add_argument('--project', help='页眉和封面上的项目名称（默认用文件名）')
    ap.add_argument('--doc-name', default='投标文件', help='文件名称，默认“投标文件”')
    ap.add_argument('--copy', default='正本', choices=['正本', '副本'])
    ap.add_argument('--cover', default='none', choices=['none', 'keep', 'add'], help='none 无封面全文统一；keep 第一节是封面保持原样；add 加 VI 封面')
    ap.add_argument('--project-no', default='', help='封面上的项目编号（--cover add 时用）')
    ap.add_argument('--workers', type=int, default=min(4, os.cpu_count() or 1), help='同时处理几个文件')
    a = ap.parse_args(argv)
    if not a.paths:
        ap.print_help()
        return 2
    out = os.path.abspath(a.out) if a.out else None
    jobs, missing = collect(a.paths, out)
    for m in missing:
        print('跳过（不是 .docx 文件或文件夹）：' + m)
    if not jobs:
        print('没有找到要处理的 .docx 文件。老的 .doc 请先用 Word 另存为 .docx。')
        return 1
    meta = {'doc_name': a.doc_name, 'copy': a.copy, 'cover': a.cover, 'project_no': a.project_no}
    if a.project:
        meta['project'] = a.project
    tasks = [(s, d, meta, a.check) for s, d in jobs]
    t0 = time.time()
    print('%s %d 个文件 …' % ('检查' if a.check else '统一', len(tasks)))
    if len(tasks) > 1 and a.workers > 1:
        with ProcessPoolExecutor(max_workers=a.workers) as pool:
            results = list(pool.map(work, tasks))
    else:
        results = [work(t) for t in tasks]
    lines = ['# 格式统一报告', '', time.strftime('%Y-%m-%d %H:%M') + ' · VI：' + vi.load_vi()['name'], '',
             '| 文件 | 结果 | 原有偏差 | %s | 用时 |' % ('—' if a.check else '统一后偏差'), '|---|---|---|---|---|']
    failed = left = 0
    for r in results:
        name = os.path.basename(r['src'])
        if not r['ok']:
            failed += 1
            print('  失败  %s：%s' % (name, r['error']))
            lines.append('| %s | 失败：%s | | | |' % (name, r['error']))
            continue
        state = '符合 VI' if (r['before'] if a.check else r['after']) == 0 else '有偏差'
        left += state == '有偏差'
        print('  %s  %s（%s%.1f 秒）' % (state, name, '%d 处偏差，' % r['before'] if a.check else '%d → %d 处，' % (r['before'], r['after']), r['sec']))
        lines.append('| %s | %s | %d | %s | %.1f 秒 |' % (name, state, r['before'], '' if a.check else r['after'], r['sec']))
    lines.append('')
    for r in results:
        detail = r.get('items') or []
        if r['ok'] and (detail or r['notes']):
            lines += ['## ' + os.path.basename(r['src']), ''] + ['- %s：%d 处（如 %s）' % (i['label'], i['count'], '、'.join(i['examples'][:3])) for i in detail]
            lines += ['- ' + n for n in r['notes']] + ['']
    lines.append('用 Word 打开统一后的文件时会提示“是否更新域”，请选“是”，目录和页码才会刷新。')
    report_dir = out or (os.path.dirname(jobs[0][1]) if len({os.path.dirname(d) for _, d in jobs}) == 1 else os.path.commonpath([d for _, d in jobs]))
    if a.check:
        first = os.path.abspath(a.paths[0].strip('"'))
        report_dir = out or (first if os.path.isdir(first) else os.path.dirname(first))
    os.makedirs(report_dir, exist_ok=True)
    report = os.path.join(report_dir, '格式统一报告.md')
    with open(report, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print('共 %d 个文件，%d 个失败，%d 个仍有偏差，总用时 %.1f 秒。' % (len(results), failed, left, time.time() - t0))
    print('报告：' + report)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
