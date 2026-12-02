# -*- coding: utf-8 -*-
"""pytest 配置：把 src 加入 sys.path（支持 `pytest` 直接运行，无需安装包）。"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # tests/ 的上一级 = 仓库根
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)
