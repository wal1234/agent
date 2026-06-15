"""意图矩阵路由器（V2）

按 `config/intents.yaml` 中的 keywords 子串匹配 + 加权打分，
选择得分最高且达到阈值的 intent，调用方按 `handler` 反射触发对应分析器。

设计原则：
- 本地确定性匹配，零 token 成本，毫秒级返回，可单测
- 与 `cluster_analyzer.PATTERN_DICT` 同源思路（关键词 → 加权命中）
- 阈值不达标时返回 Top-K 候选，不强行二选一
- YAML 单一事实来源，加意图只改 yaml + 加 handler，不改路由代码
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import yaml

logger = logging.getLogger(__name__)


# ============================================================
# 数据结构
# ============================================================
@dataclass
class Intent:
    id: str
    name: str
    handler: str
    needs: List[str] = field(default_factory=list)
    strong: List[str] = field(default_factory=list)
    weak:   List[str] = field(default_factory=list)
    examples: List[str] = field(default_factory=list)


@dataclass
class ScoringConfig:
    strong_weight: float = 3.0
    weak_weight:   float = 1.0
    hit_threshold: float = 3.0
    margin:        float = 1.0
    top_k:         int   = 3


@dataclass
class IntentScore:
    """单条 intent 的评分结果"""
    intent_id: str
    name: str
    score: float
    strong_hits: List[str] = field(default_factory=list)
    weak_hits:   List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "intent": self.intent_id,
            "name":   self.name,
            "score":  round(self.score, 2),
            "strong_hits": self.strong_hits,
            "weak_hits":   self.weak_hits,
        }


@dataclass
class RouteDecision:
    """路由决策结果

    decided 不为空 ⇒ 命中确定，调用方可直接执行 handler
    decided 为 None ⇒ 候选模式，把 top 给用户选 / 提示重写问题
    """
    question: str
    top: List[IntentScore]                  # 按分降序，长度 ≤ top_k
    decided: Optional[IntentScore] = None   # 唯一被选中的
    reason: str = ""                        # 决策原因（解释性）

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "decided":  self.decided.to_dict() if self.decided else None,
            "top":      [s.to_dict() for s in self.top],
            "reason":   self.reason,
        }


# ============================================================
# 路由器
# ============================================================
class IntentRouter:
    """意图矩阵路由器"""

    def __init__(self, intents: List[Intent], scoring: ScoringConfig):
        if not intents:
            raise ValueError("intents 为空，无法构造路由器")
        self.intents = intents
        self.scoring = scoring

    # ---------- 加载 ----------
    @classmethod
    def from_yaml(cls, path: str | Path) -> "IntentRouter":
        cfg_path = Path(path)
        if not cfg_path.exists():
            raise FileNotFoundError(f"intent yaml 不存在：{path}")
        with cfg_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        raw_intents = data.get("intents") or []
        intents: List[Intent] = []
        for raw in raw_intents:
            kw = raw.get("keywords") or {}
            intents.append(Intent(
                id=raw["id"],
                name=raw.get("name", raw["id"]),
                handler=raw["handler"],
                needs=list(raw.get("needs") or []),
                strong=list(kw.get("strong") or []),
                weak=list(kw.get("weak") or []),
                examples=list(raw.get("examples") or []),
            ))

        scoring_raw = data.get("scoring") or {}
        scoring = ScoringConfig(
            strong_weight=float(scoring_raw.get("strong_weight", 3.0)),
            weak_weight=float(scoring_raw.get("weak_weight", 1.0)),
            hit_threshold=float(scoring_raw.get("hit_threshold", 3.0)),
            margin=float(scoring_raw.get("margin", 1.0)),
            top_k=int(scoring_raw.get("top_k", 3)),
        )
        logger.info("IntentRouter loaded: %d intents from %s", len(intents), path)
        return cls(intents, scoring)

    # ---------- 路由 ----------
    def route(self, question: str) -> RouteDecision:
        """对每条 intent 评分，返回 RouteDecision

        - 同关键词在问题中重复出现只算一次（避免"质量质量"刷分）
        - score = len(unique_strong_hits) * strong_weight + len(unique_weak_hits) * weak_weight
        - decided 仅当：top1.score >= hit_threshold 且 (top1 - top2) >= margin
        """
        q = (question or "").strip()
        if not q:
            return RouteDecision(question=question, top=[], reason="空问题")

        scores: List[IntentScore] = []
        for intent in self.intents:
            strong_hits = [k for k in intent.strong if k and k in q]
            weak_hits   = [k for k in intent.weak   if k and k in q]
            # 已被强关键词包含的弱词不重复计分
            # （例：weak=[质量], strong=[数据质量]，问题含"数据质量"时只算 strong）
            weak_hits = [w for w in weak_hits if not any(w in s for s in strong_hits)]

            score = (len(strong_hits) * self.scoring.strong_weight
                     + len(weak_hits)   * self.scoring.weak_weight)
            if score > 0:
                scores.append(IntentScore(
                    intent_id=intent.id,
                    name=intent.name,
                    score=score,
                    strong_hits=strong_hits,
                    weak_hits=weak_hits,
                ))

        # 按分降序，得分相同时保持 yaml 顺序（list.sort 稳定）
        scores.sort(key=lambda s: s.score, reverse=True)
        top = scores[:self.scoring.top_k]

        if not top:
            return RouteDecision(
                question=question, top=[],
                reason="问题未命中任何意图关键词，请换个说法或参考 examples",
            )

        top1 = top[0]
        top2_score = top[1].score if len(top) > 1 else 0.0

        if top1.score < self.scoring.hit_threshold:
            return RouteDecision(
                question=question, top=top,
                reason=(f"最高分 {top1.score:.1f} < 阈值 "
                        f"{self.scoring.hit_threshold}，请从候选中选一个"),
            )
        if top1.score - top2_score < self.scoring.margin:
            return RouteDecision(
                question=question, top=top,
                reason=(f"最高分 {top1.score:.1f} 与次高 {top2_score:.1f} 差距 "
                        f"< margin {self.scoring.margin}，存在歧义，请选一个"),
            )

        return RouteDecision(
            question=question, top=top, decided=top1,
            reason=f"命中 [{top1.intent_id}] 得分 {top1.score:.1f}",
        )

    # ---------- 工具 ----------
    def get_intent(self, intent_id: str) -> Optional[Intent]:
        for it in self.intents:
            if it.id == intent_id:
                return it
        return None
