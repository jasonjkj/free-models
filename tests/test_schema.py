"""free_providers.json 字段 schema 单测。

锁定 README「配置参考」里记录的字段契约：provider 级/模型级权重、`disabled`、
稀疏 `models_detail` 容错、`avg_ms` 缺省、示例文件字段完整性。
离线、无网络。
"""
import json
from pathlib import Path

import pytest

from free_models import free_pool

REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_cfg(tmp_path, monkeypatch, providers):
    p = tmp_path / "free_providers.json"
    p.write_text(json.dumps({"providers": providers}), encoding="utf-8")
    monkeypatch.setattr(free_pool, "CONFIG_PATH", str(p))
    return p


def _prov(name, weight=1.0, models=None, detail=None, **extra):
    return {
        "name": name, "base_url": f"http://{name}", "api_key_env": f"{name.upper()}_KEY",
        "weight": weight,
        "models": models if models is not None else ["m"],
        "models_detail": detail if detail is not None else [
            {"model": "m", "weight": 1.0, "avg_ms": 100,
             "success_rate": 1.0, "total_calls": 0, "total_success": 0}],
        **extra,
    }


def test_provider_weight_affects_score(tmp_path, monkeypatch):
    _write_cfg(tmp_path, monkeypatch, [
        _prov("heavy", weight=2.0),
        _prov("light", weight=1.0),
    ])
    out = free_pool.get_sorted()
    assert [b["name"] for b in out] == ["heavy", "light"]
    assert out[0]["_score"] == pytest.approx(out[1]["_score"] * 2.0)


def test_model_weight_affects_score(tmp_path, monkeypatch):
    _write_cfg(tmp_path, monkeypatch, [
        _prov("only", detail=[
            {"model": "mw", "weight": 3.0, "avg_ms": 100, "success_rate": 1.0},
            {"model": "ow", "weight": 1.0, "avg_ms": 100, "success_rate": 1.0},
        ]),
    ])
    scores = {b["model"]: b["_score"] for b in free_pool.get_sorted()}
    assert scores["mw"] == pytest.approx(scores["ow"] * 3.0)


def test_avg_ms_null_uses_default(tmp_path, monkeypatch):
    _write_cfg(tmp_path, monkeypatch, [
        _prov("nullavg", detail=[
            {"model": "m", "weight": 1.0, "avg_ms": None, "success_rate": 1.0}]),
        _prov("kavg", detail=[
            {"model": "m", "weight": 1.0, "avg_ms": 1000, "success_rate": 1.0}]),
    ])
    out = free_pool.get_sorted()
    assert out[0]["_score"] == pytest.approx(out[1]["_score"])


def test_sparse_models_detail_missing_fields_tolerated(tmp_path, monkeypatch):
    """只有 model 字段的稀疏条目：record_call 不得 KeyError，且补齐计数器/权重。"""
    p = _write_cfg(tmp_path, monkeypatch, [
        _prov("sparse", detail=[{"model": "m"}]),
    ])
    free_pool.record_call("sparse", "m", 250.0, success=True)
    entry = json.loads(p.read_text(encoding="utf-8"))["providers"][0]["models_detail"][0]
    assert entry["total_calls"] == 1
    assert entry["total_success"] == 1
    assert entry["avg_ms"] == 250.0  # 旧值 None → 直接取首次耗时
    assert entry["success_rate"] == 1.0


def test_models_without_detail_autofilled(tmp_path, monkeypatch):
    """models 是真源：detail 缺失的模型应被 get_sorted 补全（含默认 weight）。"""
    monkeypatch.setattr(free_pool, "CONFIG_PATH", str(tmp_path / "nope.json"))
    cfg = tmp_path / "free_providers.json"
    cfg.write_text(json.dumps({"providers": [
        {"name": "p", "base_url": "http://p", "api_key_env": "P_KEY",
         "models": ["new1", "new2"], "models_detail": []}]}), encoding="utf-8")
    monkeypatch.setattr(free_pool, "CONFIG_PATH", str(cfg))
    models = [b["model"] for b in free_pool.get_sorted()]
    assert models == ["new1", "new2"]


def test_example_config_parses_and_has_documented_fields():
    """仓内示例文件必须能被池读取，且每个 provider 含文档记录的必填字段。"""
    data = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
    assert isinstance(data.get("providers"), list) and data["providers"]
    for p in data["providers"]:
        for key in ("name", "base_url", "api_key_env", "weight", "models", "models_detail"):
            assert key in p, f"示例 provider 缺字段 {key}"
