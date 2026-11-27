#!/usr/bin/env python3
"""config_bff.py — 项目 config.yaml 统一读取代理。

只读本项目自带 config.yaml（路径经 paths.config_path()，可用 FREE_MODELS_CONFIG 覆盖），
不读任何外部部署的 config.yaml。

主后端解析（get_main_backend）默认关闭：config 里 main_backend.enabled 非真 → 返回 None。
只有显式开启且 name/base_url/model/api_key_env 齐全时才返回 dict——避免把「免费全失败
→ 退主接口补档」这类生产策略静默拖进独立项目。
"""
from . import paths

_cache = None
_MAIN_BACKEND_PROVIDER = None

# free_models 运行参数出厂默认（config.yaml 的 `free_models:` 段未提供时回退）。
# 值 = 历史硬编码默认，保证不配也行、行为与现状一致。
_RUNTIME_DEFAULTS = {
    "default_level": "mid",      # create() 缺省档位：low / mid / high
    "timeout": 20,               # 单次后端调用超时（秒）
    "history_limit": 40,         # 单会话缓存保留的最近消息条数
    "max_session_files": 10,     # 落盘会话缓存文件上限
}


def load() -> dict:
    """幂等缓存读 config.yaml；失败静默返回空 dict，永不上抛。"""
    global _cache
    if _cache is None:
        try:
            import yaml
            with open(paths.config_path(), encoding="utf-8") as f:
                _cache = yaml.safe_load(f) or {}
        except Exception:
            _cache = {}
    return _cache


def reset_cache() -> None:
    """清缓存（测试用）。"""
    global _cache
    _cache = None


def get_runtime_settings() -> dict:
    """free-models 运行参数：config.yaml 的 `free_models:` 段 + 出厂默认值合取。

    - `default_level`: 有效档位字符串
    - `timeout` / `history_limit` / `max_session_files`: 数值（含 int / float，非 bool）
    配置缺失 / 无效 → 回退出厂默认，保证「用户没给就走默认值」。
    """
    out = dict(_RUNTIME_DEFAULTS)
    sec = load().get("free_models")
    if isinstance(sec, dict):
        for k in _RUNTIME_DEFAULTS:
            v = sec.get(k)
            if k == "default_level":
                from .levels import LEVELS   # 延迟导入避免循环；档位合法集单一真源在 levels
                if isinstance(v, str) and v.strip() in LEVELS:
                    out[k] = v.strip()
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                out[k] = v
    return out


def get_free_provider_overrides() -> dict:
    """外层开关注入：`free_models.providers: [{name, enabled}]` → {name: enabled(bool)}。

    按名覆盖 free_providers.json 里 provider 的启用/停用（`enabled: false` = 停用）。
    段缺失 / 非 list / 条目缺 name 或 enabled 非布尔 → 忽略。整段缺失 → {}。
    返回 {} 时各层完全按 JSON 原有行为（保对拍）。
    """
    sec = load().get("free_models")
    if not isinstance(sec, dict):
        return {}
    providers = sec.get("providers")
    if not isinstance(providers, list):
        return {}
    out = {}
    for item in providers:
        if (isinstance(item, dict)
                and isinstance(item.get("name"), str) and item.get("name")
                and isinstance(item.get("enabled"), bool)):
            out[item["name"]] = item["enabled"]
    return out


def set_main_backend_provider(provider) -> None:
    """安装宿主动态主后端解析器；传 None 恢复内置解析。"""
    global _MAIN_BACKEND_PROVIDER
    _MAIN_BACKEND_PROVIDER = provider



def get_main_backend():
    """返回主后端 dict；main_backend 段缺失 / enabled 非真 / 字段不全 → None。"""
    if _MAIN_BACKEND_PROVIDER is not None:
        try:
            return _MAIN_BACKEND_PROVIDER()
        except Exception:
            return None
    try:
        mb = load().get("main_backend") or {}
        if not mb.get("enabled"):
            return None
        base_url = str(mb.get("base_url") or "")
        model = str(mb.get("model") or "")
        api_key_env = str(mb.get("api_key_env") or "")
        if not (base_url and model and api_key_env):
            return None
        return {
            "name": str(mb.get("name") or "main"),
            "base_url": base_url,
            "model": model,
            "api_key_env": api_key_env,
            "api_mode": str(mb.get("api_mode") or "chat_completions"),
        }
    except Exception:
        return None
