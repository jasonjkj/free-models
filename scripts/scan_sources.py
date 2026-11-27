#!/usr/bin/env python3
"""仓库内 shim —— 实现已移入 free_models.scan_sources，此文件仅为兼容既有调用路径
（直接 `python3 scripts/scan_sources.py`）。
新入口：console 脚本 `free-models-scan-sources` 或 `python3 -m free_models.scan_sources`。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from free_models.scan_sources import main  # noqa: E402

if __name__ == "__main__":
    main()
