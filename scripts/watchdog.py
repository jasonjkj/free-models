#!/usr/bin/env python3
"""仓库内 shim —— 实现已移入 free_models.watchdog，此文件仅为兼容既有调用路径
（cron wrapper / 直接 `python3 scripts/watchdog.py`）。
新入口：console 脚本 `free-models-watchdog` 或 `python3 -m free_models.watchdog`。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from free_models.watchdog import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
