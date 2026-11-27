"""adapters — 非 OpenAI 兼容 provider 的客户端适配层。

池子里绝大多数 provider 是「纯 OpenAI 兼容 + Bearer key」，直接走
`client._call_backend`。少数需要自定义请求构造
（特殊请求头 / 注入 tools / 强制流式），用一个**具名 adapter** 承接：
provider 配置里加 `adapter: "<name>"`，client 据此分派。

adapter 契约：
    chat(backend, system_prompt, user_prompt, max_tokens, temperature) -> str
返回 content 文本；空串 / 抛异常 = 该后端失败，由 client 记失败并换下一个。
"""
from __future__ import annotations

_REGISTRY: dict = {}

# 内置 adapter 名（延迟加载，避免 import 期副作用）；当前无内置，按需经 register() 注册
_BUILTIN: set = set()


def register(name: str, module) -> None:
    """登记一个 adapter 模块（测试/扩展用）。"""
    _REGISTRY[name] = module


def get(name: str):
    """按名取 adapter 模块；未知返回 None。"""
    if name in _REGISTRY:
        return _REGISTRY[name]
    if name in _BUILTIN:
        from importlib import import_module
        mod = import_module(f"{__name__}.{name}")
        _REGISTRY[name] = mod
        return mod
    return None


def dispatch(backend: dict, system_prompt: str, user_prompt: str,
             max_tokens, temperature) -> str:
    """按 backend['adapter'] 分派到对应 adapter；未知 adapter 抛 LookupError。"""
    name = backend.get("adapter")
    mod = get(name)
    if mod is None:
        raise LookupError(f"unknown adapter: {name}")
    return mod.chat(backend, system_prompt, user_prompt, max_tokens, temperature)


class AdapterHTTPError(RuntimeError):
    """上游 HTTP 错误（带 .code），供调用方识别 429 等状态码。"""

    def __init__(self, code, message=""):
        super().__init__(message)
        self.code = code
