#!/usr/bin/env python3
"""bench_free.py — 免费模型测速（辅助脚本，属 free-models-skill）。

读 `output/free-models-skill/providers/*.json` 里的模型清单，对每个模型发一个最小请求并计时，
输出「provider | model | 耗时ms | 成败」，用于给 SKILL.md §3 的档位判定提供实测延迟。

用法：
    python3 skills/free-models-skill/bench_free.py            # 测全部 provider
    python3 skills/free-models-skill/bench_free.py --provider openrouter
    python3 skills/free-models-skill/bench_free.py --json      # 输出 JSON，便于回填 latency_ms
    python3 skills/free-models-skill/bench_free.py --timeout 20

key 查找顺序：$FREE_MODELS_HOME/.env →（未设时）~/.config/free-models/.env → 仓根 .env → 环境变量。
只读 key 名对应值用于发请求，不打印值。
纯 stdlib，无第三方依赖。
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))          # skills/free-models-skill
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
# 本 skill 的输出目录：output/（小写）下的同名文件夹
OUTPUT_DIR = os.path.join(REPO_ROOT, "output", "free-models-skill")
PROVIDERS_DIR = os.path.join(OUTPUT_DIR, "providers")


def _env_candidates():
    home = os.environ.get("FREE_MODELS_HOME")
    cands = []
    if home:
        cands.append(os.path.join(home, ".env"))
    else:
        # 与运行时（free_models.paths.env_path）一致：未设 FREE_MODELS_HOME 时默认 ~/.config/free-models。
        # 早先这里漏了这一跳，$FREE_MODELS_HOME 没导出的机器上所有 provider 都报「无 key」——
        # 而 SKILL.md §4 早就写着「缺省 ~/.config/free-models/.env」，是脚本没兑现手册。
        cands.append(os.path.join(os.path.expanduser("~"), ".config", "free-models", ".env"))
    cands.append(os.path.join(REPO_ROOT, ".env"))
    return cands


def get_key(env_name):
    """按 key 名读值：.env → 环境变量。找不到返回空串。"""
    for path in _env_candidates():
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith(f"{env_name}="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return os.environ.get(env_name, "")


def load_providers(only=None):
    out = []
    if not os.path.isdir(PROVIDERS_DIR):
        return out
    for fn in sorted(os.listdir(PROVIDERS_DIR)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(PROVIDERS_DIR, fn), encoding="utf-8") as f:
            p = json.load(f)
        if only and p.get("provider") != only:
            continue
        out.append(p)
    return out


def _models_of(provider):
    """展开 levels.* 里的模型 id，去重保序。兼容「每档 1 个字符串」与「列表」两种写法。"""
    seen, models = set(), []
    for v in (provider.get("levels") or {}).values():
        ids = [v] if isinstance(v, str) else (v or [])
        for mid in ids:
            if mid and mid not in seen:
                seen.add(mid)
                models.append(mid)
    return models


def probe(provider, model, timeout):
    """发最小请求计时，返回 (ok, ms, detail)。"""
    key = get_key(provider.get("api_key_env", ""))
    if not key:
        return False, None, "无 key"
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        # 给足 max_tokens：reasoning 模型给小值会把输出全塞进 reasoning_content、content 为空
        "max_tokens": 64,
    }).encode()
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0",
    }
    url = provider["base_url"].rstrip("/") + "/chat/completions"
    req = urllib.request.Request(url, data=body, headers=headers)
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
        ms = round((time.monotonic() - start) * 1000)
        msg = (data.get("choices", [{}])[0].get("message", {})) or {}
        content = (msg.get("content") or "").strip()
        if content:
            return True, ms, "OK"
        # 思考字段两种风格都要认：`reasoning_content`（NVIDIA/DeepSeek）、`reasoning`（OpenRouter）。
        # 有它就说明模型确实在跑（只是本次正文为空 / 被思考占满预算），不算失败。
        if (msg.get("reasoning_content") or msg.get("reasoning") or "").strip():
            return True, ms, "OK(仅reasoning)"
        return False, ms, "空内容"
    except urllib.error.HTTPError as e:
        ms = round((time.monotonic() - start) * 1000)
        return False, ms, f"HTTP {e.code}"
    except Exception as e:
        ms = round((time.monotonic() - start) * 1000)
        return False, ms, type(e).__name__


def main():
    parser = argparse.ArgumentParser(
        prog="bench_free",
        description="免费模型测速：读 output/free-models-skill/providers/*.json，逐个发最小请求并计时。")
    parser.add_argument("--provider", help="只测某个 provider（按 JSON 的 provider 字段）")
    parser.add_argument("--timeout", type=float, default=20, help="单请求超时秒数（默认 20）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出，便于回填 latency_ms")
    args = parser.parse_args()

    providers = load_providers(args.provider)
    if not providers:
        print(f"未找到 providers/*.json（目录 {PROVIDERS_DIR}）", file=sys.stderr)
        return 1

    result = {}
    for p in providers:
        name = p.get("provider", "?")
        models = _models_of(p)
        if not models:
            print(f"── {name}: 无模型 ──")
            continue
        result[name] = {}
        if not args.json:
            print(f"── {name} ({p.get('api_key_env', '?')}) ──")
        for mid in models:
            ok, ms, detail = probe(p, mid, args.timeout)
            mark = "✅" if ok else "❌"
            result[name][mid] = {"ok": ok, "ms": ms, "detail": detail}
            if not args.json:
                ms_txt = f"{ms}ms" if ms is not None else "—"
                print(f"   {mark} {mid:55s} {ms_txt:>9s}  {detail}")
        if not args.json:
            print()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
