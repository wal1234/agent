"""SlotExtractor 单测（设计文档 §5）"""
from pathlib import Path

import pytest

from src.router import SlotExtractor

PROJECT_ROOT = Path(__file__).resolve().parent.parent
INTENT_YAML = PROJECT_ROOT / "config" / "intents.yaml"


@pytest.fixture(scope="module")
def slots() -> SlotExtractor:
    return SlotExtractor.from_yaml(INTENT_YAML)


# ============================================================
# 加载
# ============================================================
def test_yaml_loaded_with_slots(slots: SlotExtractor):
    """rca / trend / responsibility / dedup 都应该有 slot 规则"""
    assert "defect_id" in slots.declared_slots("rca")
    assert "raw_log" in slots.declared_slots("rca")
    assert "period" in slots.declared_slots("trend")
    assert "defect_id" in slots.declared_slots("responsibility")
    assert "defect_id" in slots.declared_slots("dedup")


def test_intent_without_slots_returns_empty(slots: SlotExtractor):
    """没声明 slot 的 intent（如 quality）抽出来应是空"""
    result = slots.extract("quality", "做数据质量分析")
    assert result.raw == {}
    assert result.missing == []


# ============================================================
# defect_id 抽取
# ============================================================
@pytest.mark.parametrize("question,expected", [
    ("BUG-007 是谁的锅",        "BUG-007"),
    ("BUG_001 责任划分",         "BUG_001"),
    ("YYZL-172490 根因",         "YYZL-172490"),
    ("帮我分析 DEF-20250101 这条", "DEF-20250101"),
])
def test_defect_id_extraction(slots: SlotExtractor, question, expected):
    result = slots.extract("responsibility", question)
    assert result.raw.get("defect_id") == expected


def test_defect_id_missing(slots: SlotExtractor):
    """问题里没 BUG-id → 挂 missing"""
    result = slots.extract("responsibility", "这条缺陷责任怎么定")
    assert "defect_id" not in result.raw
    assert "defect_id" in result.missing


# ============================================================
# 显式参数优先级最高
# ============================================================
def test_explicit_overrides_regex(slots: SlotExtractor):
    """API 显式传 defect_id 时，覆盖 question 中 BUG-id 抽取"""
    result = slots.extract("responsibility", "BUG-007 谁的锅",
                            defect_id="BUG-999")
    assert result.raw["defect_id"] == "BUG-999"


def test_empty_explicit_does_not_override(slots: SlotExtractor):
    """显式空串不应覆盖（保持正则结果）"""
    result = slots.extract("responsibility", "BUG-007 谁的锅", defect_id="")
    assert result.raw["defect_id"] == "BUG-007"


# ============================================================
# period 抽取（带 template）
# ============================================================
@pytest.mark.parametrize("question,expected", [
    ("看下 2025-01 ~ 2025-12 的趋势",  "2025-01 ~ 2025-12"),
    ("帕累托 2024-06 - 2025-06",        "2024-06 ~ 2025-06"),
    ("分析 2025-03 至 2025-09 的占比",  "2025-03 ~ 2025-09"),
])
def test_period_extraction_with_template(slots: SlotExtractor, question, expected):
    result = slots.extract("trend", question)
    assert result.raw.get("period") == expected


def test_period_missing_without_dates(slots: SlotExtractor):
    """没 yyyy-mm 范围 → period 进 missing"""
    result = slots.extract("trend", "帕累托分析")
    assert "period" not in result.raw
    assert "period" in result.missing


# ============================================================
# raw_log（multiline / triggers）
# ============================================================
def test_raw_log_triggered_by_exception_keyword(slots: SlotExtractor):
    """问题里含 Exception 关键字 → raw_log 视为整段 question"""
    q = "帮我看根因：NullPointerException at com.foo.Bar"
    result = slots.extract("rca", q)
    assert "raw_log" in result.raw
    assert "NullPointerException" in result.raw["raw_log"]


def test_raw_log_triggered_by_multiline(slots: SlotExtractor):
    """多行内容 → raw_log 命中"""
    q = "ERROR: timeout\nat conn.send\nat handler.process"
    result = slots.extract("rca", q)
    assert "raw_log" in result.raw


def test_raw_log_explicit_takes_precedence(slots: SlotExtractor):
    """显式 raw_log 优先于正则"""
    explicit_log = "Caused by: SocketException"
    result = slots.extract("rca", "BUG-007 根因", raw_log=explicit_log)
    assert result.raw["raw_log"] == explicit_log
    # defect_id 仍然能从 question 抽
    assert result.raw["defect_id"] == "BUG-007"
