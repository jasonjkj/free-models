#!/usr/bin/env python3
"""check_output.py — 校验 output/free-models-skill/providers/*.json 是否合规。

规则（见 SKILL.md §7）：
  - 必填字段：provider / base_url / api_key_env / updated_at / levels
  - levels.low / mid / high 均为**非空字符串**（每档 1 个模型，不是列表）
  - latency_ms（可选）的值是整数 ms；verified_ok（可选）是字符串列表
  - **安全红线**：只允许 api_key_env（变量名），不得出现疑似内联密钥的字段

用法：
    python3 .skills/free-models-skill/check_output.py
退出码：0 = 全部合规；1 = 有问题（可当提交前门禁）。
纯 stdlib，无第三方依赖。
"""
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PROVIDERS_DIR = os.path.join(REPO_ROOT, "output", "free-models-skill", "providers")

REQUIRED = ("provider", "base_url", "api_key_env", "updated_at", "levels")
LEVELS = ("low", "mid", "high")
# 疑似内联密钥的字段名（红线：只允许 api_key_env 变量名）
SUSPECT_KEY_FIELDS = ("api_key", "key", "token", "secret")


def check_one(path):
    """返回错误列表（空 = 合规）。"""
    errs = []
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return [f"JSON 解析失败: {e}"]
    if not isinstance(d, dict):
        return ["顶层必须是 JSON 对象"]

    for k in REQUIRED:
        if not d.get(k):
            errs.append(f"缺字段 `{k}`")

    lv = d.get("levels") or {}
    for l in LEVELS:
        v = lv.get(l)
        if not isinstance(v, str) or not v.strip():
            errs.append(f"levels.{l} 必须是非空字符串（每档 1 个模型），当前={v!r}")

    lat = d.get("latency_ms") or {}
    if not isinstance(lat, dict):
        errs.append("latency_ms 必须是对象")
    else:
        for k, v in lat.items():
            if not isinstance(v, int) or isinstance(v, bool):
                errs.append(f"latency_ms.{k} 必须是整数 ms，当前={v!r}")

    vo = d.get("verified_ok")
    if vo is not None and (not isinstance(vo, list) or not all(isinstance(x, str) for x in vo)):
        errs.append("verified_ok 必须是字符串列表")

    for f in SUSPECT_KEY_FIELDS:
        if f in d:
            errs.append(f"疑似内联密钥字段 `{f}`（应只写 api_key_env 变量名）")
    return errs


def main():
    files = sorted(glob.glob(os.path.join(PROVIDERS_DIR, "*.json")))
    if not files:
        print(f"未找到 providers/*.json（{PROVIDERS_DIR}）", file=sys.stderr)
        return 1
    bad = 0
    for p in files:
        errs = check_one(p)
        name = os.path.basename(p)
        if errs:
            bad += 1
            print(f"✗ {name}")
            for e in errs:
                print(f"    - {e}")
        else:
            d = json.load(open(p, encoding="utf-8"))
            print(f"✓ {name:16s} low/mid/high = "
                  f"{d['levels']['low']} | {d['levels']['mid']} | {d['levels']['high']}")
    print(f"\n{len(files) - bad}/{len(files)} 合规")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
