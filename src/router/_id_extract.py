"""共享：从自由文本中抽取缺陷 ID（BUG-007 / YYZL-172490 等）

提取理由：dispatcher 与 services.ask 都在做同一件事，曾经各写一份正则。
"""
from __future__ import annotations

import re

_BUG_ID_RE = re.compile(r"([A-Z]+[A-Z0-9_-]*\d{2,})")


def extract_defect_id(text: str) -> str:
    """从问题/日志中抽缺陷 ID；抽不到返回空串"""
    if not text:
        return ""
    m = _BUG_ID_RE.search(text)
    return m.group(1) if m else ""
