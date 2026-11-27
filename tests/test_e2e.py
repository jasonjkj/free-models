"""端到端黑盒 e2e：以 FREE_MODELS_HOME 临时环境驱动 CLI 级入口。

真黑盒：三个离线入口用子进程 `python3 -m free_models.<mod>` 执行，只靠环境变量
（FREE_MODELS_HOME / FREE_MODELS_CONFIG）驱动，绝不读写宿主真实目录或密钥；
token_scan / watchdog 需联网的分支用 monkeypatch 打桩 urllib.request.urlopen，
全程不打真实网络。每个用例用 tmp_path 隔离。

覆盖（对应 AGENTS.md 第 3 节离线冒烟）：
  - watchdog 无 key    → ALERT → exit 1
  - scan-sources 无 key → 全跳过 → exit 0
  - free_pool          → 排序 + 推荐输出
  - token_scan         → urlopen 打桩 → 固定 JSON（action/data）
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from free_models import token_scan, watchdog

REPO_ROOT = Path(__file__).resolve().parent.parent

# 子进程隔离：清掉所有可能触发真实请求的 key。
_KEY_VARS = (
    "OPENROUTER_API_KEY", "NVIDIA_API_KEY", "SENSENOVA_API_KEY",
    "SILICONFLOW_API_KEY", "VOLCENGINE_API_KEY", "BAIDUQIANFAN_TP_API_KEY",
    "MAIN_API_KEY",
)

# scan_sources.CANDIDATES 候选源个数（手写常量：新增源须同步更新本用例）。
SCAN_SOURCES_COUNT = 5


def _write_home(tmp_path: Path, providers: list, env_text: str = "") -> Path:
    """构造临时 FREE_MODELS_HOME：free_providers.json + .env + config.yaml + 示例 config。"""
    home = tmp_path / "fmhome"
    home.mkdir()
    (home / "free_providers.json").write_text(
        json.dumps({"providers": providers}), encoding="utf-8")
    (home / ".env").write_text(env_text, encoding="utf-8")
    (home / "config.yaml").write_text(
        (REPO_ROOT / "config.example.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    return home


def _example_home(tmp_path: Path) -> Path:
    """用仓内示例文件构造临时环境（key 全空，确保不打真实网络）。"""
    home = tmp_path / "fmhome"
    home.mkdir()
    (home / "free_providers.json").write_text(
        (REPO_ROOT / "config.example.json").read_text(encoding="utf-8"), encoding="utf-8")
    (home / ".env").write_text(
        (REPO_ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    (home / "config.yaml").write_text(
        (REPO_ROOT / "config.example.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    return home


def _run_cli(module: str, home: Path, *args: str) -> subprocess.CompletedProcess:
    """真黑盒执行 `python3 -m <module>`，环境只经由 FREE_MODELS_HOME/CONFIG 注入。"""
    env = {k: v for k, v in os.environ.items() if k not in _KEY_VARS}
    env["FREE_MODELS_HOME"] = str(home)
    env["FREE_MODELS_CONFIG"] = str(home / "config.yaml")
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=60)


class _Resp:
    """最小 urlopen 响应替身（镜像真实字段：status + read()）。"""

    def __init__(self, payload: bytes, status: int = 200):
        self.status = status
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *exc) -> bool:
        return False


def _isolate_home(monkeypatch, tmp_path: Path) -> None:
    """把 token_scan/watchdog 的路径锚点也指向 tmp，避免触碰宿主真实目录。"""
    monkeypatch.setenv("FREE_MODELS_HOME", str(tmp_path))
    monkeypatch.setenv("FREE_MODELS_CONFIG", str(tmp_path / "config.yaml"))


# ── 离线 CLI（子进程）────────────────────────────────────────────────────────


def test_e2e_watchdog_no_key_alerts_and_exits_1(tmp_path):
    proc = _run_cli("free_models.watchdog", _example_home(tmp_path))
    assert proc.returncode == 1
    assert "人工介入" in proc.stderr


def test_e2e_scan_sources_no_key_all_skipped_exits_0(tmp_path):
    proc = _run_cli("free_models.scan_sources", _example_home(tmp_path))
    assert proc.returncode == 0
    assert proc.stdout.count("无 key，跳过") == SCAN_SOURCES_COUNT
    assert "✅" not in proc.stdout and "❌" not in proc.stdout


def test_e2e_free_pool_prints_sorted_and_recommendation(tmp_path):
    proc = _run_cli("free_models.free_pool", _example_home(tmp_path))
    assert proc.returncode == 0
    assert "=== 当前排序 ===" in proc.stdout
    assert "score=" in proc.stdout
    assert "推荐: openrouter/deepseek/deepseek-r1:free" in proc.stdout


# ── token_scan（urlopen 打桩）────────────────────────────────────────────────

_OR_PAYLOAD = {"data": [
    {"id": "deepseek/deepseek-r1:free", "name": "R1",
     "context_length": 128000, "pricing": {"prompt": "0"}, "created": 100},
    {"id": "meta-llama/llama-3.3-70b-instruct:free", "name": "L",
     "context_length": 32000, "pricing": {"prompt": "0"}, "created": 200},
    {"id": "openai/gpt-4o", "name": "GPT",
     "context_length": 128000, "pricing": {"prompt": "0.01"}},
]}


def _stub_urlopen(monkeypatch, status: int, payload: bytes) -> None:
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(payload, status))


def _router(monkeypatch, by_substr: dict) -> None:
    """按 URL 子串分发的 urlopen 替身：不同端点返回不同载荷。"""
    def _urlopen(req, timeout=None):
        url = getattr(req, "full_url", req)
        for key, payload in by_substr.items():
            if key in url:
                return _Resp(payload)
        raise AssertionError(f"unexpected url: {url}")
    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)


def _run_token_scan(monkeypatch, capsys, argv: list) -> str:
    monkeypatch.setattr(sys, "argv", ["free-models-scan", *argv])
    token_scan.main()
    return capsys.readouterr().out


def test_e2e_token_scan_openrouter_json(tmp_path, monkeypatch, capsys):
    _isolate_home(monkeypatch, tmp_path)
    _stub_urlopen(monkeypatch, 200, json.dumps(_OR_PAYLOAD).encode())
    result = json.loads(_run_token_scan(monkeypatch, capsys, ["--openrouter", "--json"]))
    assert result["action"] == "send"
    assert result["data"]["openrouter"]["error"] is None
    assert result["data"]["openrouter"]["count"] == 2
    assert [m["id"] for m in result["data"]["openrouter"]["models"]] == [
        "deepseek/deepseek-r1:free", "meta-llama/llama-3.3-70b-instruct:free"]
    assert result["data"]["pricepertoken_crosscheck"]["error"] == "skipped"


def test_e2e_token_scan_full_scan_crosschecks(tmp_path, monkeypatch, capsys):
    _isolate_home(monkeypatch, tmp_path)
    _router(monkeypatch, {
        "openrouter.ai": json.dumps(_OR_PAYLOAD).encode(),
        "pricepertoken.com": b"... qwen/qwen3-8b:free ... deepseek/deepseek-r1:free ...",
    })
    result = json.loads(_run_token_scan(monkeypatch, capsys, ["--json"]))
    assert result["action"] == "send"
    assert result["data"]["openrouter"]["count"] == 2
    assert result["data"]["pricepertoken_crosscheck"]["mentioned_models"] == [
        "qwen/qwen3-8b:free", "deepseek/deepseek-r1:free"]
    assert len(result["data"]["cn_platforms"]) > 0


def test_e2e_token_scan_network_failure_is_quiet(tmp_path, monkeypatch, capsys):
    _isolate_home(monkeypatch, tmp_path)

    def _boom(req, timeout=None):
        raise urllib.error.URLError("network down")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)
    result = json.loads(_run_token_scan(monkeypatch, capsys, ["--openrouter", "--json"]))
    assert result["action"] == "quiet"
    assert result["data"]["openrouter"]["error"]
    assert result["data"]["openrouter"]["models"] == []


# ── watchdog 健康分支（urlopen 打桩，证明不打真实网络）──────────────────────


def test_e2e_watchdog_healthy_is_silent_and_exits_0(tmp_path, monkeypatch, capsys):
    home = _write_home(tmp_path, [{
        "name": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
        "weight": 1.0,
        "models": ["deepseek/deepseek-r1:free"],
        "models_detail": [],
    }], env_text="OPENROUTER_API_KEY=test-key\n")
    monkeypatch.setenv("FREE_MODELS_HOME", str(home))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(watchdog, "CONFIG_PATH", str(home / "free_providers.json"))
    _stub_urlopen(
        monkeypatch, 200,
        b'{"choices":[{"message":{"content":"The meeting is at 9 tomorrow."}}]}')
    monkeypatch.setattr(sys, "argv", ["free-models-watchdog"])

    assert watchdog.main() == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
