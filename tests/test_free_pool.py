import json

import pytest

from free_models import free_pool


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    p = tmp_path / "free_providers.json"
    p.write_text(json.dumps({"providers": [
        {"name": "fast", "base_url": "http://fast", "api_key_env": "FAST_KEY",
         "weight": 1.0, "models": ["m1"],
         "models_detail": [{"model": "m1", "weight": 1.0, "avg_ms": 100, "success_rate": 1.0}]},
        {"name": "slow", "base_url": "http://slow", "api_key_env": "SLOW_KEY",
         "weight": 1.0, "models": ["m2"],
         "models_detail": [{"model": "m2", "weight": 1.0, "avg_ms": 900, "success_rate": 1.0}]},
        {"name": "off", "base_url": "http://off", "api_key_env": "OFF_KEY",
         "disabled": True, "models": ["m3"]},
    ]}), encoding="utf-8")
    monkeypatch.setattr(free_pool, "CONFIG_PATH", str(p))
    return p


def test_get_sorted_orders_by_score(cfg):
    out = free_pool.get_sorted()
    assert [b["name"] for b in out] == ["fast", "slow"]
    assert out[0]["_score"] > out[1]["_score"]


def test_disabled_provider_excluded(cfg):
    assert all(b["name"] != "off" for b in free_pool.get_sorted())


def test_models_backfilled_into_detail(cfg):
    data = json.loads(cfg.read_text())
    data["providers"][0]["models"].append("m1b")
    cfg.write_text(json.dumps(data))
    models = [b["model"] for b in free_pool.get_sorted() if b["name"] == "fast"]
    assert "m1b" in models


def test_record_call_updates_ema(cfg):
    free_pool.record_call("fast", "m1", 200.0, success=True)
    m = json.loads(cfg.read_text())["providers"][0]["models_detail"][0]
    assert m["total_calls"] == 1
    assert m["total_success"] == 1
    assert m["avg_ms"] == pytest.approx(100 * 0.8 + 200 * 0.2)


def test_get_fastest_returns_top(cfg):
    assert free_pool.get_fastest()["name"] == "fast"


# ---- 冷却（docs/COOLDOWN-NOTE.md）----

def _detail(p, name="fast", model="m1"):
    return next(m for m in p["providers"]
                if m["name"] == name)["models_detail"][0]


def test_a_cool_429_excludes_from_sorted(cfg):
    free_pool.record_call("fast", "m1", 300.0, success=False, error="429")
    m = _detail(json.loads(cfg.read_text()))
    assert m["cooldown_until"] > 0
    assert m["cooldown_count"] == 1
    # 冷却中 → 从候选剔除
    names = [b["name"] for b in free_pool.get_sorted()]
    assert "fast" not in names
    assert "slow" in names


def test_b_401_marks_manual_no_cooldown(cfg):
    free_pool.record_call("fast", "m1", 300.0, success=False, error="401")
    m = _detail(json.loads(cfg.read_text()))
    assert m["needs_manual"] is True
    assert m["cooldown_until"] is None       # 不冷却
    # 401 不剔除（仍可被选到，便于后续人工介入/换 key)
    assert "fast" in [b["name"] for b in free_pool.get_sorted()]


def test_success_clears_cooldown(cfg):
    free_pool.record_call("fast", "m1", 300.0, success=False, error="503")
    free_pool.record_call("fast", "m1", 100.0, success=True)
    m = _detail(json.loads(cfg.read_text()))
    assert m["cooldown_until"] is None
    assert m["needs_manual"] is False
    assert "fast" in [b["name"] for b in free_pool.get_sorted()]


def test_no_error_stays_legacy_no_cooldown(cfg):
    """对拍兼容：无 error 的失败调用只走 EMA，不触发冷却。"""
    free_pool.record_call("fast", "m1", 300.0, success=False)
    m = _detail(json.loads(cfg.read_text()))
    assert m.get("cooldown_until") is None
    assert m.get("needs_manual") is False


def test_expired_cooldown_returns_to_pool(cfg):
    free_pool.record_call("fast", "m1", 300.0, success=False, error="429")
    p = json.loads(cfg.read_text())
    _detail(p)["cooldown_until"] = 0   # 已过期
    cfg.write_text(json.dumps(p, ensure_ascii=False))
    assert "fast" in [b["name"] for b in free_pool.get_sorted()]


def test_legacy_no_cooldown_field_not_cooled(cfg):
    """老配置 models_detail 无 cooldown 字段 → 视作未冷却。"""
    assert "fast" in [b["name"] for b in free_pool.get_sorted()]
