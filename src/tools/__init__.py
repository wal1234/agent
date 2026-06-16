"""Tool 注册表

加新意图的步骤：
  1. 在 src/agent.py 上加方法（已存在的就跳过）
  2. 在 config/intents.yaml 加意图定义（含 keywords / handler / needs）
  3. 在 src/tools/ 加一个 @tool 模块
  4. 在下面 TOOL_REGISTRY dict 加一行 handler -> tool

dispatcher 通过 `TOOL_REGISTRY[intent.handler]` 反射调用，不再写 if-else。
"""
from langchain_core.tools import BaseTool

from ._ctx import ToolCtx, get_ctx, set_ctx
from .cluster import cluster_tool
from .dedup import dedup_tool
from .full_analyze import full_analyze_tool
from .governance import governance_tool
from .kb import kb_cross_check_tool, kb_historical_patterns_tool, kb_profile_tool
from .quality import quality_tool
from .rca import rca_tool
from .responsibility import responsibility_batch_tool, responsibility_tool
from .trend import trend_tool

# handler 名（与 yaml.handler 一致）→ langchain BaseTool 实例
TOOL_REGISTRY: dict[str, BaseTool] = {
    "quality":                  quality_tool,
    "cluster":                  cluster_tool,
    "trend":                    trend_tool,
    "rca":                      rca_tool,
    "governance":               governance_tool,
    "responsibility":           responsibility_tool,
    "responsibility_batch":     responsibility_batch_tool,
    "dedup":                    dedup_tool,
    "kb_profile":               kb_profile_tool,
    "kb_cross_check_report":    kb_cross_check_tool,
    "kb_historical_patterns":   kb_historical_patterns_tool,
    "analyze":                  full_analyze_tool,
}

__all__ = [
    "TOOL_REGISTRY",
    "ToolCtx",
    "get_ctx",
    "set_ctx",
]
