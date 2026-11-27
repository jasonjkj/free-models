from pathlib import Path

from free_models import paths


def test_home_default(monkeypatch):
    monkeypatch.delenv("FREE_MODELS_HOME", raising=False)
    assert paths.home() == Path.home() / ".config" / "free-models"


def test_home_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    assert paths.home() == tmp_path
    assert paths.providers_path() == tmp_path / "free_providers.json"
    assert paths.env_path() == tmp_path / ".env"


def test_config_path_default(monkeypatch, tmp_path):
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.delenv("FREE_MODELS_CONFIG", raising=False)
    assert paths.config_path() == tmp_path / "config.yaml"


def test_config_path_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "c.yaml"))
    assert paths.config_path() == tmp_path / "c.yaml"
