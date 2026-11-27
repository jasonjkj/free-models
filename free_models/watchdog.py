#!/usr/bin/env python3
"""免费模型看门狗 - 每周检查免费模型是否失效，失效自动换新。

纯脚本，不调用主模型，0 token。行为三档：
  OK    所有 provider 的免费模型都健康  → 静默退出（不打扰）
  FIX   有失效，找到替代免费模型        → 更新配置表 models 列表 → 静默
  ALERT 某 provider 全部失效且无替代     → 打印报错到 stderr（调用方决定是否通知）

配置真源：free_providers.json（provider/URL/key/模型ID/权重 全在这张表），
由 FREE_MODELS_HOME（缺省 ~/.config/free-models/）定位。
本脚本只更新每个 provider 的 models 列表（失效换新），不动 weight。

"选新模型"是规则化的，不需要 LLM 判断：
  1. 接口能通（POST 返回 200）
  2. 输出是干净结果（无分析腔/选项列表，长度合理）
  3. 第一个全过的 → 加入该 provider 的 models

入口：console 脚本 `free-models-watchdog`，或 `python3 -m free_models.watchdog`，
或仓库内 shim `python3 scripts/watchdog.py`。
"""
import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

from . import paths
from .http_utils import first_content, openai_headers, openai_messages
from .io_utils import write_json_atomic
from .key_utils import get_key

TIMEOUT = 20
CONFIG_PATH = str(paths.providers_path())

# ua_needed 平台的历史伪装 UA（保持与宿主线上一致）
_UA_WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

# 平台探测规则（与配置表 provider 一一对应）。
PLATFORMS = {
    "nvidia": {"free_suffix": None, "ua_needed": False},
    "openrouter": {"free_suffix": ":free", "ua_needed": False},
    "siliconflow": {"free_suffix": None, "ua_needed": False},
}

# 中性测试文本（与任何特定人格无关）
TEST_TEXT = "The meeting about the new release is at 9 tomorrow, right?"

# 分析腔关键词（有这些 = 不是干净结果）
DIRTY_MARKERS = ["drafting", "选项", "draft", "option", "这里有几个", "以下是一"]

# 小模型关键字（免费池只收小快模型）
SMALL_MODEL_KW = ("flash", "lite", "mini", "nano", "speed", "haiku",
                  "deepseek-v4", "lightning")


def load_config() -> dict:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"providers": []}


def save_config(cfg: dict) -> None:
    write_json_atomic(CONFIG_PATH, cfg)


def _headers(key: str, cfg: dict) -> dict:
    """OpenAI 兼容请求头；`ua_needed` 平台带伪装 UA。"""
    return openai_headers(key, accept=True,
                          ua=_UA_WINDOWS if cfg.get("ua_needed") else None)


def list_models(provider: dict) -> list:
    """拉取 provider 的模型列表。"""
    key = get_key(provider["api_key_env"])
    if not key:
        raise RuntimeError(f"{provider['api_key_env']} not found")
    cfg = PLATFORMS.get(provider["name"], {})
    req = urllib.request.Request(
        f"{provider['base_url']}/models", headers=_headers(key, cfg))
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        data = json.loads(r.read())
    models = data.get("data", data) if isinstance(data, dict) else data
    if isinstance(models, list):
        return [m.get("id") for m in models if isinstance(m, dict) and m.get("id")]
    return []


def _test_system_prompt() -> str:
    """中性测试用 system prompt（不含任何特定人格）。"""
    return (
        "You are a concise copy editor. Rewrite the user's message in natural, "
        "spoken language. Rules: do not analyze, explain, or list options\u2014"
        "output only the rewritten text; keep all facts (names, numbers, times, "
        "places) unchanged."
    )


def test_model(provider: dict, model: str) -> tuple:
    """测单个模型。返回 (ok, detail)。"""
    key = get_key(provider["api_key_env"])
    if not key:
        return False, "no key"
    cfg = PLATFORMS.get(provider["name"], {})
    body = json.dumps({
        "model": model,
        "messages": openai_messages(_test_system_prompt(), TEST_TEXT),
        "max_tokens": 150,
        "temperature": 0.7,
    }).encode()
    req = urllib.request.Request(
        f"{provider['base_url']}/chat/completions", data=body,
        headers=_headers(key, cfg))
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data = json.loads(r.read())
        content = first_content(data)
        if not content:
            return False, "empty"
        lower = content.lower()
        for m in DIRTY_MARKERS:
            if m.lower() in lower:
                return False, f"dirty({m})"
        if len(content) > 500:
            return False, "too_long"
        return True, content
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}"
    except Exception as e:
        return False, str(e)[:60]


