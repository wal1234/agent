"""P1：根因分析 tool"""
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ._ctx import get_ctx


class RCAArgs(BaseModel):
    defect_id: str = Field("", description="目标缺陷 ID（与 raw_log 二选一）")
    raw_log: str = Field("", description="错误日志原文（与 defect_id 二选一）")


@tool("rca", args_schema=RCAArgs)
def rca_tool(defect_id: str = "", raw_log: str = "") -> str:
    """根因分析（P1）：基于一条缺陷或一段日志做 5why 溯源。"""
    ctx = get_ctx()
    target = None
    if defect_id:
        target = next((d for d in ctx.defects if d.id == defect_id), None)
    return ctx.agent.rca(defect=target, raw_log=raw_log or "")
