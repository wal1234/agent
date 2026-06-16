"""统一自然语言问答入口

调用链：
    AskService.ask(question, defects/file_path/use_kb_fallback, period, raw_log, defect_id)
        → 1. resolve_defects（C4 三路优先级）
        → 2. IntentRouter 关键词路由（B3 快路径）
        → 3. 命中 → SlotExtractor + TOOL_REGISTRY[handler].invoke
        → 4. 未命中 / 候选 → LLM 单步 tool-use 兜底（D1）
        → 5. LLM 未配 → 返回候选 + 配 Key 引导（E3）
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..agent import DefectHunterAgent
from ..models import Defect
from ..router import IntentRouter
from ..router.slots import SlotExtractor
from ..tools import TOOL_REGISTRY, ToolCtx, set_ctx
from ..utils import LLMClient
from ._loader import resolve_defects
from ._llm_fallback import llm_pick_tool

logger = logging.getLogger(__name__)

_BUG_ID_RE = re.compile(r"([A-Z]+[A-Z0-9_-]*\d{2,})")


@dataclass
class AskResult:
    """统一应答结构（与 AskResponse schema 同构）

    status:
      - decided          关键词路由命中并执行成功
      - decided_by_llm   LLM 兜底命中并执行成功
      - candidates       关键词路由有候选但有歧义/低分
      - missing          意图正确但缺前置上下文
      - no_match         完全无法识别
    """
    status: str
    intent: Optional[str] = None
    intent_name: Optional[str] = None
    handler: Optional[str] = None
    score: Optional[float] = None
    report_md: Optional[str] = None
    top: List[Dict[str, Any]] = field(default_factory=list)
    reason: Optional[str] = None
    hint: Optional[str] = None
    tool_called: Optional[str] = None
    route_path: str = "keyword"
    defects_source: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status":          self.status,
            "intent":          self.intent,
            "intent_name":     self.intent_name,
            "handler":         self.handler,
            "score":           self.score,
            "report_md":       self.report_md,
            "top":             list(self.top),
            "reason":          self.reason,
            "hint":            self.hint,
            "tool_called":     self.tool_called,
            "route_path":      self.route_path,
            "defects_source":  self.defects_source,
        }


class AskService:
    """统一自然语言问答服务"""

    def __init__(
        self,
        agent: DefectHunterAgent,
        router: IntentRouter,
        slot_extractor: SlotExtractor,
        llm: Optional[LLMClient] = None,
    ):
        self.agent = agent
        self.router = router
        self.slot_extractor = slot_extractor
        # 复用 agent 内部 llm，便于测试 monkeypatch
        self.llm = llm or agent.llm

    @classmethod
    def build(
        cls,
        agent: Optional[DefectHunterAgent] = None,
        intents_yaml: Optional[str] = None,
    ) -> "AskService":
        if intents_yaml is None:
            intents_yaml = str(
                Path(__file__).resolve().parent.parent.parent
                / "config" / "intents.yaml"
            )
        agent = agent or DefectHunterAgent()
        return cls(
            agent=agent,
            router=IntentRouter.from_yaml(intents_yaml),
            slot_extractor=SlotExtractor.from_yaml(intents_yaml),
        )  # __init__ 内部 llm = llm or agent.llm 兜底，无需在此显式传

    # ============================================================
    # 入口
    # ============================================================
    def ask(
        self,
        question: str,
        defects: Optional[List[Defect]] = None,
        file_path: str = "",
        use_kb_fallback: bool = True,
        period: str = "",
        raw_log: str = "",
        defect_id: str = "",
    ) -> AskResult:
        # ── 1. 数据加载（C4）
        try:
            resolved, source = resolve_defects(
                inline=defects, file_path=file_path,
                use_kb_fallback=use_kb_fallback,
                kb_path=getattr(self.agent, "kb_path", "")
                        or getattr(self.agent.dedup_analyzer, "kb_path", ""),
            )
        except FileNotFoundError as e:
            return AskResult(
                status="missing",
                hint=f"台账文件无法读取：{e}",
                defects_source="none",
            )

        # ── 2. 关键词路由（B3 快路径）
        decision = self.router.route(question)

        if decision.decided:
            return self._run_keyword_path(
                decision, resolved, source, period, raw_log, defect_id, question,
            )

        # ── 3/4/5. LLM 兜底
        return self._run_llm_fallback(
            decision, resolved, source, question,
        )

    # ============================================================
    # 关键词路径
    # ============================================================
    def _run_keyword_path(
        self, decision, defects: List[Defect], defects_source: str,
        period: str, raw_log: str, defect_id: str, question: str,
    ) -> AskResult:
        intent = self.router.get_intent(decision.decided.intent_id)
        slots = self.slot_extractor.extract(
            intent.id, question,
            period=period, raw_log=raw_log, defect_id=defect_id,
        )

        # needs 守卫
        miss = self._guard_needs(intent.needs, defects, slots, question)
        if miss:
            return AskResult(
                status="missing",
                intent=intent.id, intent_name=intent.name, handler=intent.handler,
                score=decision.decided.score,
                top=[s.to_dict() for s in decision.top],
                reason=decision.reason,
                hint=miss,
                route_path="keyword",
                defects_source=defects_source,
            )

        # 调用 tool
        try:
            md = self._invoke_tool(intent.handler, defects)
        except Exception as e:  # noqa: BLE001
            logger.exception("ask keyword path 执行失败")
            return AskResult(
                status="missing",
                intent=intent.id, intent_name=intent.name, handler=intent.handler,
                hint=f"执行 {intent.handler} 失败：{e}",
                route_path="keyword",
                defects_source=defects_source,
            )

        return AskResult(
            status="decided",
            intent=intent.id, intent_name=intent.name, handler=intent.handler,
            score=decision.decided.score,
            report_md=md,
            top=[s.to_dict() for s in decision.top],
            reason=decision.reason,
            route_path="keyword",
            defects_source=defects_source,
        )

    def _invoke_tool(self, handler: str, defects: List[Defect]) -> str:
        """统一通过 TOOL_REGISTRY 调用，把 agent + defects 注入 ContextVar"""
        tool = TOOL_REGISTRY.get(handler)
        if tool is None:
            raise ValueError(f"未在 TOOL_REGISTRY 中注册 handler: {handler}")
        with set_ctx(ToolCtx(agent=self.agent, defects=defects)):
            return tool.invoke({})  # 现有 11 tool 全部 args_schema 为空，从 ctx 取

    # ============================================================
    # LLM 兜底
    # ============================================================
    def _run_llm_fallback(
        self, decision, defects: List[Defect], defects_source: str, question: str,
    ) -> AskResult:
        # E3: 无 Key 降级
        if not self.llm.is_configured():
            top_dicts = [s.to_dict() for s in decision.top]
            if not top_dicts:
                return AskResult(
                    status="no_match",
                    reason=decision.reason,
                    hint=("问题未命中任何意图关键词。"
                          "配置 ARK_API_KEY 后可启用自然语言兜底。"),
                    route_path="fallback_no_key",
                    defects_source=defects_source,
                )
            return AskResult(
                status="candidates",
                top=top_dicts,
                reason=decision.reason,
                hint=("请从候选意图中明确指定，或换一句更具体的话。"
                      "配置 ARK_API_KEY 后可启用自然语言兜底。"),
                route_path="fallback_no_key",
                defects_source=defects_source,
            )

        # LLM 单步 tool-use（D1）
        try:
            tool_name, tool, args = llm_pick_tool(question, self.llm, TOOL_REGISTRY)
        except Exception as e:  # noqa: BLE001
            logger.exception("LLM 兜底失败")
            return AskResult(
                status="missing",
                hint=f"LLM 兜底失败：{e}",
                top=[s.to_dict() for s in decision.top],
                route_path="llm",
                defects_source=defects_source,
            )

        if not tool_name or tool is None:
            return AskResult(
                status="no_match",
                reason=decision.reason,
                hint="LLM 也无法从工具集中选定，请换一句更具体的话。",
                top=[s.to_dict() for s in decision.top],
                route_path="llm",
                defects_source=defects_source,
            )

        try:
            with set_ctx(ToolCtx(agent=self.agent, defects=defects)):
                md = tool.invoke(args or {})
        except Exception as e:  # noqa: BLE001
            logger.exception("LLM 选中的 tool 执行失败")
            return AskResult(
                status="missing",
                handler=tool_name, tool_called=tool_name,
                hint=f"执行 {tool_name} 失败：{e}",
                top=[s.to_dict() for s in decision.top],
                route_path="llm",
                defects_source=defects_source,
            )

        return AskResult(
            status="decided_by_llm",
            handler=tool_name,
            tool_called=tool_name,
            report_md=md,
            top=[s.to_dict() for s in decision.top],
            route_path="llm",
            defects_source=defects_source,
        )

    # ============================================================
    # needs 守卫（与 router/dispatcher.py 同构，复用一份逻辑）
    # ============================================================
    @staticmethod
    def _guard_needs(needs: List[str], defects: List[Defect],
                     slots, question: str) -> Optional[str]:
        if "defects" in needs and not defects:
            return ("此意图需要台账数据。请通过 defects/file_path 传入，"
                    "或先 `python main.py kb import` 入库（再让兜底走知识库）。")

        did = slots.get("defect_id") or _extract_defect_id(question)

        if "defect" in needs:
            if not did:
                return "此意图需要明确的缺陷 ID（如 BUG-007）。"
            if defects and not any(d.id == did for d in defects):
                return f"未在台账中找到缺陷 {did}。"

        if "defect_or_log" in needs:
            has_defect = bool(did) and any(d.id == did for d in defects)
            has_log = bool(slots.get("raw_log"))
            if not (has_defect or has_log):
                return "RCA 需要：① 一条 BUG-id 命中台账，或 ② 一段错误日志（raw_log）。"

        return None


def _extract_defect_id(question: str) -> str:
    if not question:
        return ""
    m = _BUG_ID_RE.search(question)
    return m.group(1) if m else ""
