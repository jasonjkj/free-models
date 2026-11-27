#!/usr/bin/env python3
"""免费 LLM Token 额度扫描器。

实时抓取 OpenRouter 免费模型 + 交叉验证 pricepertoken + 内置国内平台额度表。
输出固定 JSON。

用法:
  python3 -m free_models.token_scan              # 全部扫描
  python3 -m free_models.token_scan --openrouter # 只扫 OpenRouter
  python3 -m free_models.token_scan --json       # 输出纯 JSON

输出字段: action(send/quiet) + data{scanned_at, openrouter, cn_platforms, limits}
"""
import argparse
import json
import sys
import os
import datetime
import urllib.request
import urllib.error

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")

# ── 国内平台静态额度表（活动会变，标核实日期，失效需人工更新） ──
CN_PLATFORMS = [
    {"platform": "智谱AI(GLM)", "quota": "GLM-4-Flash/Z1-Flash 永久免费", "limit": "30并发, 无限token",
     "note": "新用户注册送2000万Token；GLM-4-Flash 永久免费兜底首选", "verified": "2026-08"},
    {"platform": "月之暗面Kimi", "quota": "每分钟3次，不限token总量", "limit": "3 req/min",
     "note": "256K超长上下文；个人认证送15元；适合长文档", "verified": "2026-08"},
    {"platform": "硅基流动SiliconFlow", "quota": "注册+实名送16元代金券", "limit": "实名认证",
     "note": "邀请1人再送16元可叠加；小模型(Qwen/GLM小参数)0元永久免费；DeepSeek-V4/GLM-5.2/Kimi-2.7", "verified": "2026-08"},
    {"platform": "中国移动MoMA", "quota": "推广期2500万Token免费", "limit": "限时活动",
     "note": "聚合300+模型；面向企业，个人需移动云账号间接体验", "verified": "2026-07"},
    {"platform": "火山方舟Volcengine", "quota": "Seedream 4.0/4.5各200张+5.0Lite 50张生图免费", "limit": "实名+新用户",
     "note": "生图参考图支持14张，主体一致性强；对话模型订阅需付费", "verified": "2026-08"},
    {"platform": "360智脑", "quota": "新人Token体验包", "limit": "限时活动+实名",
     "note": "聚焦安全领域", "verified": "2026-07"},
    {"platform": "零一万物01.AI", "quota": "注册送体验金", "limit": "通常1个月",
     "note": "OpenAI兼容格式", "verified": "2026-07"},
    {"platform": "Groq", "quota": "免费层(Whisper STT等)", "limit": "rate-limited",
     "note": "LPU极速，320 tok/s；OpenAI兼容", "verified": "2026-08"},
    {"platform": "Cerebras", "quota": "~1M tokens/天(Llama 3.3 70B等)", "limit": "30 req/min",
     "note": "批量处理量大", "verified": "2026-08"},
    {"platform": "Mistral", "quota": "Experiment层 ~1B tokens/月", "limit": "需opt-in训练数据",
     "note": "永久免费配额最慷慨之一", "verified": "2026-08"},
    {"platform": "Cloudflare Workers AI", "quota": "10K neurons/天", "limit": "rate-limited",
     "note": "全球边缘节点低延迟；LLM/嵌入/图像全覆盖", "verified": "2026-08"},
    {"platform": "GitHub Models", "quota": "150-1000次/天(视账户)", "limit": "需GitHub账号",
     "note": "可测GPT-4o/Claude/Llama/Phi；Azure OpenAI兼容", "verified": "2026-08"},
]


