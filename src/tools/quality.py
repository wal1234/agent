"""P0：数据质量分析 tool"""
from langchain_core.tools import tool
from pydantic import BaseModel

from ._ctx import get_ctx


class QualityArgs(BaseModel):
    """数据质量分析参数（无显式入参，全部从 ctx 读 defects）"""
    pass


@tool("quality", args_schema=QualityArgs)
def quality_tool() -> str:
    """数据质量分析（P0）：检测字段缺失与污染，返回 Markdown 报告。"""
    ctx = get_ctx()
    result = ctx.agent.quality(ctx.defects)
    return result.get("report_md", "") or ""
