"""统一收口调度器 — 把 IntentRouter 决策映射成 Agent 调用

调用链：question (+ ctx) → IntentRouter.route → 校验 needs → 反射 handler

故意不引入 Slot 抽取（v1.0 路由器只选 intent）；defect_id / period / raw_log
由调用方显式传入。当 needs 不满足时返回结构化错误，由 API/CLI 决定如何展示。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..agent import DefectHunterAgent
from ..models import Defect
from ..router import IntentRouter, RouteDecision

logger = logging.getLogger(__name__)


_BUG_ID_RE = re.compile(r"([A-Z]+[A-Z0-9_-]*\d{2,})")


@dataclass
class DispatchResult:
    """统一应答结构（与 schemas.AskResponse 同构）"""

    status: str                        # decided / candidates / missing / no_match
    intent: Optional[str] = None
    intent_name: Optional[str] = None
    handler: Optional[str] = None
    score: Optional[float] = None
    report_md: Optional[str] = None
    top: List[Dict[str, Any]] = None   # 候选模式时填充
    reason: Optional[str] = None
    hint: Optional[str] = None         # missing 时给具体提示

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status":      self.status,
            "intent":      self.intent,
            "intent_name": self.intent_name,
            "handler":     self.handler,
            "score":       self.score,
            "report_md":   self.report_md,
            "top":         self.top or [],
            "reason":      self.reason,
            "hint":        self.hint,
        }


class IntentDispatcher:
    """统一收口调度器"""

    def __init__(self, agent: DefectHunterAgent, router: IntentRouter):
        self.agent = agent
        self.router = router

    @classmethod
    def build(cls, agent: Optional[DefectHunterAgent] = None,
              intents_yaml: Optional[str] = None) -> "IntentDispatcher":
        if intents_yaml is None:
            intents_yaml = str(
                Path(__file__).resolve().parent.parent.parent / "config" / "intents.yaml"
            )
        return cls(
            agent=agent or DefectHunterAgent(),
            router=IntentRouter.from_yaml(intents_yaml),
        )

    # ============================================================
    # 入口
    # ============================================================
    def dispatch(
        self,
        question: str,
        defects: Optional[List[Defect]] = None,
        period: str = "",
        raw_log: str = "",
        defect_id: str = "",
    ) -> DispatchResult:
        """处理一次自然语言问题

        :param question: 自然语言
        :param defects:  上下文台账（可选）
        :param period:   trend 分析周期
        :param raw_log:  rca 错误日志
        :param defect_id: 显式指定缺陷 id；为空时尝试从 question 抽取
        """
        decision: RouteDecision = self.router.route(question)

        if not decision.top:
            return DispatchResult(
                status="no_match",
                reason=decision.reason,
                hint="问题未命中任何意图关键词。例：'做数据质量分析' / 'BUG-007 是谁的锅'",
            )

        if decision.decided is None:
            return DispatchResult(
                status="candidates",
                top=[s.to_dict() for s in decision.top],
                reason=decision.reason,
                hint="请从候选意图中明确指定，或换一句更具体的话。",
            )

        intent = self.router.get_intent(decision.decided.intent_id)
        defects = defects or []

        # ---------- needs 守卫 ----------
        miss = self._guard_needs(intent.needs, defects, defect_id, raw_log, question)
        if miss:
            return DispatchResult(
                status="missing",
                intent=intent.id,
                intent_name=intent.name,
                handler=intent.handler,
                score=decision.decided.score,
                hint=miss,
            )

        # ---------- 反射调用 ----------
        try:
            report_md = self._invoke(intent, defects, period, raw_log, defect_id, question)
        except Exception as e:  # noqa: BLE001
            logger.exception("dispatch handler failed")
            return DispatchResult(
                status="missing",
                intent=intent.id,
                intent_name=intent.name,
                handler=intent.handler,
                hint=f"执行 {intent.handler} 失败: {e}",
            )

        return DispatchResult(
            status="decided",
            intent=intent.id,
            intent_name=intent.name,
            handler=intent.handler,
            score=decision.decided.score,
            report_md=report_md,
            top=[s.to_dict() for s in decision.top],
            reason=decision.reason,
        )

    # ============================================================
    # needs 守卫
    # ============================================================
    @staticmethod
    def _guard_needs(needs: List[str], defects: List[Defect],
                     defect_id: str, raw_log: str, question: str) -> Optional[str]:
        if "defects" in needs and not defects:
            return ("此意图需要台账数据。请通过 taizhang 字段传入，"
                    "或先 `python main.py kb import` 入库。")

        if "defect" in needs:
            did = defect_id or _extract_defect_id(question)
            if not did:
                return "此意图需要明确的缺陷 ID（如 BUG-007）。请在问题中包含或显式指定 defect_id。"
            if defects and not any(d.id == did for d in defects):
                return f"未在台账中找到缺陷 {did}，请检查 ID 或确认台账已上传。"

        if "defect_or_log" in needs:
            did = defect_id or _extract_defect_id(question)
            has_defect = bool(did) and any(d.id == did for d in defects)
            has_log = bool(raw_log and raw_log.strip())
            if not (has_defect or has_log):
                return "RCA 需要：① 一条 BUG-id 命中台账，或 ② 一段错误日志（raw_log）。"

        return None

    # ============================================================
    # 反射调用
    # ============================================================
    def _invoke(self, intent, defects: List[Defect],
                period: str, raw_log: str, defect_id: str, question: str) -> str:
        agent = self.agent
        h = intent.handler
        did = defect_id or _extract_defect_id(question)

        # 显式映射，可读性高于 inspect.signature
        if h == "quality":
            res = agent.quality(defects)
            return res.get("report_md", "") or _stringify(res)
        if h == "cluster":
            return agent.cluster(defects)
        if h == "trend":
            return agent.trend(defects, period=period or "")
        if h == "rca":
            target = next((d for d in defects if d.id == did), None) if did else None
            return agent.rca(defect=target, raw_log=raw_log or "")
        if h == "governance":
            return agent.governance(defects)
        if h == "responsibility":
            target = next((d for d in defects if d.id == did), None)
            if not target:
                raise ValueError(f"未找到缺陷 {did}")
            return agent.responsibility(target)
        if h == "responsibility_batch":
            return agent.responsibility_batch(defects)
        if h == "dedup":
            target = next((d for d in defects if d.id == did), None)
            if not target:
                raise ValueError(f"未找到缺陷 {did}")
            return agent.dedup(target)
        if h == "kb_profile":
            return agent.kb_profile()
        if h == "kb_cross_check_report":
            return agent.kb_cross_check_report(defects)
        if h == "kb_historical_patterns":
            return agent.kb_historical_patterns()
        if h == "analyze":
            res = agent.analyze(defects)
            return _stringify(res)

        raise ValueError(f"未实现的 handler 映射: {h}")


# ============================================================
# 工具
# ============================================================
def _extract_defect_id(question: str) -> str:
    """从问题中抽取缺陷 ID（BUG-007 / YYZL-172490 之类）"""
    if not question:
        return ""
    m = _BUG_ID_RE.search(question)
    return m.group(1) if m else ""


def _stringify(data: Any) -> str:
    """把字典/对象格式化成 Markdown 兼容字符串（兜底用）"""
    import json as _json
    if isinstance(data, str):
        return data
    try:
        return "```json\n" + _json.dumps(data, ensure_ascii=False, indent=2) + "\n```"
    except Exception:
        return str(data)
