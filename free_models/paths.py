#!/usr/bin/env python3
"""paths.py — 运行态路径单锚点。

换部署环境（或测试）只改这里 / 只设 FREE_MODELS_HOME。
优先级：环境变量 FREE_MODELS_HOME > ~/.config/free-models
"""
import os
from pathlib import Path

HOME_ENV = "FREE_MODELS_HOME"
CONFIG_ENV = "FREE_MODELS_CONFIG"


def home() -> Path:
    """运行态根目录（配置表 / .env / config.yaml 落此）。"""
    env = os.environ.get(HOME_ENV)
    return Path(env).expanduser() if env else Path.home() / ".config" / "free-models"


def providers_path() -> Path:
    """免费模型配置表（provider 真源）。"""
    return home() / "free_providers.json"


def env_path() -> Path:
    """API key 的 .env 文件。"""
    return home() / ".env"


def config_path() -> Path:
    """项目 config.yaml（resolve 主后端用）。"""
    env = os.environ.get(CONFIG_ENV)
    return Path(env).expanduser() if env else home() / "config.yaml"
