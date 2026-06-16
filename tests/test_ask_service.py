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
