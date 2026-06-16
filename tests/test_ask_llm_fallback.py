"""LLM 兜底分支：把 TOOL_REGISTRY 喂给 LLM 让它选一个调一次"""
from __future__ import annotations

from unittest.mock import MagicMock


def test_llm_pick_tool_returns_tool_name_and_args():
    """LLM 选了 cluster，返回 (cluster_tool, {})"""
    from src.services._llm_fallback import llm_pick_tool
    from src.tools import TOOL_REGISTRY

    fake_llm = MagicMock()
    fake_llm.complete_with_tools.return_value = ("cluster", {})

    name, tool, args = llm_pick_tool("帮我看共性问题", fake_llm, TOOL_REGISTRY)
    assert name == "cluster"
    assert tool is TOOL_REGISTRY["cluster"]
    assert args == {}
    # tools 参数应是 OpenAI tool spec 列表
    kwargs = fake_llm.complete_with_tools.call_args.kwargs
    tools_arg = kwargs["tools"]
    assert isinstance(tools_arg, list) and len(tools_arg) >= 10
    assert all(t["type"] == "function" for t in tools_arg)
    names = {t["function"]["name"] for t in tools_arg}
    assert "cluster" in names and "quality" in names


def test_llm_pick_tool_returns_none_when_llm_no_choice():
    """LLM 没选 → (None, None, {})"""
    from src.services._llm_fallback import llm_pick_tool
    from src.tools import TOOL_REGISTRY

    fake_llm = MagicMock()
    fake_llm.complete_with_tools.return_value = (None, {})

    name, tool, args = llm_pick_tool("天气怎么样", fake_llm, TOOL_REGISTRY)
    assert name is None
    assert tool is None
    assert args == {}


def test_llm_pick_tool_returns_none_when_llm_picks_unknown_tool():
    """LLM 编了一个不在 registry 的 tool 名 → 当无效"""
    from src.services._llm_fallback import llm_pick_tool
    from src.tools import TOOL_REGISTRY

    fake_llm = MagicMock()
    fake_llm.complete_with_tools.return_value = ("nonexistent_tool", {"x": 1})

    name, tool, args = llm_pick_tool("X", fake_llm, TOOL_REGISTRY)
    assert name is None
    assert tool is None
