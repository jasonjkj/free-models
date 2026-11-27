"""config.yaml 外层可配（`free_models:` 段）单测：默认值 / 覆盖 / provider 开关。

全部离线：不落真 config.yaml，用 FREE_MODELS_CONFIG 指向临时文件；改配置前先
config_bff.reset_cache() 清缓存。核心断言：用户没配 → 走内部默认；配了 → 覆盖；
free_models.providers 开关按名覆盖 free_providers.json 的 disabled（无覆盖=纯 JSON，保对拍）。
"""
import json

from importlib import reload

from free_models import api, config_bff, free_pool, levels


def _write_config(tmp_path, data):
    p = tmp_path / "config.yaml"
    p.write_text(json.dumps(data), encoding="utf-8")  # JSON 是 YAML 子集，安全
    return p


# ---- 运行参数：不配 = 出厂默认 / 配了 = 覆盖 / 部分/非法 = 其他回默认 ----

def test_runtime_defaults_when_unconfigured(tmp_path, monkeypatch):
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "none.yaml"))
    config_bff.reset_cache()
    assert config_bff.get_runtime_settings() == {
        "default_level": "mid", "timeout": 20,
        "history_limit": 40, "max_session_files": 10}


def test_runtime_override_all(tmp_path, monkeypatch):
    p = _write_config(tmp_path, {"free_models": {
        "default_level": "high", "timeout": 5,
        "history_limit": 8, "max_session_files": 2}})
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(p))
    config_bff.reset_cache()
    assert config_bff.get_runtime_settings() == {
        "default_level": "high", "timeout": 5,
        "history_limit": 8, "max_session_files": 2}


def test_runtime_partial_override_keeps_rest_default(tmp_path, monkeypatch):
    p = _write_config(tmp_path, {"free_models": {"timeout": 3}})
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(p))
    config_bff.reset_cache()
    s = config_bff.get_runtime_settings()
    assert s["timeout"] == 3
    assert s["history_limit"] == 40 and s["max_session_files"] == 10
    assert s["default_level"] == "mid"


def test_runtime_invalid_values_fall_back(tmp_path, monkeypatch):
    p = _write_config(tmp_path, {"free_models": {
        "default_level": "ultra", "timeout": "nope", "history_limit": True}})
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(p))
    config_bff.reset_cache()
    assert config_bff.get_runtime_settings() == {
        "default_level": "mid", "timeout": 20,
        "history_limit": 40, "max_session_files": 10}


# ---- provider 开关注入 ----

def test_provider_overrides_empty_without_section(tmp_path, monkeypatch):
    p = _write_config(tmp_path, {"main_backend": {"enabled": False}})
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(p))
    config_bff.reset_cache()
    assert config_bff.get_free_provider_overrides() == {}


def test_provider_overrides_parsed(tmp_path, monkeypatch):
    p = _write_config(tmp_path, {"free_models": {"providers": [
        {"name": "openrouter", "enabled": False},
        {"name": "nvidia", "enabled": True},
        {"bad": "entry"},                          # 缺 name/enabled → 忽略
    ]}})
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(p))
    config_bff.reset_cache()
    assert config_bff.get_free_provider_overrides() == {"openrouter": False, "nvidia": True}


# ---- free_pool 融合覆盖（无覆盖项 = 纯 JSON，保对拍） ----

def _pool(tmp_path):
    fj = tmp_path / "free_providers.json"
    fj.write_text(json.dumps({"providers": [
        {"name": "a", "base_url": "http://a", "api_key_env": "A", "disabled": True,
         "models": ["ma"], "models_detail": [{"model": "ma", "weight": 1.0}]},
        {"name": "b", "base_url": "http://b", "api_key_env": "B",
         "models": ["mb"], "models_detail": [{"model": "mb", "weight": 1.0}]},
    ]}), encoding="utf-8")
    return fj


def test_free_pool_pure_json_when_unconfigured(tmp_path, monkeypatch):
    """无 free_models.providers 段 → 完全按 JSON：a 被 disabled 剔除 → 只剩 b。"""
    fj = _pool(tmp_path)
    monkeypatch.setattr(free_pool, "CONFIG_PATH", str(fj))
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "none.yaml"))
    config_bff.reset_cache()
    assert [b["name"] for b in free_pool.get_sorted()] == ["b"]


def test_free_pool_applies_enabled_overrides(tmp_path, monkeypatch):
    """外层开关：json 里 disabled 的 a 被强制启用；b 被外层停用 → 只剩 a。"""
    fj = _pool(tmp_path)
    cfg = _write_config(tmp_path, {"free_models": {"providers": [
        {"name": "a", "enabled": True}, {"name": "b", "enabled": False}]}})
    monkeypatch.setattr(free_pool, "CONFIG_PATH", str(fj))
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(cfg))
    config_bff.reset_cache()
    assert [b["name"] for b in free_pool.get_sorted()] == ["a"]


# ---- 默认档（default_level）经 levels.DEFAULT_LEVEL 生效 ----

def test_default_level_from_config(tmp_path, monkeypatch):
    """config 的 default_level=high 决定 create() 缺省档；改回默认后复原为 mid。"""
    high_cfg = _write_config(tmp_path, {"free_models": {"default_level": "high"}})
    none_cfg = str(tmp_path / "none.yaml")

    monkeypatch.setenv("FREE_MODELS_CONFIG", str(high_cfg))
    config_bff.reset_cache()
    reload(levels)                                  # DEFAULT_LEVEL import 期由 config 决定
    assert levels.DEFAULT_LEVEL == "high"
    assert api.create().level == "high"            # api 调用时读 levels.DEFAULT_LEVEL

    monkeypatch.setenv("FREE_MODELS_CONFIG", none_cfg)   # 恢复出厂默认
    config_bff.reset_cache()
    reload(levels)
    assert levels.DEFAULT_LEVEL == "mid"
    assert api.create().level == "mid"