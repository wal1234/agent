"""Tool 调用的"流转上下文"

Tool 只在 args_schema 中声明用户/路由器需要决策的参数（defect_id、period 等），
其它依赖（agent 实例、当前 defects 列表等）通过 ContextVar 注入。

调用方约定：
    with set_ctx(ToolCtx(agent=..., defects=...)):
        report = quality_tool.invoke({})

避免每个 tool 都把 50 个字段塞进 args_schema、签名混乱。
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, List


@dataclass
class ToolCtx:
    """tool 调用所需的上下文环境"""
    agent: Any                                  # DefectHunterAgent
    defects: List[Any] = field(default_factory=list)


_current: ContextVar[ToolCtx] = ContextVar("defect_hunter_tool_ctx")


def get_ctx() -> ToolCtx:
    """tool 内部调用：拿到当前上下文。脱离 set_ctx 块时抛 RuntimeError。"""
    try:
        return _current.get()
    except LookupError as e:
        raise RuntimeError("tool 必须在 set_ctx() 块内调用") from e


@contextmanager
def set_ctx(ctx: ToolCtx):
    """上下文管理器：进入时注入，退出时还原"""
    token = _current.set(ctx)
    try:
        yield ctx
    finally:
        _current.reset(token)
