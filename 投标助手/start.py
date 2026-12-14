# -*- coding: utf-8 -*-
"""启动投标助手。双击“启动投标助手.bat”（Windows）或运行 python start.py。"""
import os, sys
if sys.version_info < (3, 8):
    sys.exit("需要 Python 3.8 或更高版本，当前是 " + sys.version.split()[0])
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "\u670d\u52a1\u7aef"))
import server
server.main()
