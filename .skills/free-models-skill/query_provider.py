#!/usr/bin/env python3
"""query_provider.py — 按注册表直接查某 provider 的模型清单（免费模型快速查询）。

这是「固化查询」的机读通道：先用 .skills/free-models-skill/provider-sources.json 里记的
models_endpoint 打接口拿模型清单（能机读价格的就顺手判免费），不再每次去官网撒网。
对 models_endpoint = none 的 provider，直接提示去看其 docs_url。

用法：
    python3 .skills/free-models-skill/query_provider.py                 # 列出注册表全部 provider 的查询入口
    python3 .skills/free-models-skill/query_provider.py openrouter      # 打接口列出模型（免 key，会标出免费）
    python3 .skills/free-models-skill/query_provider.py zhipu           # 无名列接口 → 提示去看 docs_url
    python3 .skills/free-models-skill/query_provider.py openrouter --json

key 查找：$FREE_MODELS_HOME/.env → 仓根 .env → 环境变量。只读值不打印。纯 stdlib。
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
REGISTRY = os.path.join(HERE, "provider-sources.json")


def get_key(env_name):
    if not env_name:
        return ""
    cands = []
    home = os.environ.get("FREE_MODELS_HOME")
    if home:
        cands.append(os.path.join(home, ".env"))
    cands.append(os.path.join(REPO_ROOT, ".env"))
    for path in cands:
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith(f"{env_name}="):
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return os.environ.get(env_name, "")


def load_registry():
    with open(REGISTRY, encoding="utf-8") as f:
        return json.load(f)["providers"]


def _extract_models(data):
    """兼容 OpenAI 的 {data:[...]} 与 Gemini 的 {models:[...]}。"""
    items = data.get("data") or data.get("models") or []
    out = []
    for it in items:
        mid = it.get("id") or it.get("name") or "?"
        out.append({"id": mid, "raw": it})
    return out


def _is_free_openrouter(it):
    p = it.get("pricing") or {}
    if str(p.get("prompt")) == "0" and str(p.get("completion")) == "0":
        return True
    return str(it.get("id", "")).endswith(":free")


def query(name, reg, as_json):
    p = reg[name]
    endpoint = p.get("models_endpoint", "none")
    if endpoint == "none":
        msg = (f"[{name}] 无机读列模型接口 → 看文档页：{p['docs_url']}\n"
               f"        免费判定：{p['free_signal']}")
        print(json.dumps({"provider": name, "docs_url": p["docs_url"]}, ensure_ascii=False) if as_json else msg)
        return 0

    url = endpoint
    headers = {"User-Agent": "Mozilla/5.0"}
    if p.get("auth") == "api_key":
        key = get_key(p.get("api_key_env", ""))
        if not key:
            print(f"[{name}] 无 key（{p.get('api_key_env')} 未配置），跳过" +
                  ("" if not as_json else "，见 docs_url " + p["docs_url"]))
            return 0
        headers["Authorization"] = f"Bearer {key}"
    elif p.get("auth") == "api_key_query":
        key = get_key(p.get("api_key_env", ""))
        if not key:
            print(f"[{name}] 无 key（{p.get('api_key_env')} 未配置），跳过")
            return 0
        url = f"{endpoint}?key={key}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        print(f"[{name}] HTTP {e.code}：查询失败（检查 key / 端点）；文档 {p['docs_url']}")
        return 0
    except Exception as e:
        print(f"[{name}] {type(e).__name__}：查询失败；文档 {p['docs_url']}")
        return 0

    models = _extract_models(data)
    if as_json:
        print(json.dumps({"provider": name, "count": len(models),
                          "models": [m["id"] for m in models]}, ensure_ascii=False, indent=2))
        return 0

    print(f"── {name}：{len(models)} 个模型（端点 {endpoint}）──")
    for m in models:
        tag = ""
        if name == "openrouter" and _is_free_openrouter(m["raw"]):
            tag = "  ← 免费"
        print(f"   {m['id']}{tag}")
    print(f"\n  免费判定：{p['free_signal']}")
    return 0


def main():
    parser = argparse.ArgumentParser(prog="query_provider",
                                     description="按注册表打机读接口，快速查某 provider 的模型/免费模型。")
    parser.add_argument("provider", nargs="?", help="provider 名；省略则列出注册表全部查询入口")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args()

    reg = load_registry()
    if not args.provider:
        print("provider        机读端点                              免key  文档页")
        for name, p in reg.items():
            ep = p.get("models_endpoint", "none")
            nokey = "是" if p.get("auth") == "none" else "否"
            print(f"{name:15s} {ep:38s} {nokey:5s} {p['docs_url']}")
        return 0
    if args.provider not in reg:
        print(f"未知 provider：{args.provider}（可选：{', '.join(reg)}）", file=sys.stderr)
        return 1
    return query(args.provider, reg, args.json)


if __name__ == "__main__":
    sys.exit(main())
