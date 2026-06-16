"""意图矩阵路由器"""
from .intent_router import (
    Intent,
    IntentRouter,
    IntentScore,
    RouteDecision,
    ScoringConfig,
)
from .slots import ExtractedSlots, SlotExtractor, SlotRule
from .dispatcher import IntentDispatcher, DispatchResult

__all__ = [
    "Intent",
    "IntentRouter",
    "IntentScore",
    "RouteDecision",
    "ScoringConfig",
    "SlotExtractor",
    "SlotRule",
    "ExtractedSlots",
    "IntentDispatcher",
    "DispatchResult",
]
