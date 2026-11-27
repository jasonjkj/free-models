"""free-models — 免费 LLM 模型池工具包。

对外两个调用函数（柯里化工厂 + 高阶直调）：
    from free_models import create, call
    chat = create("mid")                 # 固化「档位 + 会话 ID」，返回会话实例
    chat("你好")                         # 单次调用；同档内一个坏了自动换下一个
    call("nvidia", "<model>", "ping")    # 高阶：直传 provider + 模型名，单次精确调用

其余能力（池排序 / 扫描 / 看门狗）见 `free_models.free_pool`、`token_scan`、`watchdog`。

`create/call/Session` 走**惰性导出**（PEP 562），使 `python3 -m free_models.free_pool`
等子模块入口不因包 import 提前加载子模块（避免 runpy 重入告警）。
"""
__all__ = ["create", "call", "Session"]

__version__ = "0.5.2"


def __getattr__(name):
    if name in __all__:
        from . import api
        return getattr(api, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
