#!/usr/bin/env python3
"""refresh.py — 一键刷新某 provider 的免费模型（半自动）。

对应 SKILL.md §1 的流程，把「查 → 测 → 回填」固化成一条命令：
  1) 查：若有 models_endpoint → GET 列模型；响应带 pricing 的（openrouter/sensenova）标出免费
  2) 测：对 provider JSON 的 low/mid/high（或 --models 指定候选）发最小请求、计时
  3) 回填（--apply）：把实测结果写回 JSON 的 latency_ms / verified_ok / updated_at

⚠️ **不自动改 levels 档位** —— 低/中/高要人按 SKILL.md §3 规则挑；本脚本只回填实测数据。
⚠️ **`--apply` 只反映「本次跑」**：免费层有 429 限流波动，被限流的模型会被剔出 `verified_ok`；
   **遇 429 时别急着 `--apply`**，隔一会儿重跑再回填。

用法：
    python3 .skills/free-models-skill/refresh.py                     # 刷新全部 provider（只探测，不写盘）
    python3 .skills/free-models-skill/refresh.py nvidia              # 单个
    python3 .skills/free-models-skill/refresh.py nvidia --models openai/gpt-oss-20b,z-ai/glm-5.3-flash
    python3 .skills/free-models-skill/refresh.py nvidia --apply      # 回填实测结果
    python3 .skills/free-models-skill/refresh.py --timeout 25

key 查找顺序：$FREE_MODELS_HOME/.env → 仓根 .env → 环境变量（只读值发请求，不打印值）。
纯 stdlib，无第三方依赖；复用 bench_free 的 get_key / probe。
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bench_free import get_key, _models_of, probe  # noqa: E402

REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
REGISTRY = os.path.join(HERE, "provider-sources.json")
PROVIDERS_DIR = os.path.join(REPO_ROOT, "output", "free-models-skill", "providers")


def list_models(entry, timeout):
    """GET models_endpoint。返回 (total, free_ids, reason)；不可用时 (None, [], reason)。"""
    ep = entry.get("models_endpoint")
    if not ep or ep == "none":
        return None, [], "无列模型接口（去看 docs_url）"
    headers = {"User-Agent": "Mozilla/5.0"}
    if entry.get("auth") == "api_key":
        key = get_key(entry.get("api_key_env", ""))
        if not key:
            return None, [], f"无 key（{entry.get('api_key_env')} 未配置）"
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(ep, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        return None, [], f"HTTP {e.code}"
    except Exception as e:
        return None, [], type(e).__name__
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return None, [], "响应结构非预期"
    free = []
    for m in items:
        if not isinstance(m, dict):
            continue
        pricing = m.get("pricing") or {}
        if str(pricing.get("prompt")) == "0":          # 机读免费判据
            free.append(m.get("id") or m.get("name"))
    return len(items), free, ""


def main():
    ap = argparse.ArgumentParser(
        prog="refresh",
        description="一键刷新 provider 免费模型：查模型清单 → 探测可用性/延迟 → 可选回填")
    ap.add_argument("provider", nargs="?", help="只刷新某个 provider")
    ap.add_argument("--models", help="额外探测的候选模型 id（逗号分隔）")
    ap.add_argument("--apply", action="store_true", help="把实测结果回填进 provider JSON（不改档位）")
    ap.add_argument("--timeout", type=float, default=25, help="单请求超时秒数（默认 25）")
    a = ap.parse_args()

    try:
        reg = json.load(open(REGISTRY, encoding="utf-8")).get("providers", {})
    except Exception as e:
        print(f"读不到注册表 {REGISTRY}: {e}", file=sys.stderr)
        return 1

    names = [a.provider] if a.provider else sorted(reg)
    extra = [m.strip() for m in (a.models or "").split(",") if m.strip()]
    today = time.strftime("%Y-%m-%d")

    for name in names:
        entry = reg.get(name, {})
        pth = os.path.join(PROVIDERS_DIR, f"{name}.json")
        prov = json.load(open(pth, encoding="utf-8")) if os.path.exists(pth) else {}
        # provider 元信息：output JSON 优先（含 base_url/api_key_env），回退 registry
        merged = dict(entry)
        for k in ("base_url", "api_key_env"):
            if prov.get(k):
                merged[k] = prov[k]
        if not merged.get("base_url"):
            print(f"── {name} ── 无 base_url，跳过\n")
            continue

        print(f"── {name} ──")
        total, free, reason = list_models(merged, a.timeout)
        if total is None:
            print(f"   查询：{reason}")
        else:
            print(f"   查询：{total} 个模型，其中免费 {len(free)} 个")
            if free:
                shown = ", ".join(x for x in free if x)
                print(f"     免费：{shown[:280]}{'…' if len(shown) > 280 else ''}")

        models = _models_of(prov) if prov else []
        for m in extra:
            if m not in models:
                models.append(m)
        if not models:
            print("   （无模型可测）\n")
            continue

        ok_models, lat = [], {}
        for m in models:
            ok, ms, detail = probe(merged, m, a.timeout)
            mark = "✅" if ok else "❌"
            ms_txt = f"{ms}ms" if ms is not None else "—"
            print(f"   {mark} {m:52s} {ms_txt:>9s}  {detail}")
            if ok:
                ok_models.append(m)
                if ms is not None:
                    lat[m] = ms
        print()

        if a.apply:
            if not prov:
                print(f"   （无 {name}.json，跳过回填）\n")
                continue
            prov.setdefault("provider", name)
            prov["latency_ms"] = {**(prov.get("latency_ms") or {}), **lat}
            prov["verified_ok"] = ok_models
            prov["updated_at"] = today
            with open(pth, "w", encoding="utf-8") as f:
                json.dump(prov, f, ensure_ascii=False, indent=2)
                f.write("\n")
            print(f"   已回填 → {os.path.relpath(pth, REPO_ROOT)}"
                  f"（latency_ms / verified_ok / updated_at）\n")

    return 0


if __name__ == "__main__":
    sys.exit(main())
