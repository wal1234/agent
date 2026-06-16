"""P0：汇总与趋势分析 tool"""
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ._ctx import get_ctx


class TrendArgs(BaseModel):
    period: str = Field("", description="统计周期描述，如 '2025-01 ~ 2025-12'")


@tool("trend", args_schema=TrendArgs)
def trend_tool(period: str = "") -> str:
    """汇总与趋势分析（P0）：帕累托 + 风险研判，返回 Markdown 报告。"""
    ctx = get_ctx()
    return ctx.agent.trend(ctx.defects, period=period or "")
