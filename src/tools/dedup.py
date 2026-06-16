"""P2：缺陷查重 tool（与知识库比对）"""
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ._ctx import get_ctx


class DedupArgs(BaseModel):
    defect_id: str = Field(..., description="要查重的缺陷 ID")
    top_k: int = Field(3, description="返回 Top K 候选", ge=1, le=20)


@tool("dedup", args_schema=DedupArgs)
def dedup_tool(defect_id: str, top_k: int = 3) -> str:
    """缺陷查重（P2）：与知识库历史缺陷做相似度匹配。"""
    ctx = get_ctx()
    target = next((d for d in ctx.defects if d.id == defect_id), None)
    if target is None:
        raise ValueError(f"未找到缺陷 {defect_id}")
    return ctx.agent.dedup(target, top_k=top_k)
