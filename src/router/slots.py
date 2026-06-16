"""Slot 抽取层 — 从自然语言问题中抽取结构化参数

意图路由器只回答「用户想做什么」，slot 抽取回答「具体对哪条 / 哪段时间做」。
两者正交：路由结果决定调哪个 tool；slot 结果填充 tool 的入参。

抽取规则在 `config/intents.yaml` 的 `slots:` 字段中声明，与 keywords 同源。

约束：
- 抽不到 → 不抛错，只挂在 missing；调用层决定追问还是用默认值
- 显式参数（API 传的 defect_id/period/raw_log）优先级高于正则抽取
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

logger = logging.getLogger(__name__)


# ============================================================
# 数据结构
# ============================================================
@dataclass
class ExtractedSlots:
    """单次抽取的结果

    raw      : 实际抽到的键值（显式参数 + 正则结果合并）
    missing  : 已声明但没抽到的 slot 名（调用层据此判断是否追问）
    notes    : 解释性备注（如「period 未识别，使用全周期」）
    """
    raw: Dict[str, Any] = field(default_factory=dict)
    missing: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def get(self, name: str, default: Any = "") -> Any:
        return self.raw.get(name, default)

    def to_dict(self) -> Dict[str, Any]:
        return {"raw": dict(self.raw), "missing": list(self.missing), "notes": list(self.notes)}


@dataclass
class SlotRule:
    """单个 slot 的抽取规则"""
    name: str
    regex: Optional[re.Pattern] = None
    template: str = ""                       # 多组捕获组拼接模板，如 "{0} ~ {1}"
    multiline_threshold: int = 0             # 多行触发阈值（如 raw_log）
    triggers: List[str] = field(default_factory=list)  # 命中即触发的关键字（如 Exception/Traceback）

    def extract(self, question: str) -> Optional[Any]:
        """对单个 slot 抽值，返回 None 表示未抽到"""
        if self.regex is not None:
            m = self.regex.search(question or "")
            if m:
                if self.template:
                    # 用所有 group 填模板
                    return self.template.format(*m.groups())
                # 优先返回首个捕获组；无捕获组则用整段
                return m.group(1) if m.groups() else m.group(0)

        # multiline / triggers 用于 raw_log：默认不抽出整段（由调用层从 explicit 传），
        # 这里只判定「是否疑似日志」。命中则把整个 question 当 raw_log 返回。
        if self.multiline_threshold > 0:
            lines = (question or "").splitlines()
            if len(lines) >= self.multiline_threshold:
                return question
        if self.triggers and any(t in (question or "") for t in self.triggers):
            return question

        return None


# ============================================================
# 抽取器
# ============================================================
class SlotExtractor:
    """从 yaml 加载 slot 规则，按 intent_id 抽参数"""

    def __init__(self, rules_by_intent: Dict[str, List[SlotRule]]):
        self.rules = rules_by_intent

    @classmethod
    def from_yaml(cls, path: str | Path) -> "SlotExtractor":
        cfg_path = Path(path)
        if not cfg_path.exists():
            raise FileNotFoundError(f"intent yaml 不存在：{path}")
        with cfg_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        rules_by_intent: Dict[str, List[SlotRule]] = {}
        for raw in (data.get("intents") or []):
            iid = raw["id"]
            slot_cfg = raw.get("slots") or {}
            rules: List[SlotRule] = []
            for sname, sdef in slot_cfg.items():
                sdef = sdef or {}
                pattern = sdef.get("regex")
                rule = SlotRule(
                    name=sname,
                    regex=re.compile(pattern) if pattern else None,
                    template=sdef.get("template", "") or "",
                    multiline_threshold=int(sdef.get("multiline_threshold", 0) or 0),
                    triggers=list(sdef.get("triggers") or []),
                )
                rules.append(rule)
            rules_by_intent[iid] = rules
        logger.info("SlotExtractor loaded: %d intents have slots",
                    sum(1 for v in rules_by_intent.values() if v))
        return cls(rules_by_intent)

    # ---------- 抽取 ----------
    def extract(self, intent_id: str, question: str, **explicit) -> ExtractedSlots:
        """对指定 intent 抽参数

        :param intent_id: 路由器选中的 intent.id
        :param question:  原始问题
        :param explicit:  API/CLI 显式传入的参数（优先级最高），如 defect_id / period / raw_log
        :return: ExtractedSlots
        """
        result = ExtractedSlots()
        # 1. 显式参数直接采用（截掉空字符串）
        for k, v in explicit.items():
            if v not in ("", None):
                result.raw[k] = v

        # 2. 对未被显式覆盖的 slot 做正则抽取
        rules = self.rules.get(intent_id, [])
        for rule in rules:
            if rule.name in result.raw:
                continue
            value = rule.extract(question)
            if value is not None:
                result.raw[rule.name] = value
            else:
                # 仅声明就纳入 missing，让调用层根据 needs 决定是否追问
                result.missing.append(rule.name)

        return result

    # ---------- 工具 ----------
    def declared_slots(self, intent_id: str) -> List[str]:
        return [r.name for r in self.rules.get(intent_id, [])]
