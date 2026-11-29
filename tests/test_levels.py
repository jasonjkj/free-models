"""levels 分级解析单测（全离线）。

覆盖：随包默认表 / 运行时覆盖合并 / 按排序分筛选与排序 / 无匹配回退全池 /
无 key 剔除 / adapter 免 key / 非法档位。
"""
import json

import pytest

from free_models import client, free_pool, levels


def _write_cfg(tmp_path, providers):
    p = tmp_path / "free_providers.json"
    p.write_text(json.dumps({"providers": providers}), encoding="utf-8")
    return str(p)


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.setattr(client, "_call_main_backend", lambda *a, **k: None)


def test_shipped_default_map_loads(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    lmap = levels.load_level_map()
    assert lmap["nvidia"]["mid"] == "minimaxai/minimax-m3.1-flash"
    assert levels.level_model("sensenova", "mid") == "sensenova-6.8-flash"
    assert levels.level_model("nope", "mid") is None


def test_runtime_override_merges_over_default(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    (tmp_path / "free_levels.json").write_text(json.dumps({
        "providers": {"nvidia": {"mid": "custom-mid"}}}), encoding="utf-8")
    lmap = levels.load_level_map()
    assert lmap["nvidia"]["mid"] == "custom-mid"      # 运行时覆盖
    assert lmap["nvidia"]["low"] == "minimaxai/minimax-m3.1-flash"  # 默认保留
    assert "openrouter" in lmap                        # 其他 provider 不受影响


def test_candidates_filters_by_level_and_orders_by_score(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(client, "get_key", lambda env: "k" if env else "")
    cfg = _write_cfg(tmp_path, [
        {"name": "nvidia", "base_url": "http://n", "api_key_env": "NVIDIA_API_KEY",
         "weight": 1.0, "models": ["minimaxai/minimax-m3.1-flash", "other-model"],
         "models_detail": []},
        {"name": "sensenova", "base_url": "http://s", "api_key_env": "SENSENOVA_API_KEY",
         "weight": 2.0, "models": ["sensenova-6.8-flash"], "models_detail": []},
    ])
    monkeypatch.setattr(free_pool, "CONFIG_PATH", cfg)
    out = levels.candidates("mid")
    # 两 provider 的 mid 模型都命中；sensenova 权重高 → 排前；nvidia 的 other-model 未命中被剔除
    assert [b["name"] for b in out] == ["sensenova", "nvidia"]
    assert {b["model"] for b in out} == {"sensenova-6.8-flash", "minimaxai/minimax-m3.1-flash"}


def test_candidates_fallback_when_no_level_match(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(client, "get_key", lambda env: "k" if env else "")
    cfg = _write_cfg(tmp_path, [
        {"name": "unknown-prov", "base_url": "http://u", "api_key_env": "U_KEY",
         "weight": 1.0, "models": ["whatever"], "models_detail": []},
    ])
    monkeypatch.setattr(free_pool, "CONFIG_PATH", cfg)
    out = levels.candidates("mid")
    assert [b["name"] for b in out] == ["unknown-prov"]   # 无匹配 → 回退全池


def test_candidates_excludes_backend_without_key(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(client, "get_key", lambda env: "")   # 一律无 key
    cfg = _write_cfg(tmp_path, [
        {"name": "nvidia", "base_url": "http://n", "api_key_env": "NVIDIA_API_KEY",
         "weight": 1.0, "models": ["stepfun-ai/step-5-preview"], "models_detail": []},
    ])
    monkeypatch.setattr(free_pool, "CONFIG_PATH", cfg)
    assert levels.candidates("mid") == []      # 命中但无 key → 剔除；回退也把它排除


def test_candidates_includes_adapter_without_key(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(client, "get_key", lambda env: "")   # 无 key
    cfg = _write_cfg(tmp_path, [
        {"name": "dummy", "base_url": "http://d", "api_key_env": "DUMMY_API_KEY",
         "adapter": "dummy", "weight": 1.0, "models": ["m"],
         "models_detail": []},
    ])
    monkeypatch.setattr(free_pool, "CONFIG_PATH", cfg)
    out = levels.candidates("high")
    assert len(out) == 1 and out[0]["adapter"] == "dummy"


def test_candidates_unknown_level_raises(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        levels.candidates("ultra")
