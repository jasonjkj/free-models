"""主后端桥（`config_bff.set_main_backend_provider`）接入单测。

锁定文档化的宿主接线契约：宿主安装无参 provider 后，`config_bff.get_main_backend()`
优先取它，且 `client.chat_free_model` 的「免费全失败 → 主兜底补档」经它生效。
离线：urlopen 打桩，不打真实网络；每个用例用 tmp 隔离 FREE_MODELS_HOME。
"""
import json

import pytest

from free_models import client, config_bff


class _Resp:
    """最小 urlopen 响应替身。"""

    def __init__(self, payload: bytes):
        self.status = 200
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture(autouse=True)
def _clean_provider():
    """保证用例前后 provider 均被复位，避免跨用例串味。"""
    config_bff.set_main_backend_provider(None)
    yield
    config_bff.set_main_backend_provider(None)


def _main_dict():
    return {"name": "main", "base_url": "http://main/v1", "model": "mm",
            "api_key_env": "MAIN_API_KEY", "api_mode": "chat_completions"}


def _no_free_backends(monkeypatch):
    monkeypatch.setattr(client, "load_backends", lambda: [])


def test_provider_result_passthrough(monkeypatch):
    monkeypatch.setenv("FREE_MODELS_CONFIG", "/nonexistent.yaml")
    config_bff.reset_cache()
    config_bff.set_main_backend_provider(lambda: _main_dict())
    assert config_bff.get_main_backend() == _main_dict()


def test_provider_none_restores_builtin_disabled(monkeypatch):
    monkeypatch.setenv("FREE_MODELS_CONFIG", "/nonexistent.yaml")
    config_bff.reset_cache()
    config_bff.set_main_backend_provider(None)
    assert config_bff.get_main_backend() is None


def test_provider_dynamic_reflects_live_state(monkeypatch):
    """provider 是「调用时解析」：源变化即时生效（动态跟随）。"""
    monkeypatch.setenv("FREE_MODELS_CONFIG", "/nonexistent.yaml")
    config_bff.reset_cache()
    live = {"b": _main_dict()}
    config_bff.set_main_backend_provider(lambda: live["b"])
    assert config_bff.get_main_backend()["model"] == "mm"
    live["b"] = {**_main_dict(), "model": "changed"}
    assert config_bff.get_main_backend()["model"] == "changed"
    live["b"] = None
    assert config_bff.get_main_backend() is None


def test_provider_exception_fail_safe(monkeypatch):
    monkeypatch.setenv("FREE_MODELS_CONFIG", "/nonexistent.yaml")
    config_bff.reset_cache()

    def _boom():
        raise RuntimeError("host exploded")

    config_bff.set_main_backend_provider(_boom)
    assert config_bff.get_main_backend() is None


def test_client_uses_installed_provider_for_main_fallback(tmp_path, monkeypatch):
    """免费后端全失败 + 安装 provider → client 经 provider 调主接口补档。"""
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setenv("MAIN_API_KEY", "k")
    config_bff.reset_cache()
    config_bff.set_main_backend_provider(lambda: _main_dict())
    _no_free_backends(monkeypatch)
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=None: _Resp(
            json.dumps({"choices": [{"message": {"content": "MAIN OK"}}]}).encode()))
    assert client.chat_free_model("s", "u") == "MAIN OK"


def test_client_no_provider_no_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setenv("MAIN_API_KEY", "k")
    config_bff.reset_cache()
    config_bff.set_main_backend_provider(None)
    _no_free_backends(monkeypatch)
    # 无 provider + 内置 main_backend 缺失 → 不补档，返回 None
    assert client.chat_free_model("s", "u") is None
