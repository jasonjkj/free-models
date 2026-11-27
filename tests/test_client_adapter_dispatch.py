"""client × adapter 分派 & free_pool adapter 透传单测（全离线）。

覆盖：
  - adapter 型后端免 key、被正确分派到 adapter；
  - 未知 adapter 视为该后端失败（不崩溃、回退主兜底）；
  - 非 adapter 后端仍走 key 路径（无 key 抛错）；
  - free_pool 仅在 provider 带 adapter 时透传 adapter 键（对拍集合契约）。
"""
import json

import pytest

from free_models import client, free_pool
from free_models import adapters as _adapters


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setattr(client, "_record", lambda *a, **k: None)
    monkeypatch.setattr(client, "_call_main_backend", lambda *a, **k: None)


class _Dummy:
    @staticmethod
    def chat(backend, system_prompt, user_prompt, max_tokens, temperature):
        return "DUMMY"


def test_adapter_backend_needs_no_key(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _adapters.register("dummy", _Dummy)
    monkeypatch.delenv("DUMMY_API_KEY", raising=False)
    monkeypatch.setattr(client, "load_backends", lambda: [
        {"name": "dummy-prov", "model": "m",
         "api_key_env": "DUMMY_API_KEY", "adapter": "dummy"}])
    assert client.chat_free_model("s", "u") == "DUMMY"


def test_unknown_adapter_backend_fails_without_crash(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(client, "load_backends", lambda: [
        {"name": "weird", "model": "m", "api_key_env": "W", "adapter": "nope"}])
    assert client.chat_free_model("s", "u") is None


def test_plain_backend_without_key_raises_no_key(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.delenv("P_KEY", raising=False)
    with pytest.raises(RuntimeError, match="no key"):
        client._call_backend(
            {"name": "plain", "model": "m", "api_key_env": "P_KEY",
             "base_url": "http://p"}, "s", "u", 10, 0.8)


def test_get_sorted_propagates_adapter_only_when_present(tmp_path, monkeypatch):
    cfg = {"providers": [
        {"name": "plain", "base_url": "http://p", "api_key_env": "P",
         "weight": 1.0, "models": ["m"], "models_detail": []},
        {"name": "dummy", "base_url": "http://d", "api_key_env": "D",
         "adapter": "dummy", "weight": 1.0, "models": ["m"],
         "models_detail": []},
    ]}
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(free_pool, "CONFIG_PATH", str(p))

    out = {b["name"]: b for b in free_pool.get_sorted()}
    assert "adapter" not in out["plain"]          # 无 adapter：不加键（对拍集合一致）
    assert out["dummy"]["adapter"] == "dummy"
    assert free_pool.get_provider("dummy")["adapter"] == "dummy"
    assert free_pool.get_provider("nope") == {}
