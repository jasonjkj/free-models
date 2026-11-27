#!/usr/bin/env python3
"""免费模型源扫描器 - 探测所有候选源的免费模型可用性。

探测目标：你手上所有 API key 对应的免费模型，发真实测试请求，看哪个能用、哪个额度够。
不修改任何配置，只输出探测结果。

入口：console 脚本 `free-models-scan-sources`，或 `python3 -m free_models.scan_sources`，
或仓库内 shim `python3 scripts/scan_sources.py`。
"""
import argparse
import json
import urllib.request
import urllib.error

from .http_utils import first_content, openai_headers
from .key_utils import get_key

# 候选源：base_url + 候选模型（从各平台免费列表挑）
CANDIDATES = [
    {
        "name": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "key_env": "OPENROUTER_API_KEY",
        "models": [
            "deepseek/deepseek-r1:free",
            "deepseek/deepseek-chat-v3-0324:free",
            "qwen/qwen-2.5-72b-instruct:free",
            "meta-llama/llama-3.3-70b-instruct:free",
        ],
    },
    {
        "name": "sensenova",
        "base_url": "https://api.sensenova.cn/v1/llm",   # 日日新
        "key_env": "SENSENOVA_API_KEY",
        "models": [
            "SenseChat-5.5",
            "SenseNova-SenseChat",
        ],
    },
    {
        "name": "siliconflow",
        "base_url": "https://api.siliconflow.cn/v1",
        "key_env": "SILICONFLOW_API_KEY",
        "models": [
            "Qwen/Qwen3-8B",
            "Qwen/Qwen2.5-7B-Instruct",
            "deepseek-ai/DeepSeek-V3",
        ],
    },
    {
        "name": "volcengine",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "key_env": "VOLCENGINE_API_KEY",
        "models": [
            "doubao-seed-1-6-250615",
        ],
    },
    {
        "name": "baidu-qianfan",
        "base_url": "https://qianfan.baidubce.com/v2",
        "key_env": "BAIDUQIANFAN_TP_API_KEY",
        "models": [
            "ernie-3.5-8k",
            "ernie-speed-128k",
        ],
    },
]


def probe(source, model):
    """发一个最小测试请求，返回 (ok, detail)。"""
    key = get_key(source["key_env"])
    if not key:
        return False, "无 key"
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 5,
    }).encode()
    try:
        req = urllib.request.Request(
            f"{source['base_url']}/chat/completions", data=body,
            headers=openai_headers(key))
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.loads(r.read())
        content = first_content(data, strip=False)
        return True, f"OK → {content[:30]!r}"
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:100]
        return False, f"HTTP {e.code}: {detail}"
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def main():
    parser = argparse.ArgumentParser(
        prog="free-models-scan-sources",
        description="免费模型源扫描器：探测候选源的免费模型可用性，不修改任何配置。")
    parser.parse_known_args()

    print("=== 免费模型源扫描 ===\n")
    for src in CANDIDATES:
        print(f"── {src['name']} ({src['key_env']}) ──")
        if not get_key(src["key_env"]):
            print("   ⚠️ 无 key，跳过")
            continue
        for model in src["models"]:
            ok, detail = probe(src, model)
            status = "✅" if ok else "❌"
            print(f"   {status} {model}: {detail[:80]}")
        print()


if __name__ == "__main__":
    main()
