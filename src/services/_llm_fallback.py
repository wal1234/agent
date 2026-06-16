"""LLM 单步 tool-use 兜底（D1）

把 TOOL_REGISTRY 序列化成 OpenAI tool spec → 1 次 LLM 调用 → 解析 tool_call
不做 ReAct，不回灌结果给 LLM。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

logger = logging.getLogger(__name__)


_SYSTEM_PROMPT = (
    "你是生产缺陷分析助手。可调用以下工具帮用户回答问题。"
    "请只调用一次最合适的工具，不要给出额外解释。"
    "若所有工具都不合适，不要调用任何工具，直接说\"无合适工具\"。"
)


def build_openai_tools(registry: Dict[str, BaseTool]) -> list:
    """把 langchain BaseTool 注册表转成 OpenAI tools 数组"""
    return [convert_to_openai_tool(t) for t in registry.values()]


def llm_pick_tool(
    question: str,
    llm,                              # 鸭子类型：要有 complete_with_tools
    registry: Dict[str, BaseTool],
) -> Tuple[Optional[str], Optional[BaseTool], Dict[str, Any]]:
    """让 LLM 从 registry 中选一个 tool

    :return: (tool_name, tool_instance, args)；选不出 → (None, None, {})
    """
    tools_spec = build_openai_tools(registry)
    name, args = llm.complete_with_tools(
        system_prompt=_SYSTEM_PROMPT,
        user_prompt=question,
        tools=tools_spec,
    )
    if not name:
        return None, None, {}

    tool = registry.get(name)
    if tool is None:
        logger.warning("LLM picked unknown tool: %s（registry 内不存在）", name)
        return None, None, {}

    return name, tool, args or {}
