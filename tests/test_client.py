from free_models import client, config_bff


def test_get_key_from_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.delenv("MY_KEY", raising=False)
    (tmp_path / ".env").write_text('MY_KEY="abc"\n', encoding="utf-8")
    assert client.get_key("MY_KEY") == "abc"


def test_get_key_from_environ(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.setenv("MY_KEY", "xyz")
    assert client.get_key("MY_KEY") == "xyz"


def test_get_key_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.delenv("NOPE_KEY", raising=False)
    assert client.get_key("NOPE_KEY") == ""


def test_load_backends_empty_when_no_pool(monkeypatch):
    monkeypatch.setattr(client, "_POOL_LOADED", False)
    assert client.load_backends() == []


def _one_backend(monkeypatch, tmp_path):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setenv("K", "k")
    config_bff.reset_cache()
    monkeypatch.setattr(client, "load_backends",
                        lambda: [{"name": "a", "model": "m", "api_key_env": "K"}])
    monkeypatch.setattr(client, "_record", lambda *a, **k: None)


def test_success_returns_parsed(tmp_path, monkeypatch):
    _one_backend(monkeypatch, tmp_path)
    monkeypatch.setattr(client, "_call_backend", lambda *a, **k: "text")
    assert client.chat_free_model("s", "u", parse=lambda t: t.upper()) == "TEXT"


def test_parse_reject_then_main_disabled_returns_none(tmp_path, monkeypatch):
    _one_backend(monkeypatch, tmp_path)
    monkeypatch.setattr(client, "_call_backend", lambda *a, **k: "text")
    assert client.chat_free_model("s", "u", parse=lambda t: None) is None


def test_empty_content_falls_through(tmp_path, monkeypatch):
    _one_backend(monkeypatch, tmp_path)
    monkeypatch.setattr(client, "_call_backend", lambda *a, **k: "")
    assert client.chat_free_model("s", "u") is None


def test_timeout_passed_through(tmp_path, monkeypatch):
    """调用方显式 timeout 必须透传到单后端调用（视频扩写要 180s，不能用默认 12s）。"""
    _one_backend(monkeypatch, tmp_path)
    seen = {}

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return "text"

    monkeypatch.setattr(client, "_call_backend", spy)
    assert client.chat_free_model("s", "u", timeout=180) == "text"
    assert seen.get("timeout") == 180


def test_allow_main_fallback_false_skips_main(tmp_path, monkeypatch):
    """allow_main_fallback=False 时全失败即返回 None，不得触达主接口。"""
    _one_backend(monkeypatch, tmp_path)
    monkeypatch.setattr(client, "_call_backend", lambda *a, **k: "")

    def boom(*args, **kwargs):
        raise AssertionError("不应触达主接口")

    monkeypatch.setattr(client, "_call_main_backend", boom)
    assert client.chat_free_model("s", "u", allow_main_fallback=False) is None
