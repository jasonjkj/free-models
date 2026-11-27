#!/usr/bin/env python3
"""levels.py — 免费模型分级（low / mid / high）→ 候选后端解析。

分级真源（按优先级合并）：
  1) **运行时覆盖**：`$FREE_MODELS_HOME/free_levels.json`
     shape: {"providers": {"<name>": {"low": "<model>", "mid": "<model>", "high": "<model>"}}}
  2) **随包默认表**：`free_models/data/levels.json`（镜像 skill 产物
     `output/free-models-skill/providers/*.json`；非密钥、功能必需，属 package_data 刻意例外）

与运行时池 `free_providers.json` 交叉：只保留「已启用 + 有 key（或 adapter 免 key）」的
(provider, model)，按 `free_pool` 实时排序分降序返回。**某档无匹配 → 回退全池**（best-effort，
不抛异常，保证没有分级配置时也能用）。

分级语义（见 `.skills/free-models-skill/SKILL.md` §3）：
  low  = 几 B 小模型（翻译/抽取）；mid = 主流通用（**默认档**）；high = 大参数/推理型（救急）。
"""
from __future__ import annotations

import json

from . import config_bff, free_pool, paths

LEVELS = ("low", "mid", "high")
DEFAULT_LEVEL = "mid"
# 默认档外层可配：config.yaml 的 free_models.default_level（无效则保持 mid）。
_level_cfg = config_bff.get_runtime_settings().get("default_level")
if _level_cfg in LEVELS:
    DEFAULT_LEVEL = _level_cfg


def _load_json(path) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _default_map() -> dict:
    """随包默认分级表（package_data）；读不到返回 {}。"""
    try:
        from importlib.resources import files
        payload = files("free_models") / "data" / "levels.json"
        data = json.loads(payload.read_text(encoding="utf-8"))
        return data.get("providers", {}) if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_level_map() -> dict:
    """合并后的 provider→{low,mid,high} 表：默认表打底，运行时 `free_levels.json` 覆盖。"""
    merged = {k: dict(v) for k, v in _default_map().items() if isinstance(v, dict)}
    runtime = _load_json(paths.home() / "free_levels.json").get("providers", {})
    if isinstance(runtime, dict):
        for name, lv in runtime.items():
            if isinstance(lv, dict):
                merged.setdefault(name, {}).update(lv)
    return merged


def level_model(provider_name: str, level: str) -> str | None:
    """某 provider 在某档的模型 id；无则不返回（None）。"""
    lv = load_level_map().get(provider_name) or {}
    v = lv.get(level)
    return v if isinstance(v, str) and v.strip() else None


def usable(backend: dict) -> bool:
    """后端可用性：带 adapter 的免 key 恒可用；其余要求对应 API key 非空。"""
    if backend.get("adapter"):
        return True
    from . import client
    return bool(client.get_key(backend.get("api_key_env", "")))


def candidates(level: str = DEFAULT_LEVEL) -> list[dict]:
    """该档的候选后端列表（`{name, base_url, model, api_key_env[, adapter]}`），按排序分降序。

    命中分级表且可用的 (provider, model) 优先；一个都没有 → 回退「全池可用后端」。
    """
    if level not in LEVELS:
        raise ValueError(f"unknown level: {level!r}（应为 {LEVELS}）")
    pool = free_pool.get_sorted()
    lmap = load_level_map()
    picked = [
        b for b in pool
        if (lmap.get(b["name"]) or {}).get(level) == b.get("model") and usable(b)
    ]
    if picked:
        return picked
    return [b for b in pool if usable(b)]