def http_get(url, headers=None, timeout=20):
    """带UA的GET，返回 (status, data_bytes) 或抛错"""
    req = urllib.request.Request(url, headers=headers or {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read()


def scan_openrouter():
    """实时拉 OpenRouter 模型列表，筛出 :free 的"""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        if OPENROUTER_API_KEY:
            headers["Authorization"] = f"Bearer {OPENROUTER_API_KEY}"
        status, data = http_get("https://openrouter.ai/api/v1/models", headers=headers)
        if status != 200:
            return {"error": f"HTTP {status}", "models": []}
        models = json.loads(data).get("data", [])
        free = []
        for m in models:
            mid = m.get("id", "")
            if mid.endswith(":free"):
                pricing = m.get("pricing", {}) or {}
                ctx = m.get("context_length", 0)
                free.append({
                    "id": mid,
                    "name": m.get("name", ""),
                    "context": ctx,
                    "pricing": pricing,
                    "created": m.get("created", ""),
                })
        free.sort(key=lambda x: -(x.get("context") or 0))
        return {"error": None, "count": len(free), "models": free,
                "note": "OpenRouter :free 模型免费但有速率限制(20 req/min，每天~50次，充$10升1000次/天)。模型会轮换，实时拉取为准。"}
    except urllib.error.HTTPError as e:
        return {"error": f"HTTPError {e.code}", "models": []}
    except Exception as e:
        return {"error": str(e), "models": []}


def scan_pricepertoken():
    """交叉验证：抓 pricepertoken 的 OpenRouter 免费页（失败则降级为静默跳过，不影响主体）"""
    try:
        status, data = http_get("https://pricepertoken.com/endpoints/openrouter/free", timeout=15)
        if status != 200:
            return {"error": f"HTTP {status}", "text_len": 0}
        text = data.decode("utf-8", errors="ignore")
        import re
        ids = re.findall(r'([a-z0-9\-\.]+/(?:[a-z0-9\-\.]+)+:free)', text, re.I)
        ids = list(dict.fromkeys(ids))[:20]
        return {"error": None, "mentioned_models": ids, "text_len": len(text)}
    except Exception:
        return {"error": "skipped(timeout)", "mentioned_models": []}


def main():
    parser = argparse.ArgumentParser(
        prog="free-models-scan",
        description="免费 LLM Token 额度扫描器：实时抓 OpenRouter 免费模型 + 交叉验证 "
                    "pricepertoken + 内置国内平台额度表，输出固定 JSON。")
    parser.add_argument("--openrouter", action="store_true",
                        help="只扫 OpenRouter（跳过 pricepertoken 交叉验证）")
    parser.add_argument("--json", action="store_true",
                        help="输出纯 JSON（不打印人类可读报告）")
    args, _ = parser.parse_known_args()
    only_or = args.openrouter
    as_json = args.json

    or_res = scan_openrouter()
    ppt_res = scan_pricepertoken() if not only_or else {"error": "skipped", "mentioned_models": []}

    result = {
        "action": "send" if not or_res.get("error") else "quiet",
        "scanned_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data": {
            "openrouter": or_res,
            "pricepertoken_crosscheck": ppt_res,
            "cn_platforms": CN_PLATFORMS,
            "limits_summary": {
                "openrouter": "20 req/min；免费模型~50次/天(无充值)；充$10=1000次/天",
                "glm4flash": "永久免费，30并发，不限token（国内兜底首选）",
                "kimi": "3次/min，不限token，256K上下文",
            },
        },
    }

    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    print("=" * 60)
    print(f"免费 LLM Token 扫描 · {result['scanned_at']}")
    print("=" * 60)

    or_data = result["data"]["openrouter"]
    if or_data.get("error"):
        print(f"\n[OpenRouter] 拉取失败: {or_data['error']}")
    else:
        print(f"\n[OpenRouter] 实时免费模型 {or_data.get('count', 0)} 个（滚动变化，以此为准）:")
        print(or_data.get("note", ""))
        for m in or_data.get("models", [])[:12]:
            price = m.get("pricing", {})
            print(f"  - {m['id']} | ctx={m.get('context')} | prompt=${price.get('prompt','?')}")

    ppt = result["data"]["pricepertoken_crosscheck"]
    if ppt.get("error") and not str(ppt["error"]).startswith("skipped"):
        print(f"\n[pricepertoken 交叉验证] 失败: {ppt['error']}")
    elif ppt.get("mentioned_models"):
        print(f"\n[pricepertoken 交叉验证] 提到 {len(ppt['mentioned_models'])} 个 :free 模型:")
        print("  " + ", ".join(ppt["mentioned_models"]))

    print("\n[国内/海外平台免费额度]（活动会变，核实日期见各条）:")
    for p in result["data"]["cn_platforms"]:
        print(f"  • {p['platform']}: {p['quota']}")
        print(f"      限制: {p['limit']} | 备注: {p['note']} | 核实: {p['verified']}")

    print("\n[限制速览]")
    for k, v in result["data"]["limits_summary"].items():
        print(f"  - {k}: {v}")

    print("\n提示: 免费额度适合开发/测试/学习，生产请用付费。密钥用环境变量，勿硬编码。")


if __name__ == "__main__":
    main()
