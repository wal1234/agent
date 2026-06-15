"""意图矩阵路由器"""
from .intent_router import (
    Intent,
    IntentRouter,
    IntentScore,
    RouteDecision,
    ScoringConfig,
)
from .dispatcher import IntentDispatcher, DispatchResult

__all__ = [
    "Intent",
    "IntentRouter",
    "IntentScore",
    "RouteDecision",
    "ScoringConfig",
    "IntentDispatcher",
    "DispatchResult",
]
