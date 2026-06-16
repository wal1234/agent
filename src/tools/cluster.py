"""P0：缺陷聚类（共性识别） tool"""
from langchain_core.tools import tool
from pydantic import BaseModel

from ._ctx import get_ctx


class ClusterArgs(BaseModel):
    pass


@tool("cluster", args_schema=ClusterArgs)
def cluster_tool() -> str:
    """缺陷聚类分析（P0）：识别业务模式集群，返回 Markdown 报告。"""
    ctx = get_ctx()
    return ctx.agent.cluster(ctx.defects)
