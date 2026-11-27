from free_models import config_bff


def _write(tmp_path, monkeypatch, text):
    cfg = tmp_path / "config.yaml"
    cfg.write_text(text, encoding="utf-8")
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(cfg))
    config_bff.reset_cache()
    return cfg


def test_disabled_returns_none(tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch,
           "main_backend:\n  enabled: false\n  base_url: https://x/v1\n")
    assert config_bff.get_main_backend() is None


def test_enabled_returns_dict(tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch,
           "main_backend:\n  enabled: true\n  name: main\n"
           "  base_url: https://x/v1\n  model: m\n  api_key_env: MAIN_KEY\n")
    b = config_bff.get_main_backend()
    assert b["base_url"] == "https://x/v1"
    assert b["model"] == "m"
    assert b["api_key_env"] == "MAIN_KEY"
    assert b["api_mode"] == "chat_completions"


def test_missing_file_returns_none(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "nope.yaml"))
    config_bff.reset_cache()
    assert config_bff.get_main_backend() is None


def test_enabled_but_incomplete_returns_none(tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch,
           "main_backend:\n  enabled: true\n  base_url: https://x/v1\n")
    assert config_bff.get_main_backend() is None


def test_provider_overrides_builtin(monkeypatch):
    monkeypatch.setenv("FREE_MODELS_CONFIG", "/nonexistent.yaml")
    config_bff.reset_cache()
    config_bff.set_main_backend_provider(lambda: {"name": "live"})
    try:
        assert config_bff.get_main_backend() == {"name": "live"}
    finally:
        config_bff.set_main_backend_provider(None)


def test_provider_none_falls_back_to_builtin(monkeypatch):
    monkeypatch.setenv("FREE_MODELS_CONFIG", "/nonexistent.yaml")
    config_bff.reset_cache()
    config_bff.set_main_backend_provider(None)
    assert config_bff.get_main_backend() is None  # 无 main_backend 段 → 默认关


def test_provider_exception_returns_none(monkeypatch):
    config_bff.set_main_backend_provider(lambda: (_ for _ in ()).throw(RuntimeError("x")))
    try:
        assert config_bff.get_main_backend() is None
    finally:
        config_bff.set_main_backend_provider(None)
