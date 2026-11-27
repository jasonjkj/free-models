#!/usr/bin/env python3
"""free_pool.py — 免费模型自适应池。

每个 (provider, model) 为唯一键，记录调用耗时/成败，自动调整权重排序。
配置表真源由 paths.providers_path() 定位（可用 FREE_MODELS_HOME 覆盖）。
"""
import json
import time
from typing import Optional

from . import config_bff, paths
from .io_utils import write_json_atomic

# 模块级常量：测试可 monkeypatch（CONFIG_PATH）
CONFIG_PATH = str(paths.providers_path())

ALPHA = 0.8           # 历史权重衰减
SPEED_WEIGHT = 1.0    # 速度因子权重
SUCCESS_WEIGHT = 2.0  # 成功率因子权重

# 冷却（A/B 分类，见 docs/COOLDOWN-NOTE.md）
COOLDOWN_SECONDS = 86400        # A 类默认冷却一天
# A 类：限流/超时/模型端点已变/其他 HTTP 异常 → 搁置一天再试
COOLDOWN_ERR_A = {"429", "000", "404", "410", "503"}
# B 类：key 失效/未开通/未配 key → 只标需人工，不冷却（冷却也解决不了）
COOLDOWN_ERR_B = {"401", "403", "no key", "nokey"}


def _load_config() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def _save_config(cfg: dict) -> None:
    write_json_atomic(CONFIG_PATH, cfg)


def _get_model(provider: dict, model_name: str) -> dict:
    """获取 provider 下指定 model 的 entry，不存在则初始化。"""
    for m in provider.get("models_detail", []):
        if m["model"] == model_name:
            return m
    entry = {
        "model": model_name,
        "weight": 1.0,
        "avg_ms": None,
        "success_rate": 1.0,
        "total_calls": 0,
        "total_success": 0,
        "cooldown_until": None,   # 冷却到期时间（epoch 秒），None=未冷却
        "cooldown_count": 0,      # 累计冷却次数
        "needs_manual": False,    # B 类需要人工介入标记
    }
    provider.setdefault("models_detail", []).append(entry)
    return entry


def _is_cooled(m: dict, now: float) -> bool:
    """冷却中：cooldown_until 非空且未过期。老配置缺字段（None）视作未冷却。"""
    until = m.get("cooldown_until")
    if not until:
        return False
    try:
        return float(until) > now
    except (TypeError, ValueError):
        return False


def _score(p: dict, m: dict) -> float:
    """排序分 = provider_weight × model_weight × (success_rate + ε)² / (avg_ms + 1)^0.3"""
    pw = float(p.get("weight", 1.0))
    mw = float(m.get("weight", 1.0))
    sr = float(m.get("success_rate", 1.0)) + 0.01
    avg = float(m.get("avg_ms") or 1000) + 1
    return pw * mw * (sr ** SUCCESS_WEIGHT) / (avg ** (SPEED_WEIGHT * 0.3))


def get_sorted() -> list[dict]:
    """按排序分降序的 backend 列表：{name, base_url, model, api_key_env, _score}。

    provider 开关：外层 config.yaml 的 `free_models.providers[{name, enabled}]` 按名覆盖
    JSON 里的 disabled（enabled:false=停用）。无覆盖项 → 完全按 JSON 原行为（保对拍）。
    """
    cfg = _load_config()
    overrides = config_bff.get_free_provider_overrides()
    providers = cfg.get("providers", [])
    results = []
    for p in providers:
        name = p.get("name")
        if name in overrides:
            disabled = not overrides[name]
        else:
            disabled = p.get("disabled", False)
        if disabled:
            continue
        if not p.get("models_detail"):
            p["models_detail"] = []
        models_detail = p["models_detail"]
        # models 是真源；models_detail 滞后的新增模型补进来（勿重复 append）
        for m_name in (p.get("models") or []):
            if not any(d.get("model") == m_name for d in models_detail):
                _get_model(p, m_name)
        now = time.time()
        for m in models_detail:
            # 冷却中的后端剔除（不进候选）
            if _is_cooled(m, now):
                continue
            entry = {
                "name": p["name"],
                "base_url": p["base_url"],
                "model": m["model"],
                "api_key_env": p["api_key_env"],
                "_score": _score(p, m),
            }
            # 带 adapter 的 provider 才透传 adapter 键（无则不出现，保持对拍集合一致）
            if p.get("adapter"):
                entry["adapter"] = p["adapter"]
            results.append(entry)
    results.sort(key=lambda x: -x["_score"])
    return results


def get_provider(name: str) -> dict:
    """按名取 provider 原始配置条目（adapter 读取 provider 级 option 用）；无则 {}。"""
    cfg = _load_config()
    for p in cfg.get("providers", []):
        if p.get("name") == name:
            return p
    return {}


def record_call(provider_name: str, model_name: str,
                duration_ms: float, success: bool,
                error: str | None = None) -> None:
    """记录一次调用结果，更新 avg_ms 和 success_rate（指数移动平均）。

    - `success=True`：清零冷却（冷却期间有一次成功即恢复回池）。
    - `success=False` 且 `error` 为 **A 类** 错误码 → 写冷却（默认一天）。
    - `success=False` 且 `error` 为 **B 类** 错误码 → 只标 needs_manual，不冷却。
    - `error=None`（旧调用、对拍路径）→ 仅更新 EMA，不触发冷却。
    """
    cfg = _load_config()
    for p in cfg.get("providers", []):
        if p["name"] != provider_name:
            continue
        m = _get_model(p, model_name)
        # 老配置缺冷却字段 → 补全（与 _get_model 新建 entry 保持一致，不伤 EMA/对拍）
        m.setdefault("cooldown_until", None)
        m.setdefault("cooldown_count", 0)
        m.setdefault("needs_manual", False)
        m["total_calls"] = m.get("total_calls", 0) + 1
        if success:
            m["total_success"] = m.get("total_success", 0) + 1
        old_avg = m.get("avg_ms")
        m["avg_ms"] = duration_ms if old_avg is None else old_avg * ALPHA + duration_ms * (1 - ALPHA)
        old_sr = m.get("success_rate", 1.0)
        m["success_rate"] = round(old_sr * ALPHA + (1.0 if success else 0.0) * (1 - ALPHA), 4)
        # ---- 冷却（A/B 分流）----
        if not success and error:
            err = str(error)
            if err in COOLDOWN_ERR_A:
                m["cooldown_until"] = time.time() + COOLDOWN_SECONDS
                m["cooldown_count"] = m.get("cooldown_count", 0) + 1
            elif err in COOLDOWN_ERR_B:
                m["needs_manual"] = True       # 只标记，不冷却
        elif success:
            m["cooldown_until"] = None          # 成功即恢复
            m["needs_manual"] = False
        break
    _save_config(cfg)


def get_fastest() -> Optional[dict]:
    """排序分最高的 backend（无则 None）。"""
    sorted_list = get_sorted()
    return sorted_list[0] if sorted_list else None


if __name__ == "__main__":
    print("=== 当前排序 ===")
    for b in get_sorted():
        print(f"  {b['name']:15s} | {b['model']:40s} | score={b['_score']:.4f}")
    fastest = get_fastest()
    if fastest:
        print(f"推荐: {fastest['name']}/{fastest['model']}")
