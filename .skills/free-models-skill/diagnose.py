#!/usr/bin/env python3
"""diagnose.py — provider 诊断（固化「key 有效性 + 模型可用性 + 错误码归类」流程）。

把 SKILL.md / docs/FREE-MODELS-OPS.md 里手写的诊断口径固化成一条命令：
  1) key 体检：GET registry 里的 `models_endpoint` → 200 即 key 有效（401=key 坏）
  2) 模型探测：对 provider JSON 的 low/mid/high 模型（或 --models 指定）发最小请求
  3) 错误码归类：401/403/404/429/5xx/timeout → 直接给结论

用法：
    python3 .skills/free-models-skill/diagnose.py                 # 诊断全部 provider
    python3 .skills/free-models-skill/diagnose.py nvidia          # 只诊断一个
    python3 .skills/free-models-skill/diagnose.py nvidia --models openai/gpt-oss-20b,meta/llama-3.2-90b-vision-instruct
    python3 .skills/free-models-skill/diagnose.py --timeout 25

key 查找顺序：$FREE_MODELS_HOME/.env → 仓根 .env → 环境变量。只读值发请求，不打印值。
纯 stdlib，无第三方依赖；复用 bench_free 的 get_key / probe。
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bench_free import get_key, _models_of, probe  # noqa: E402

REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
REGISTRY = os.path.join(HERE, "provider-sources.json")
PROVIDERS_DIR = os.path.join(REPO_ROOT, "output", "free-models-skill", "providers")

# 错误码语义（与 docs/FREE-MODELS-OPS.md §1 一致）
MEANING = {
    401: "key 失效/写错 → 换 key",
    403: "key 有效但无权限 → 模型未开通 / 需付费档 / 需走 adapter",
    404: "模型名或端点路径已变 → 去官网重查（不是 key 问题）",
    429: "限流（免费额度波动）→ 稍后重试，非失效",
    410: "模型已下架 → 去官网重查",
    503: "上游临时不可用 → 稍后重试",
}


def key_check(entry, timeout):
    """用 models_endpoint 做 key 体检。返回 (label, note)。"""
    if entry.get("auth") == "none":
        return "免 key", "无需 key"
    ep = entry.get("models_endpoint")
    if not ep or ep == "none":
        return "无接口", "该 provider 无列模型接口，无法自动体检 key"
    key = get_key(entry.get("api_key_env", ""))
    if not key:
        return "无 key", f"{entry.get('api_key_env')} 未配置"
    req = urllib.request.Request(
        ep, headers={"Authorization": f"Bearer {key}", "User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(1)
        return "key 有效 ✅", f"GET {ep} → 200"
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return "key 失效 ❌", f"GET {ep} → 401"
        return f"key 有效 ✅（HTTP {e.code}）", f"GET {ep} → {e.code}"
    except Exception as e:
        return "体检失败", type(e).__name__


def main():
    ap = argparse.ArgumentParser(
        prog="diagnose",
        description="provider 诊断：key 有效性 + 模型可用性 + 错误码归类")
    ap.add_argument("provider", nargs="?", help="只诊断某个 provider（按 output JSON 的 provider 字段）")
    ap.add_argument("--models", help="额外探测的候选模型 id（逗号分隔）")
    ap.add_argument("--timeout", type=float, default=25, help="单请求超时秒数（默认 25）")
    a = ap.parse_args()

    try:
        reg = json.load(open(REGISTRY, encoding="utf-8")).get("providers", {})
    except Exception as e:
        print(f"读不到注册表 {REGISTRY}: {e}", file=sys.stderr)
        return 1

    names = [a.provider] if a.provider else sorted(reg)
    extra = [m.strip() for m in (a.models or "").split(",") if m.strip()]

    for name in names:
        entry = dict(reg.get(name, {}))
        prov = {}
        pth = os.path.join(PROVIDERS_DIR, f"{name}.json")
        if os.path.exists(pth):
            prov = json.load(open(pth, encoding="utf-8"))
        # provider 元信息：output JSON 优先（含 base_url/api_key_env），回退 registry
        merged = dict(entry)
        for k in ("base_url", "api_key_env"):
            if prov.get(k):
                merged[k] = prov[k]

        print(f"── {name} ──")
        label, note = key_check(merged, a.timeout)
        print(f"   {label}  （{note}）")

        if not merged.get("base_url"):
            print("   （无 base_url，跳过模型探测）\n")
            continue

        models = _models_of(prov) if prov else []
        for m in extra:
            if m not in models:
                models.append(m)
        if not models:
            print("   （无模型可测）\n")
            continue

        for m in models:
            ok, ms, detail = probe(merged, m, a.timeout)
            mark = "✅" if ok else "❌"
            hint = ""
            if not ok and detail.startswith("HTTP "):
                hint = "  → " + MEANING.get(int(detail.split()[1]), "")
            ms_txt = f"{ms}ms" if ms is not None else "—"
            print(f"   {mark} {m:52s} {ms_txt:>9s}  {detail}{hint}")
        print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
