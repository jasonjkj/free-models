#!/usr/bin/env python3
"""http_utils.py — OpenAI 兼容请求的公共构造件。

统一此前散落在 client / watchdog / scan_sources / api 的请求头与响应解析写法，
并集中 UA 常量，避免多处手写漂移。
"""
from __future__ import annotations

# 默认 UA（浏览器伪装）。少数调用点历史上用更完整的串，经 ua= 覆盖以保持线上行为不变。
UA_BROWSER = "Mozilla/5.0"


def openai_headers(key: str, *, accept: bool = False,
                   ua: str | None = UA_BROWSER) -> dict:
    """OpenAI 兼容请求头：Bearer key + JSON。

    - `accept=True`：追加 `Accept: application/json`（少数平台需要）；
    - `ua=None`：不带 User-Agent；缺省用 `UA_BROWSER`。
    """
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if accept:
        headers["Accept"] = "application/json"
    if ua:
        headers["User-Agent"] = ua
    return headers


def openai_messages(system: str, user: str) -> list:
    """标准两段式 messages（system + user）。"""
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def first_content(data: dict, *, strip: bool = True) -> str:
    """取第一条 choice 的 message.content；缺字段 / 空 choices → ""。

    `strip=True`（缺省）用于绝大多数调用点；scan_sources 历史上不 strip，传 False 保持原样。
    """
    text = ((data.get("choices") or [{}])[0].get("message", {}) or {}).get("content") or ""
    return text.strip() if strip else text
