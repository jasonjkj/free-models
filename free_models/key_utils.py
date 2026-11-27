#!/usr/bin/env python3
"""key_utils.py — API key 解析（项目 .env 优先，回退环境变量）。

此前 client / watchdog / scan_sources 各写了一份逐字相同的 .env 解析，现统一到本模块。
`client.get_key` 仍以同名 re-export 暴露（对拍套件按此名比对），其余调用点直接 import 本函数。
"""
from __future__ import annotations

import os

from . import paths


def get_key(env_name: str) -> str:
    """读 API key：项目 .env 优先，回退环境变量。失败返回空串。"""
    try:
        with open(paths.env_path(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith(f"{env_name}="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return os.environ.get(env_name, "")
