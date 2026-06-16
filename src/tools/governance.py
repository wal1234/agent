"""P1：专项治理 tool"""
from typing import Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from ._ctx import get_ctx


class GovernanceArgs(BaseModel):
    pattern_id: Optional[str] = Field(None,
        description="可选：指定治理模式（login_state/sql/config）；缺省覆盖所有命中模板")


@tool("governance", args_schema=GovernanceArgs)
def governance_tool(pattern_id: Optional[str] = None) -> str:
    """专项治理（P1）：针对高价值集群生成治理方案。"""
    ctx = get_ctx()
    return ctx.agent.governance(ctx.defects, pattern_id=pattern_id)
