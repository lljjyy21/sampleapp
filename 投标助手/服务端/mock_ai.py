# -*- coding: utf-8 -*-
"""假的 AI 服务，接口写法和 Kimi、DeepSeek、本地模型一样，只供测试用：不联网、不花钱。
运行：python 服务端/mock_ai.py ，然后在“设置”页把“局域网里的本地模型”的地址填成 http://127.0.0.1:8766/v1。"""
import argparse, json, re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


SEEN = '第三章 投标人须知\n投标人须提供营业执照复印件。投标人应提交法定代表人授权书；投标人须提交西服样衣两套。\n其他条款。其他条款。其他条款。其他条款。其他条款。其他条款。'


def answer(system, user):
    if not isinstance(user, str):       # 带图片的请求：假装把图片里的字抄出来
        return SEEN if any(part.get('type') == 'image_url' and part['image_url']['url'].startswith('data:image/') for part in user) else '（无文字）'
    if '只回复一个字' in system:
        return '通'
    if '审校' in system:      # 一致性检查：一条真的（两处原文都在），一条编的（原文不存在，应被程序丢弃）
        days = re.findall(r'[^。\n]{0,12}交货期[^。\n]{0,12}', user)
        out = [{'问题': '这是模型编出来的，原文里没有', '原文1': '这句话文档里根本不存在一二三', '原文2': '这句也不存在四五六七'}]
        if len(set(days)) >= 2:
            out.append({'问题': '交货期前后说法不一致', '原文1': days[0], '原文2': [d for d in days if d != days[0]][0]})
        return '检查结果如下：\n```json\n' + json.dumps(out, ensure_ascii=False) + '\n```'
    if '履约专员' in system:  # 找承诺：带“承诺、保证、质保期、交货期”的句子，外加一条原话是编的
        out = [{'承诺': m.group(0).strip()[:40], '原话': m.group(0).strip(), '期限': (re.search(r'\d+\s*(天|小时|年|个月)', m.group(0)) or re.search('', '')).group(0)}
               for m in re.finditer(r'[^。；\n]{0,30}(承诺|保证|质保期|交货期)[^。；\n]{2,30}', user)]
        return json.dumps(out + [{'承诺': '免费提供十年备件', '原话': '标书里并没有写这句话一二三四', '期限': '十年'}], ensure_ascii=False)
    if '投标专员' in system:  # 读标：按“须提供/应提交”找，外加一条出处是编的
        out = [{'名称': m.group(2).strip('。；，、 '), '出处': m.group(0), '介质': '样衣' if '样' in m.group(2) else '电子'}
               for m in re.finditer(r'(须提供|应提交|须提交)([^。；\n]{2,30})', user)]
        return json.dumps(out + [{'名称': '编出来的材料', '出处': '招标文件里没有这句话的出处', '介质': '电子'}], ensure_ascii=False)
    text = user.split('原文：\n', 1)[-1]
    if '加数字' in user:
        return text + '我公司年产能达 500 万套。'
    if '空回答' in user:
        return ''
    return '“' + text.replace('我们', '我方').replace('很好', '稳定可靠') + '”'


class Handler(BaseHTTPRequestHandler):
    calls = []

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)).decode('utf-8'))
        Handler.calls.append({'path': self.path, 'auth': self.headers.get('Authorization'), 'model': body.get('model'), 'image': not isinstance(body['messages'][-1]['content'], str)})
        if getattr(self.server, 'refuse', False):
            raw, code = json.dumps({'error': {'message': 'Incorrect API key'}}).encode(), 401
        else:
            system, user = body['messages'][0]['content'], body['messages'][-1]['content']
            raw, code = json.dumps({'choices': [{'message': {'role': 'assistant', 'content': answer(system, user)}, 'finish_reason': 'stop'}],
                                    'usage': {'total_tokens': len(system) + len(str(user))}}, ensure_ascii=False).encode('utf-8'), 200
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def start(port=0, refuse=False):
    srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    srv.refuse = refuse
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8766)
    srv = start(ap.parse_args().port)
    print('假 AI 服务已启动：http://127.0.0.1:%d/v1' % srv.server_address[1])
    threading.Event().wait()