def _is_free_candidate(provider: dict, model: str) -> bool:
    """小模型优先：模型 ID 含 flash/lite/mini/nano/speed/haiku/deepseek-v4 才当候选。
    openrouter/free 精确名单独放行（无关键字但本身就是免费标识）。"""
    if provider["name"] == "openrouter" and model.lower() == "openrouter/free":
        return True
    cfg = PLATFORMS.get(provider["name"], {})
    suffix = cfg.get("free_suffix")
    m = model.lower()
    if suffix and not model.endswith(suffix):
        return False
    return any(k in m for k in SMALL_MODEL_KW)


def _emit_alert(lines: list) -> None:
    """对外发出「需人工介入」告警：仅输出 `type=model` 信号，投递交给宿主。

    - 无条件打印一行机器可读信号（含 type=model + 摘要行）；
    - 若设置 `NOTIFY_HOOK` 环境变量（指向可执行命令），则以设备号把告警
      内容逐行传给该命令；未设置则只留输出信号，本仓不内置任何投递实现。
    """
    summary = lines[0] if lines else "看门狗告警"
    print(f"[free-models-watchdog] type=model {summary}", file=sys.stderr)
    hook = os.environ.get("NOTIFY_HOOK", "").strip()
    if not hook:
        return
    try:
        subprocess.run(["sh", "-c", hook], input="\n".join(lines).encode(),
                       check=False, timeout=30)
    except Exception as e:  # 通知失败不影响看门狗主流程退出码
        print(f"NOTIFY_HOOK 调用失败: {e}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="free-models-watchdog",
        description="免费模型看门狗：每周检查免费模型是否失效，失效自动换新"
                    "（只更新各 provider 的 models 列表，不动 weight）。")
    parser.parse_known_args()

    cfg = load_config()
    providers = cfg.get("providers", [])
    if not providers:
        _emit_alert(["配置表为空，需要人工介入！"])
        print("配置表为空，需要人工介入！", file=sys.stderr)
        return 1

    any_error = False
    any_replaced = False
    replaced_list: list[str] = []
    alert_lines: list[str] = []

    for p in providers:
        if p.get("disabled", False):
            continue
        if p.get("adapter"):
            continue  # adapter 型 provider 不纳入自动换新/探测
        name = p.get("name", "?")
        models = p.get("models", [])
        if not models:
            try:
                models = [m for m in list_models(p) if _is_free_candidate(p, m)][:10]
            except Exception:
                alert_lines.append(f"{name}: 拉取模型列表失败")
                any_error = True
                continue

        healthy = None
        for m in models:
            ok, out = test_model(p, m)
            if ok:
                healthy = m
                break
        if healthy:
            continue

        # 未注册探测规则的平台：全失效时静默跳过，不做自动换新也不报错。
        if name not in PLATFORMS:
            continue

        try:
            all_m = list_models(p)
            found = None
            for m in [x for x in all_m if _is_free_candidate(p, x)]:
                if m in models:
                    continue
                ok, out = test_model(p, m)
                if ok:
                    found = m
                    break
            if found:
                p["models"] = [found]
                p["models_detail"] = [
                    d for d in p.get("models_detail", []) if d.get("model") in p["models"]]
                cfg["_updated"] = __import__("datetime").datetime.now().isoformat(timespec="seconds")
                save_config(cfg)
                any_replaced = True
                replaced_list.append(f"{name}/{found}")
            else:
                print(f"{name} 无替代免费模型！", file=sys.stderr)
                alert_lines.append(f"{name}: 无替代免费模型")
                any_error = True
        except Exception as e:
            print(f"{name} 探测失败: {e}", file=sys.stderr)
            alert_lines.append(f"{name}: 探测失败 {e}")
            any_error = True

    if any_error:
        summary = f"有 provider 全部失效且无替代（{len(alert_lines)} 处），需要人工介入！"
        _emit_alert([summary] + alert_lines)
        print(summary, file=sys.stderr)
        return 1
    if any_replaced:
        print(f"[免费池] 已自动换新 {len(replaced_list)} 个模型: {', '.join(replaced_list)}")
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
