"""AskService 测试套（按任务顺序拆分文件，本文件覆盖主流程）"""
from __future__ import annotations


def test_ask_result_to_dict_minimal():
    from src.services.ask import AskResult
    r = AskResult(status="decided", report_md="# hi")
    d = r.to_dict()
    assert d["status"] == "decided"
    assert d["report_md"] == "# hi"
    assert d["top"] == []
    assert d["route_path"] == "keyword"  # 默认值


def test_ask_result_to_dict_full():
    from src.services.ask import AskResult
    r = AskResult(
        status="decided_by_llm",
        intent="quality", intent_name="数据质量分析", handler="quality",
        score=5.0, report_md="# x", top=[{"intent": "quality", "score": 5}],
        reason="ok", hint=None, tool_called="quality",
        route_path="llm", defects_source="inline",
    )
    d = r.to_dict()
    assert d["tool_called"] == "quality"
    assert d["route_path"] == "llm"
    assert d["defects_source"] == "inline"
    assert d["top"][0]["intent"] == "quality"


# ============================================================
# AskService 主流程测试
# ============================================================
from unittest.mock import MagicMock, patch

import pytest

from src.models import Defect


@pytest.fixture
def fake_agent():
    """伪 DefectHunterAgent：tools 用 ContextVar 拿，所以 agent 只需要 quality()/cluster()/...
    返回固定字符串"""
    a = MagicMock()
    a.kb_path = "/tmp/_ask_test_kb_does_not_exist.jsonl"
    a.quality.return_value = {"report_md": "# QUALITY"}
    a.cluster.return_value = "# CLUSTER"
    a.trend.return_value = "# TREND"
    a.kb_profile.return_value = "# KB_PROFILE"
    return a


@pytest.fixture
def sample_defects():
    return [Defect.from_dict({"id": "BUG-1", "defect_name": "x"})]


def test_ask_keyword_decided_path(fake_agent, sample_defects):
    """关键词路由命中 → status=decided, route_path=keyword"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)

    result = svc.ask(
        question="做一份数据质量分析",
        defects=sample_defects,
    )
    assert result.status == "decided"
    assert result.handler == "quality"
    assert result.route_path == "keyword"
    assert result.defects_source == "inline"
    assert result.report_md == "# QUALITY"


def test_ask_keyword_missing_defects(fake_agent):
    """命中 quality 但无台账 → status=missing"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)
    result = svc.ask(question="做一份数据质量分析", defects=None,
                     use_kb_fallback=False)
    assert result.status == "missing"
    assert "台账" in (result.hint or "")


def test_ask_no_match_no_llm_key_returns_candidates(fake_agent, sample_defects):
    """无 LLM Key 且关键词低分 → status=candidates, route_path=fallback_no_key（E3）"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)
    # 装一个 mock llm 模拟无 key
    svc.llm = MagicMock()
    svc.llm.is_configured.return_value = False

    result = svc.ask(question="今天天气怎么样", defects=sample_defects)
    assert result.status in ("no_match", "candidates")
    assert result.route_path == "fallback_no_key"
    assert "ARK_API_KEY" in (result.hint or "")


def test_ask_llm_fallback_decided(fake_agent, sample_defects):
    """关键词未命中但 LLM 选 cluster → status=decided_by_llm, route_path=llm"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)
    svc.llm = MagicMock()
    svc.llm.is_configured.return_value = True
    # mock 掉 _llm_fallback.llm_pick_tool 的内部依赖
    from src.tools import TOOL_REGISTRY
    cluster_tool = TOOL_REGISTRY["cluster"]
    with patch("src.services.ask.llm_pick_tool",
               return_value=("cluster", cluster_tool, {})):
        result = svc.ask(question="给我归归类那些莫名其妙的事", defects=sample_defects)

    assert result.status == "decided_by_llm"
    assert result.route_path == "llm"
    assert result.tool_called == "cluster"
    assert result.report_md == "# CLUSTER"


def test_ask_llm_fallback_no_match(fake_agent, sample_defects):
    """LLM 也选不出 → status=no_match"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)
    svc.llm = MagicMock()
    svc.llm.is_configured.return_value = True
    with patch("src.services.ask.llm_pick_tool", return_value=(None, None, {})):
        result = svc.ask(question="abcxyz123", defects=sample_defects)
    assert result.status == "no_match"
    assert result.route_path == "llm"
