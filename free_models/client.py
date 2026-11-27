#!/usr/bin/env python3
"""client.py — 免费模型调用客户端。

1. 后端发现：free_pool.get_sorted() 前 3；无配置表 / 空表 → 返回空（不硬编码后端）
2. key 读取：key_utils.get_key（项目 .env → 环境变量；本模块同名 re-export）
3. HTTP 调用：遍历后端 → OpenAI 兼容 /chat/completions → 解析 content
4. 主兜底：仅当 config.yaml 的 main_backend.enabled 为真时启用（默认关闭）

返回：成功 → parse 结果（默认原始文本）；全失败 → None。
"""
import json
import time
import urllib.request

from . import config_bff
from .http_utils import first_content, openai_headers, openai_messages
from .key_utils import get_key  # re-export：对拍套件按 client.get_key 比对

try:
    from . import free_pool
    _POOL_LOADED = True
except ImportError:
    free_pool = None
    _POOL_LOADED = False

_TIMEOUT = 12  # 秒


def load_backends() -> list:
    """后端列表：free_pool 排序前 3；无配置表 / 空表 → []。"""
    if _POOL_LOADED:
        try:
            return free_pool.get_sorted()[:3]
        except Exception:
            pass
    return []


def _call_backend(backend, system_prompt, user_prompt, max_tokens, temperature,
                  timeout=None) -> str:
    """单后端调用；返回 content 文本；无 key 或失败抛异常。

    带 `adapter` 的后端走适配层（自定义请求构造）；
    其余走默认 OpenAI 兼容路径（Bearer key）。
    """
    if backend.get("adapter"):
        from . import adapters
        return adapters.dispatch(backend, system_prompt, user_prompt,
                                 max_tokens, temperature)
    key = get_key(backend.get("api_key_env", ""))
    if not key:
        raise RuntimeError("no key")
    body = json.dumps({
        "model": backend["model"],
        "messages": openai_messages(system_prompt, user_prompt),
        "max_tokens": max_tokens,
        "temperature": temperature,
    }).encode()
    headers = openai_headers(key)
    base_url = backend["base_url"].rstrip("/")
    req = urllib.request.Request(
        f"{base_url}/chat/completions", data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout or _TIMEOUT) as r:
        data = json.loads(r.read())
    return first_content(data)


def chat_free_model(system_prompt, user_prompt, *,
                    max_tokens=150, temperature=0.8,
                    record_pool=True, retry_gap=0.0, parse=None,
                    timeout=None, allow_main_fallback=True):
    """遍历免费后端调用模型，返回 parse 结果（默认原始文本）；全失败 → None。

    参数：
    - record_pool:        是否把成败记入 free_pool
    - retry_gap:          后端之间限速间隔秒
    - parse:              可选函数 text -> result；抛异常或返回 None 视为该次失败，换下个后端
    - timeout:            单后端 HTTP 超时秒（缺省 _TIMEOUT=12；长文本扩写请显式放大）
    - allow_main_fallback: 免费后端全失败后是否允许主接口补档（默认 True，仍受
                          config main_backend.enabled 门控；纯免费场景传 False）
    """
    for backend in load_backends():
        # 无 key 的普通后端跳过且不记录（与原版一致）；带 adapter 的后端免 key
        if not backend.get("adapter") and not get_key(backend.get("api_key_env", "")):
            continue
        try:
            content = _call_backend(backend, system_prompt, user_prompt,
                                    max_tokens, temperature, timeout=timeout)
        except Exception:
            _record(backend, success=False, enabled=record_pool)
            if retry_gap > 0:
                time.sleep(retry_gap)
            continue
        if not content:
            _record(backend, success=False, enabled=record_pool)
            continue
        if parse is None:
            result = content
        else:
            try:
                result = parse(content)
            except Exception:
                result = None  # parse 抛异常 = 该后端失败，换下一个（与原版一致）
        if result is None:
            _record(backend, success=False, enabled=record_pool)
            continue
        _record(backend, success=True, enabled=record_pool)
        return result
    # 免费后端全失败 → 主接口补档（默认关闭：config 无 main_backend.enabled:true 则不生效；
    # 调用方传 allow_main_fallback=False 可强制纯免费，不触达主接口）
    if not allow_main_fallback:
        return None
    main_result = _call_main_backend(system_prompt, user_prompt, max_tokens)
    if main_result is not None and parse is not None:
        main_result = parse(main_result)  # 与原版一致：parse 异常向外传播
    return main_result


def _call_main_backend(system_prompt, user_prompt, max_tokens):
    """主接口兜底：仅当 config 的 main_backend.enabled 为真才生效；否则 None。

    只返回原始文本（不做 parse）；parse 由调用方在结果非 None 时施加（异常向上抛）。
    """
    backend = config_bff.get_main_backend()
    if backend is None:
        return None
    key = get_key(backend["api_key_env"])
    if not key:
        return None
    if backend.get("api_mode") == "codex_responses":
        payload = {
            "model": backend["model"],
            "instructions": system_prompt,
            "input": [{"role": "user", "content": user_prompt}],
            "max_output_tokens": max_tokens + 256,
            "store": False,
        }
        endpoint = "/responses"
    else:
        payload = {
            "model": backend["model"],
            "messages": openai_messages(system_prompt, user_prompt),
            "max_tokens": max_tokens + 256,
        }
        endpoint = "/chat/completions"
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        f"{backend['base_url'].rstrip('/')}{endpoint}", data=body,
        headers=openai_headers(key))
    timeout = max(_TIMEOUT * 2, 30)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except Exception:
        return None
    parts = []
    if backend.get("api_mode") == "codex_responses":
        for item in data.get("output", []):
            if item.get("type") != "message":
                continue
            for chunk in item.get("content", []):
                text = chunk.get("text")
                if text:
                    parts.append(text)
    else:
        parts.append(first_content(data, strip=False))
    text = "\n".join(parts).strip()
    return text or None


def _record(backend, success: bool, enabled: bool = True) -> None:
    """记录到 free_pool（未加载 / 未启用则跳过）。"""
    if not (_POOL_LOADED and enabled):
        return
    try:
        free_pool.record_call(
            backend["name"], backend["model"],
            1000 if success else 2000, success=success)
    except Exception:
        pass
