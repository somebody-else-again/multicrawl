# -*- coding: utf-8 -*-
"""pytest 配置：把 src 加入 sys.path（支持 `pytest` 直接运行，无需安装包）。"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
