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

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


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
    # 新增（V3）：追踪兜底路径与数据来源
    tool_called: Optional[str] = None       # LLM 路径填充
    route_path: str = "keyword"             # keyword / llm / fallback_no_key
    defects_source: Optional[str] = None    # inline / file_path / kb_fallback / none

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


# AskService 由 task 6 实现（先放占位，避免 __init__ import 报错）
class AskService:
    """占位实现，由 task 6 完成"""
    pass
