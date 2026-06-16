"""Tool 注册表与调用契约单测（无 LLM 依赖）

验证：
- 所有 yaml.handler 都能在 TOOL_REGISTRY 找到
- 每个 tool 都能在 set_ctx 块里调用，参数 schema 校验生效
- ContextVar 隔离正确
"""
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.router import IntentRouter
from src.tools import TOOL_REGISTRY, ToolCtx, get_ctx, set_ctx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
INTENT_YAML = PROJECT_ROOT / "config" / "intents.yaml"


@dataclass
class _FakeDefect:
    id: str = "BUG-007"
    is_valid: bool = True


def _make_agent():
    """返回所有 7 大方法都被 mock 成已知字符串的 agent"""
    a = MagicMock()
    a.quality.return_value = {"report_md": "QUALITY_OK"}
    a.cluster.return_value = "CLUSTER_OK"
    a.trend.return_value = "TREND_OK"
    a.rca.return_value = "RCA_OK"
    a.governance.return_value = "GOV_OK"
    a.responsibility.return_value = "RESP_OK"
    a.responsibility_batch.return_value = "RESP_BATCH_OK"
    a.dedup.return_value = "DEDUP_OK"
    a.kb_profile.return_value = "KB_PROFILE_OK"
    a.kb_cross_check_report.return_value = "KB_CC_OK"
    a.kb_historical_patterns.return_value = "KB_HIST_OK"
    a.analyze.return_value = {"defect_count": 1, "results": {"q": "ok"}}
    return a


# ============================================================
# Registry 与 yaml 一致性
# ============================================================
def test_registry_covers_all_yaml_handlers():
    """yaml 里每个 intent.handler 都应该有对应 tool"""
    router = IntentRouter.from_yaml(INTENT_YAML)
    missing = [it.handler for it in router.intents
               if it.handler not in TOOL_REGISTRY]
    assert not missing, f"yaml 中以下 handler 在 TOOL_REGISTRY 缺失：{missing}"


def test_registry_no_orphan_tools():
    """TOOL_REGISTRY 也不应该有不被 yaml 引用的孤儿 tool"""
    router = IntentRouter.from_yaml(INTENT_YAML)
    yaml_handlers = {it.handler for it in router.intents}
    orphans = [name for name in TOOL_REGISTRY if name not in yaml_handlers]
    assert not orphans, f"TOOL_REGISTRY 中以下 tool 没有 yaml 入口：{orphans}"


# ============================================================
# Context 注入
# ============================================================
def test_ctx_must_be_set_before_invoke():
    """脱离 set_ctx 直接调 tool 应抛 RuntimeError"""
    with pytest.raises(RuntimeError, match="set_ctx"):
        TOOL_REGISTRY["quality"].invoke({})


def test_ctx_isolated_after_block():
    """set_ctx 块退出后 ctx 应失效"""
    agent = _make_agent()
    with set_ctx(ToolCtx(agent=agent, defects=[])):
        assert get_ctx().agent is agent
    with pytest.raises(RuntimeError):
        get_ctx()


# ============================================================
# 各 tool 调用返回（单元）
# ============================================================
@pytest.mark.parametrize("handler,expected", [
    ("quality",                  "QUALITY_OK"),
    ("cluster",                  "CLUSTER_OK"),
    ("kb_profile",               "KB_PROFILE_OK"),
    ("kb_cross_check_report",    "KB_CC_OK"),
    ("kb_historical_patterns",   "KB_HIST_OK"),
    ("responsibility_batch",     "RESP_BATCH_OK"),
])
def test_no_arg_tools(handler, expected):
    agent = _make_agent()
    defects = [_FakeDefect()]
    with set_ctx(ToolCtx(agent=agent, defects=defects)):
        out = TOOL_REGISTRY[handler].invoke({})
    assert out == expected


def test_trend_with_period():
    agent = _make_agent()
    with set_ctx(ToolCtx(agent=agent, defects=[])):
        out = TOOL_REGISTRY["trend"].invoke({"period": "2025-01 ~ 2025-12"})
    assert out == "TREND_OK"
    agent.trend.assert_called_once_with([], period="2025-01 ~ 2025-12")


def test_rca_with_defect_id_resolves_in_ctx():
    agent = _make_agent()
    d = _FakeDefect(id="BUG-007")
    with set_ctx(ToolCtx(agent=agent, defects=[d])):
        out = TOOL_REGISTRY["rca"].invoke({"defect_id": "BUG-007"})
    assert out == "RCA_OK"
    agent.rca.assert_called_once()
    _, kwargs = agent.rca.call_args
    assert kwargs["defect"] is d


def test_rca_with_raw_log_only():
    agent = _make_agent()
    with set_ctx(ToolCtx(agent=agent, defects=[])):
        out = TOOL_REGISTRY["rca"].invoke({"raw_log": "NPE at foo"})
    assert out == "RCA_OK"
    _, kwargs = agent.rca.call_args
    assert kwargs["defect"] is None
    assert kwargs["raw_log"] == "NPE at foo"


def test_responsibility_requires_defect_id():
    """responsibility 必填 defect_id —— pydantic schema 校验"""
    agent = _make_agent()
    with set_ctx(ToolCtx(agent=agent, defects=[])):
        with pytest.raises(Exception):  # ValidationError
            TOOL_REGISTRY["responsibility"].invoke({})


def test_responsibility_unknown_id_raises():
    agent = _make_agent()
    with set_ctx(ToolCtx(agent=agent, defects=[_FakeDefect(id="BUG-001")])):
        with pytest.raises(Exception):  # ValueError 会被 langchain 包成 ToolException
            TOOL_REGISTRY["responsibility"].invoke({"defect_id": "BUG-999"})


def test_dedup_top_k_default():
    agent = _make_agent()
    d = _FakeDefect(id="BUG-007")
    with set_ctx(ToolCtx(agent=agent, defects=[d])):
        out = TOOL_REGISTRY["dedup"].invoke({"defect_id": "BUG-007"})
    assert out == "DEDUP_OK"
    args, kwargs = agent.dedup.call_args
    assert args[0] is d
    assert kwargs.get("top_k") == 3


def test_governance_optional_pattern():
    agent = _make_agent()
    with set_ctx(ToolCtx(agent=agent, defects=[])):
        out = TOOL_REGISTRY["governance"].invoke({})
    assert out == "GOV_OK"
    _, kwargs = agent.governance.call_args
    assert kwargs.get("pattern_id") is None


def test_full_analyze_returns_stringified():
    agent = _make_agent()
    with set_ctx(ToolCtx(agent=agent, defects=[])):
        out = TOOL_REGISTRY["analyze"].invoke({})
    assert "```json" in out
    assert "defect_count" in out
