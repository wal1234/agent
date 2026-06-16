"""P2：责任界定 tool（单条 + 批量）"""
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ._ctx import get_ctx


class ResponsibilityArgs(BaseModel):
    defect_id: str = Field(..., description="目标缺陷 ID，如 BUG-007")
    context: str = Field("", description="额外上下文，可选")


@tool("responsibility", args_schema=ResponsibilityArgs)
def responsibility_tool(defect_id: str, context: str = "") -> str:
    """单条责任界定（P2）：判定一条缺陷的责任归属与划分比例。"""
    ctx = get_ctx()
    target = next((d for d in ctx.defects if d.id == defect_id), None)
    if target is None:
        raise ValueError(f"未找到缺陷 {defect_id}")
    return ctx.agent.responsibility(target, context=context or "")


class ResponsibilityBatchArgs(BaseModel):
    pass


@tool("responsibility_batch", args_schema=ResponsibilityBatchArgs)
def responsibility_batch_tool() -> str:
    """团队责任画像（P2）：批量统计 + LLM 解读。"""
    ctx = get_ctx()
    return ctx.agent.responsibility_batch(ctx.defects)
