"""P2：知识库相关 tool（profile / cross_check / historical_patterns）"""
from langchain_core.tools import tool
from pydantic import BaseModel

from ._ctx import get_ctx


class _NoArgs(BaseModel):
    pass


@tool("kb_profile", args_schema=_NoArgs)
def kb_profile_tool() -> str:
    """知识库画像（P2）：当前知识库整体概览。"""
    ctx = get_ctx()
    return ctx.agent.kb_profile()


@tool("kb_cross_check_report", args_schema=_NoArgs)
def kb_cross_check_tool() -> str:
    """知识库交叉查重（P2）：把当前 defects 批量与历史库比对，返回 Markdown 报告。"""
    ctx = get_ctx()
    return ctx.agent.kb_cross_check_report(ctx.defects)


@tool("kb_historical_patterns", args_schema=_NoArgs)
def kb_historical_patterns_tool() -> str:
    """历史模式分析（P2）：从知识库归纳反复出现的问题模式。"""
    ctx = get_ctx()
    return ctx.agent.kb_historical_patterns()
