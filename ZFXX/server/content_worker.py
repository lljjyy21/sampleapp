"""Bounded local subprocess for parsing documents. Only accepts data over its input pipe."""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path


def main():
    if os.name == "posix":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (65, 70))
        resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
        resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024**2, 64 * 1024**2))
    from . import content
    packet = json.loads(sys.stdin.buffer.read(24 * 1024**2))
    file = base64.b64decode(packet["data"], validate=True)
    text, name = packet["text"], packet["filename"]
    operation = sys.argv[1]
    if operation == "extract":
        try:
            result = content._extract(file, name).encode("utf8")
        except content.FileProblem as exc:
            message = str(exc)
        except subprocess.TimeoutExpired:
            message = "文件转换或识别超时，请缩小图片或拆分文档。"
        except Exception:
            ext = Path(name).suffix.lower()
            if ext in content.IMAGE_TYPES:
                message = "图片无法解码，请确认文件完整，并以 PNG、JPEG 或 WebP 重新导出。"
            elif ext == ".pdf":
                message = "无法打开 PDF，请检查文件是否完整或受密码保护，并重新导出。"
            else:
                message = "无法读取 Word 文档，请检查文件是否完整，并另存为 DOCX。"
        else:
            sys.stdout.buffer.write(result)
            return
        sys.stdout.buffer.write(b"FILE:" + message.encode("utf8"))
        sys.exit(2)
    elif operation == "count":
        result = str(content._page_count(text, file, name)).encode()
    elif operation == "render":
        result = content._render_page(text, packet["page"], packet["watermark"], file, name)
    else:
        raise ValueError("Unknown operation")
    sys.stdout.buffer.write(result)


if __name__ == "__main__":
    main()
