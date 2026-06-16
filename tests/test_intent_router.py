"""意图矩阵路由器单测（无 LLM 依赖）"""
from pathlib import Path

import pytest

from src.router import IntentRouter, ScoringConfig

PROJECT_ROOT = Path(__file__).resolve().parent.parent
INTENT_YAML = PROJECT_ROOT / "config" / "intents.yaml"


@pytest.fixture(scope="module")
def router() -> IntentRouter:
    return IntentRouter.from_yaml(INTENT_YAML)


# ============================================================
# 加载
# ============================================================
def test_yaml_loaded(router: IntentRouter):
    assert len(router.intents) >= 12
    ids = {it.id for it in router.intents}
    for must_have in ("quality", "cluster", "trend", "rca", "governance",
                       "responsibility", "dedup", "kb_profile", "full_analyze"):
        assert must_have in ids
    assert router.scoring.strong_weight > router.scoring.weak_weight


# ============================================================
# 强匹配 → 唯一命中
# ============================================================
@pytest.mark.parametrize("question,expected", [
    ("帮我做一份数据质量分析",         "quality"),
    ("把这批缺陷做聚类，找业务模式",   "cluster"),
    ("看下本季度的趋势和帕累托",       "trend"),
    ("BUG-007 的根因到底是什么",       "rca"),
    ("给出专项治理方案",               "governance"),
    ("BUG-001 是谁的锅，做下责任界定", "responsibility"),
    ("出一份团队责任画像",             "responsibility_batch"),
    ("这个缺陷是否重复了，查重一下", "dedup"),
    ("看下知识库整体情况，知识库画像", "kb_profile"),
    ("这批缺陷跟知识库交叉查重",       "kb_cross_check"),
    ("分析历史模式",                   "kb_historical_patterns"),
    ("出一份完整报告，全套分析",       "full_analyze"),
])
def test_strong_keyword_routes_correctly(router, question, expected):
    decision = router.route(question)
    assert decision.decided is not None, (
        f"{question} 未命中：top={[s.to_dict() for s in decision.top]}"
    )
    assert decision.decided.intent_id == expected


# ============================================================
# 阈值与歧义
# ============================================================
def test_below_threshold_returns_candidates(router):
    """单个弱关键词命中（<3 分）→ 不应路由，应返回候选"""
    decision = router.route("看一下分布")     # 仅命中 weak「分布」
    assert decision.decided is None
    assert len(decision.top) >= 1
    assert "阈值" in decision.reason or "候选" in decision.reason


def test_no_keyword_match(router):
    """完全无关问题 → top 为空，候选模式"""
    decision = router.route("今天天气怎么样")
    assert decision.decided is None
    assert decision.top == []
    assert "未命中" in decision.reason


def test_empty_question(router):
    decision = router.route("")
    assert decision.decided is None
    assert decision.top == []


def test_margin_blocks_ambiguous(router):
    """同时强匹配两个意图 → margin 不够 → 候选"""
    decision = router.route("做数据质量分析和趋势分析")
    # quality 和 trend 都各命中 1 个 strong → 分数相等 → margin 不够
    assert decision.decided is None
    assert len(decision.top) >= 2
    ids = {s.intent_id for s in decision.top}
    assert {"quality", "trend"}.issubset(ids)


# ============================================================
# 评分细节
# ============================================================
def test_strong_outweighs_weak(router):
    """同时含强词和弱词时，强词权重显著占主导"""
    decision = router.route("分析数据质量，看下分布")
    # strong: "数据质量"(quality)  weak: "分布"(trend)
    assert decision.decided is not None
    assert decision.decided.intent_id == "quality"


def test_dedup_keyword_counts_once(router):
    """同关键词重复出现只算一次，不能刷分"""
    once = router.route("数据质量").top
    twice = router.route("数据质量数据质量数据质量").top
    if once and twice:
        assert once[0].score == twice[0].score


def test_weak_subsumed_by_strong_not_double_counted(router):
    """『数据质量』命中 strong 时，弱词『质量』不再单独计分"""
    score_obj = router.route("数据质量怎样").top[0]
    assert "数据质量" in score_obj.strong_hits
    # 弱词「质量」是 strong 的子串，不应再出现
    assert "质量" not in score_obj.weak_hits


# ============================================================
# RouteDecision 序列化
# ============================================================
def test_decision_to_dict(router):
    d = router.route("做一份数据质量分析").to_dict()
    assert d["decided"]["intent"] == "quality"
    assert d["decided"]["score"] >= router.scoring.hit_threshold
    assert isinstance(d["top"], list)
    assert "数据质量" in d["decided"]["strong_hits"]


# ============================================================
# 鲁棒性
# ============================================================
def test_punctuation_and_whitespace(router):
    """标点 / 空格不影响子串匹配"""
    decision = router.route("    根因！！分析一下，谢谢   ")
    assert decision.decided is not None
    assert decision.decided.intent_id == "rca"


def test_handler_names_resolve_to_agent_methods():
    """yaml 里所有 handler 都必须是 DefectHunterAgent 上真实存在的方法"""
    from src.agent import DefectHunterAgent

    router = IntentRouter.from_yaml(INTENT_YAML)
    missing = [
        it.id for it in router.intents
        if not callable(getattr(DefectHunterAgent, it.handler, None))
    ]
    assert not missing, f"yaml 中以下 handler 在 Agent 上找不到：{missing}"


# ============================================================
# 回归：dedup vs kb_cross_check 歧义（设计文档 §9.1）
# ============================================================
@pytest.mark.parametrize("question,expected", [
    ("这批缺陷跟知识库交叉查重",   "kb_cross_check"),
    ("这条 BUG-007 做单条查重",    "dedup"),
    ("帮我做缺陷查重",             "dedup"),
])
def test_dedup_vs_cross_check_disambiguation(router, question, expected):
    decision = router.route(question)
    assert decision.decided is not None, (
        f"{question} 未命中：top={[s.to_dict() for s in decision.top]}"
    )
    assert decision.decided.intent_id == expected
