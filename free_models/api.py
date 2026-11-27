#!/usr/bin/env python3
"""api.py — free-models 的**对外两个函数**（运行时调用入口）。

设计成「柯里化工厂 + 直调」两档，覆盖从「无脑用」到「精确控制」：

1) `create(level="mid", conversation_id=None) -> Session` —— **柯里化工厂**
   首次调用即**固化「档位 + 会话 ID」**，返回一个可反复调用的会话实例：
       chat = create("mid")        # 新会话（自动生成 conversation_id）
       chat("你好")                 # 单次调用；一个后端坏了自动换同档下一个
       chat("继续")                 # 同一会话（历史 + 缓存都跟着 conversation_id）
   **想开新对话 → 再 `create()` 一次**（等价于 new 一个实例）。默认档 mid。

2) `call(provider, model, ...) -> str | None` —— **高阶用法**
   直传 provider + 模型名，**单次精确调用**（不轮转）：调用方自己知道要用谁。

会话缓存：`conversation_id` 对应 `$FREE_MODELS_HOME/cache/conversations/<id>.json`
（最近 N 条 messages），使得「同一个 ID = 同一个会话上下文」——想换新对话就换个 ID。

与既有 `client.chat_free_model` 的关系：**新增，不动旧路径**（旧路径保对拍）。
差别：`chat_free_model` 是「全局按分轮询」、无档位/会话概念；本模块按 **档位** 选候选、
带 **会话 ID** 缓存，且轮转只在**同档内**。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.request
import uuid

from . import client, free_pool, levels, paths
from .config_bff import get_runtime_settings
from .http_utils import first_content, openai_headers
from .io_utils import write_json_atomic
from .key_utils import get_key
from .levels import LEVELS

# 运行参数：config.yaml 的 `free_models:` 段外层可配；未配走出厂默认。
_settings = get_runtime_settings()
_TIMEOUT = _settings["timeout"]                # 秒
HISTORY_LIMIT = _settings["history_limit"]     # 会话缓存保留的最近消息条数
MAX_SESSION_FILES = _settings["max_session_files"]  # 落盘会话文件上限（F）
_CACHE_SUBDIR = ("cache", "conversations")


# ==================== 对外函数 1：柯里化工厂 ====================
def create(level: str | None = None, conversation_id: str | None = None, **kwargs) -> "Session":
    """新建一个会话实例（固化档位 + 会话 ID）。

    - `level`：`low` / `mid` / `high`，缺省取 `levels.DEFAULT_LEVEL`（config 可配，默认 mid）。
    - `conversation_id`：不传则自动生成；传则**复用**（续接同一会话上下文/缓存）。
    - 其余 kwargs 透传给 `Session`（max_tokens / temperature / record_pool / history_limit）。
    想开新对话：再调用一次本函数。
    """
    if level is None:
        level = levels.DEFAULT_LEVEL
    return Session(level=level, conversation_id=conversation_id, **kwargs)


# ==================== 对外函数 2：高阶直调 ====================
def call(provider, model: str, prompt: str | None = None, *,
         messages: list | None = None, system: str | None = None,
         conversation_id: str | None = None,
         max_tokens: int = 150, temperature: float = 0.8,
         record_pool: bool = True) -> str | None:
    """直传 provider + 模型名的**单次精确调用**（不轮转）。

    - `provider`：provider 名（在 `free_providers.json` 里查 base_url/api_key_env/adapter），
      或直接给一个 backend dict（自备 base_url/model/api_key_env）。
    - `model`：模型 id。
    - `prompt` / `messages`：给 `prompt` 即单条 user 消息；给 `messages` 即整段对话。
    - `conversation_id`：非空则先载入该会话历史、并把本轮结果写回缓存（与 `create` 共用一个 ID 空间）。
    - 失败（网络/HTTP/空内容）→ 记失败并**回退主接口**（默认关闭；主接口也未配置 → None）；
      **未知 provider → KeyError**；**无 key → RuntimeError**。
    """
    backend = _resolve_backend(provider, model)
    msgs = _compose(messages, prompt, system, _load_history(conversation_id) if conversation_id else [])
    start = time.monotonic()
    try:
        content = _invoke(backend, msgs, max_tokens, temperature)
    except (RuntimeError, LookupError):
        raise                                    # 配置类错误（无 key / 未知 adapter）外抛
    except Exception as e:
        _record(backend, (time.monotonic() - start) * 1000, False, record_pool,
                error=_err_code(e))
        return _main_fallback(msgs, max_tokens)  # 免费挂了 → 同样回退主接口
    ms = (time.monotonic() - start) * 1000
    if not content:
        _record(backend, ms, False, record_pool)
        return _main_fallback(msgs, max_tokens)  # 空内容 = 挂了 → 回退主接口
    _record(backend, ms, True, record_pool)
    if conversation_id:
        _save_history(conversation_id, msgs + [{"role": "assistant", "content": content}])
    return content


# ==================== 会话实例（create 返回物） ====================
class Session:
    """一次会话 = 固化「档位 + conversation_id」的调用句柄。

    可反复调用（或直接 `session("...")`）；每次成功都会把对话写进
    `cache/conversations/<conversation_id>.json`。换新对话请重新 `create()`。
    """

    def __init__(self, level: str | None = None, conversation_id: str | None = None, *,
                 max_tokens: int = 150, temperature: float = 0.8,
                 record_pool: bool = True, history_limit: int | None = None):
        if level is None:
            level = levels.DEFAULT_LEVEL
        if history_limit is None:
            history_limit = HISTORY_LIMIT
        if level not in LEVELS:
            raise ValueError(f"unknown level: {level!r}（应为 {LEVELS}）")
        self.level = level
        self.conversation_id = conversation_id or uuid.uuid4().hex
        self._persist = conversation_id is not None   # 仅显式传 ID 才落盘缓存（E：无 ID 不落盘）
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.record_pool = record_pool
        self.history_limit = history_limit
        self._messages = _load_history(self.conversation_id) if self._persist else []

    @property
    def messages(self) -> list:
        """当前会话上下文（副本）。"""
        return [dict(m) for m in self._messages]

    def chat(self, prompt: str | None = None, *, messages: list | None = None,
             system: str | None = None, max_tokens: int | None = None,
             temperature: float | None = None) -> str | None:
        """发一轮：同档内轮转（一个坏了换下一个）；成功返回文本，全失败返回 None。"""
        msgs = _compose(messages, prompt, system, self._messages)
        content = _dispatch(
            self.level, msgs,
            max_tokens if max_tokens is not None else self.max_tokens,
            temperature if temperature is not None else self.temperature,
            self.record_pool)
        if content is not None:
            self._messages = (msgs + [{"role": "assistant", "content": content}])[-self.history_limit:]
            if self._persist:                      # E：无显式 ID 不落盘
                _save_history(self.conversation_id, self._messages)
        return content

    __call__ = chat


# ==================== 内部：轮转 / 调用 ====================
def _dispatch(level, messages, max_tokens, temperature, record_pool) -> str | None:
    """同档候选逐个试；全失败 → 主接口兜底（默认关闭）。"""
    for backend in levels.candidates(level):
        start = time.monotonic()
        try:
            content = _invoke(backend, messages, max_tokens, temperature)
        except Exception as e:
            _record(backend, (time.monotonic() - start) * 1000, False, record_pool,
                    error=_err_code(e))
            continue
        ms = (time.monotonic() - start) * 1000
        if not content:
            _record(backend, ms, False, record_pool)
            continue
        _record(backend, ms, True, record_pool)
        return content
    return _main_fallback(messages, max_tokens)


def _invoke(backend, messages, max_tokens, temperature) -> str:
    """一次后端调用；返回 content 文本。adapter 型走适配层，其余走 OpenAI 兼容路径。"""
    if backend.get("adapter"):
        from . import adapters
        sys_p = "\n".join(m["content"] for m in messages if m.get("role") == "system")
        usr_p = "\n".join(m["content"] for m in messages if m.get("role") != "system")
        return adapters.dispatch(backend, sys_p, usr_p, max_tokens, temperature)
    key = get_key(backend.get("api_key_env", ""))
    if not key:
        raise RuntimeError(f"no key（{backend.get('api_key_env')}）")
    body = json.dumps({
        "model": backend["model"],
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }).encode()
    url = backend["base_url"].rstrip("/") + "/chat/completions"
    req = urllib.request.Request(url, data=body, headers=openai_headers(key))
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
        data = json.loads(r.read())
    return first_content(data)


def _main_fallback(messages, max_tokens) -> str | None:
    """主接口兜底（仅当 config.yaml 的 main_backend.enabled 为真；默认关闭）。"""
    sys_p = "\n".join(m["content"] for m in messages if m.get("role") == "system")
    usr_p = "\n".join(m["content"] for m in messages if m.get("role") != "system")
    try:
        return client._call_main_backend(sys_p, usr_p, max_tokens)
    except Exception:
        return None


def _resolve_backend(provider, model: str) -> dict:
    """解析 provider → backend dict：池里有该 (provider, model) 直接用；否则按 provider 配置兜。"""
    if isinstance(provider, dict):
        b = dict(provider)
        b.setdefault("model", model)
        return b
    for b in free_pool.get_sorted():
        if b["name"] == provider and b.get("model") == model:
            return b
    cfg = free_pool.get_provider(provider)
    if cfg.get("name"):
        out = {"name": provider, "model": model,
               "base_url": cfg.get("base_url", ""),
               "api_key_env": cfg.get("api_key_env", "")}
        if cfg.get("adapter"):
            out["adapter"] = cfg["adapter"]
        return out
    raise KeyError(f"未知 provider: {provider!r}（不在 free_providers.json）")


# ==================== 内部：消息合成 / 记录 / 缓存 ====================
def _compose(messages, prompt, system, history) -> list:
    """把 (messages | prompt, system, history) 合成统一 messages 列表。"""
    if messages is not None:
        msgs = [dict(m) for m in messages]
    else:
        msgs = [dict(m) for m in history]
        if prompt is not None:
            msgs.append({"role": "user", "content": prompt})
    if system:
        msgs = [{"role": "system", "content": system}] + [m for m in msgs if m.get("role") != "system"]
    return msgs


def _record(backend, ms, success, enabled=True, error=None) -> None:
    if not enabled:
        return
    try:
        free_pool.record_call(backend["name"], backend["model"], ms,
                              success=success, error=error)
    except Exception:
        pass


def _err_code(exc: Exception) -> str | None:
    """从调用异常提取 A/B 分类的错误码；无法分类返回 None（→ 不触发冷却）。"""
    code = getattr(exc, "code", None)          # urllib.error.HTTPError
    if code:
        return str(code)
    name = type(exc).__name__                    # 超时 / 连不上 → A 类 000
    if any(t in name.lower() for t in ("timeout", "timeouterror", "urlerror", "socket", "connection")):
        return "000"
    return None


_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def _cache_path(conversation_id: str):
    """会话缓存路径；对 id 做白名单清洗，防 `../`、`/` 等越界写。

    合法 id（仅 `[A-Za-z0-9_-]`）原样使用；含其它字符 → 用 sha1 摘要当文件名，
    既保持「同一 id = 同一文件」的确定性，又杜绝路径分隔符 / 越级。
    """
    if _SAFE_ID.match(conversation_id or ""):
        safe = conversation_id
    else:
        safe = hashlib.sha1(str(conversation_id).encode("utf-8")).hexdigest()
    return paths.home().joinpath(*_CACHE_SUBDIR, f"{safe}.json")


def _load_history(conversation_id: str) -> list:
    try:
        data = json.loads(_cache_path(conversation_id).read_text(encoding="utf-8"))
    except Exception:
        return []
    msgs = data.get("messages")
    if not isinstance(msgs, list):
        return []
    return [m for m in msgs
            if isinstance(m, dict) and m.get("role") and isinstance(m.get("content"), str)]


def _save_history(conversation_id: str, messages: list) -> None:
    try:
        write_json_atomic(str(_cache_path(conversation_id)), {
            "conversation_id": conversation_id,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "messages": messages,
        })
    except Exception:
        pass
    _prune_session_files()


def _prune_session_files() -> None:
    """F：落盘会话文件最多 MAX_SESSION_FILES，超限按 mtime 淘汰最旧。"""
    d = paths.home().joinpath(*_CACHE_SUBDIR)
    if not d.is_dir():
        return
    try:
        files = [f for f in d.iterdir() if f.is_file() and f.suffix == ".json"]
    except OSError:
        return
    if len(files) <= MAX_SESSION_FILES:
        return
    stale = sorted(files, key=lambda f: f.stat().st_mtime)[:len(files) - MAX_SESSION_FILES]
    for f in stale:
        try:
            f.unlink()
        except OSError:
            pass
