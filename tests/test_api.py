"""api 对外两个函数单测（全离线，mock 网络 / 分派）。

覆盖：create 柯里化语义（固化档位+会话 ID、可调用）、同档轮转、
conversation_id 会话缓存落盘与复用、call 高阶直调（provider+model）、
错误语义（未知 provider / 无 key / 网络失败返回 None）、adapter 分派。
"""
import json
import os

import pytest

from free_models import adapters, api, client, free_pool, levels


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setattr(client, "_call_main_backend", lambda *a, **k: None)


def _patch_one_backend(monkeypatch, model="good"):
    """把 levels.candidates 固定成单个假后端，并让 _invoke 返回内容。"""
    monkeypatch.setattr(levels, "candidates",
                        lambda lvl=None: [{"name": "p", "model": model,
                                           "base_url": "http://p", "api_key_env": "P"}])
    monkeypatch.setattr(api, "_invoke", lambda backend, msgs, mt, tp: "reply")


def test_create_defaults_mid_and_generates_id(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    s = api.create()
    assert s.level == "mid"
    assert s.conversation_id
    s2 = api.create()
    assert s2.conversation_id != s.conversation_id     # 每次 create = 新会话


def test_create_freezes_conversation_id(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    s = api.create("high", conversation_id="cid-1")
    assert s.level == "high" and s.conversation_id == "cid-1"


def test_create_unknown_level_raises(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        api.create("ultra")


def test_session_is_callable(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _patch_one_backend(monkeypatch)
    s = api.create("mid")
    assert s("hi") == "reply"                          # __call__ == chat


def test_session_rotates_to_next_on_failure(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(levels, "candidates", lambda lvl=None: [
        {"name": "bad", "model": "m1", "base_url": "http://b", "api_key_env": "B"},
        {"name": "good", "model": "m2", "base_url": "http://g", "api_key_env": "G"},
    ])
    seen = []

    def fake_invoke(backend, msgs, mt, tp):
        if backend["name"] == "bad":
            raise RuntimeError("boom")
        return "ok"
    monkeypatch.setattr(api, "_invoke", fake_invoke)
    monkeypatch.setattr(api, "_record", lambda *a, **k: seen.append(a))

    assert api.create("mid")("hi") == "ok"
    assert seen[0][2] is False                         # 坏后端记失败
    assert seen[-1][2] is True                         # 好后端记成功


def test_conversation_cache_persists_and_reloads(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _patch_one_backend(monkeypatch)
    s = api.create("mid", conversation_id="cid-x")
    assert s("第一句") == "reply"
    cache = tmp_path / "cache" / "conversations" / "cid-x.json"
    assert cache.exists()
    data = json.loads(cache.read_text(encoding="utf-8"))
    assert [m["role"] for m in data["messages"]] == ["user", "assistant"]

    s2 = api.create("mid", conversation_id="cid-x")    # 复用同一 ID → 载入历史
    assert s2.messages == s.messages


def test_multi_turn_history_accumulates(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    _patch_one_backend(monkeypatch)
    s = api.create("mid", conversation_id="cid-y")
    s("a")
    s("b")
    assert [m["role"] for m in s.messages] == ["user", "assistant", "user", "assistant"]
    assert s.messages[2]["content"] == "b"


def test_call_direct_by_provider_and_model(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(free_pool, "get_sorted", lambda: [])
    monkeypatch.setattr(free_pool, "get_provider", lambda n: (
        {"name": "nvidia", "base_url": "http://nv", "api_key_env": "NVIDIA_API_KEY"}
        if n == "nvidia" else {}))
    captured = {}

    def fake_invoke(backend, msgs, mt, tp):
        captured.update(backend)
        return "pong"
    monkeypatch.setattr(api, "_invoke", fake_invoke)

    assert api.call("nvidia", "some-model", "ping") == "pong"
    assert captured["model"] == "some-model"
    assert captured["base_url"] == "http://nv"


def test_call_unknown_provider_raises_keyerror(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(free_pool, "get_sorted", lambda: [])
    monkeypatch.setattr(free_pool, "get_provider", lambda n: {})
    with pytest.raises(KeyError):
        api.call("nope", "m", "x")


def test_call_no_key_raises_runtime(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(free_pool, "get_sorted", lambda: [])
    monkeypatch.setattr(free_pool, "get_provider", lambda n: {
        "name": "plain", "base_url": "http://x", "api_key_env": "NOPE_KEY"})
    monkeypatch.setattr(client, "get_key", lambda env: "")
    monkeypatch.delenv("NOPE_KEY", raising=False)
    with pytest.raises(RuntimeError, match="no key"):
        api.call("plain", "m", "x")


def test_call_network_failure_returns_none(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(free_pool, "get_sorted", lambda: [])
    monkeypatch.setattr(free_pool, "get_provider", lambda n: {
        "name": "plain", "base_url": "http://x", "api_key_env": "P"})
    monkeypatch.setattr(api, "_invoke",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("net")))
    monkeypatch.setattr(api, "_record", lambda *a, **k: None)
    assert api.call("plain", "m", "x") is None        # 主接口未配置 → fallback 返回 None


def test_call_failure_falls_back_to_main(tmp_path, monkeypatch):
    """免费挂了 → call() 也回退主接口（不裸返回 None）。"""
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(free_pool, "get_sorted", lambda: [])
    monkeypatch.setattr(free_pool, "get_provider", lambda n: {
        "name": "plain", "base_url": "http://x", "api_key_env": "P"})
    monkeypatch.setattr(api, "_invoke",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("net")))
    monkeypatch.setattr(api, "_record", lambda *a, **k: None)
    monkeypatch.setattr(api, "_main_fallback", lambda msgs, mt: "main-fallback")
    assert api.call("plain", "m", "x") == "main-fallback"


def test_session_adapter_backend_goes_through_dispatch(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(levels, "candidates", lambda lvl=None: [
        {"name": "dummy-prov", "model": "m", "base_url": "http://d",
         "api_key_env": "DUMMY_API_KEY", "adapter": "dummy"}])
    monkeypatch.setattr(adapters, "dispatch", lambda *a, **k: "DUMMY")
    monkeypatch.setattr(api, "_record", lambda *a, **k: None)
    assert api.create("mid")("hi") == "DUMMY"          # 无 key 也能走 adapter


# ---- 批3：会话缓存 E（无 ID 不落盘）+ F（上限淘汰）----

def _conv_dir(tmp_path):
    return tmp_path / "cache" / "conversations"


def test_no_id_does_not_persist(tmp_path, monkeypatch):
    """E：create(level) 不显式传 ID → 不落盘缓存。"""
    _isolate(tmp_path, monkeypatch)
    _patch_one_backend(monkeypatch)
    s = api.create("mid")                              # 无 conversation_id
    assert s("hi") == "reply"
    d = _conv_dir(tmp_path)
    assert not d.exists() or not list(d.glob("*.json"))


def test_explicit_id_persists(tmp_path, monkeypatch):
    """二、三探界：显式传 ID → 落盘；并在内存维持上下文。"""
    _isolate(tmp_path, monkeypatch)
    _patch_one_backend(monkeypatch)
    s = api.create("mid", conversation_id="persist-cid")
    s("a")
    s("b")
    data = json.loads((_conv_dir(tmp_path) / "persist-cid.json").read_text(encoding="utf-8"))
    assert [m["role"] for m in data["messages"]] == ["user", "assistant", "user", "assistant"]


def test_session_cache_pruned_at_limit(tmp_path, monkeypatch):
    """F：落盘会话文件 > 上限 → 淘汰最旧。"""
    _isolate(tmp_path, monkeypatch)
    monkeypatch.setattr(api, "MAX_SESSION_FILES", 3)
    d = _conv_dir(tmp_path)
    d.mkdir(parents=True)
    for i in range(5):
        (d / f"old-{i}.json").write_text(json.dumps({"messages": []}), encoding="utf-8")
        os.utime(d / f"old-{i}.json", ((i + 1) * 1000, (i + 1) * 1000))  # old-0 最旧
    _patch_one_backend(monkeypatch)
    s = api.create("mid", conversation_id="new")
    s("hi")                                            # 触发 _save_history → _prune
    left = sorted(f.name for f in d.iterdir())
    assert len(left) == 3
    assert "old-0.json" not in left and "old-1.json" not in left   # 最旧两个被淘汰
    assert "new.json" in left
