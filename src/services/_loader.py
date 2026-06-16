"""defects 三路优先级加载（C4）

优先级：inline > file_path > kb_fallback > none
- inline: 调用方直接传入的 List[Defect]
- file_path: 服务端可读的台账 JSON 路径
- kb_fallback: 知识库 JSONL（仅当 use_kb_fallback=True 且文件存在）
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import List, Optional, Tuple

from ..loaders import load_taizhang_json
from ..models import Defect

logger = logging.getLogger(__name__)


def resolve_defects(
    inline: Optional[List[Defect]],
    file_path: str,
    use_kb_fallback: bool,
    kb_path: str,
) -> Tuple[List[Defect], str]:
    """三路 defects 加载

    :raises FileNotFoundError: 显式 file_path 不存在
    :return: (defects, source) source ∈ inline / file_path / kb_fallback / none
    """
    if inline:
        return list(inline), "inline"

    if file_path:
        defects, _ = load_taizhang_json(file_path)
        return defects, "file_path"

    if use_kb_fallback and kb_path and Path(kb_path).exists():
        return _load_kb_jsonl(kb_path), "kb_fallback"

    return [], "none"


def _load_kb_jsonl(kb_path: str) -> List[Defect]:
    """加载 JSONL 知识库（一行一条 Defect.to_dict）；单行损坏不阻塞整体"""
    defects: List[Defect] = []
    p = Path(kb_path)
    with p.open("r", encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                defects.append(Defect.from_dict(json.loads(line)))
            except Exception as e:  # noqa: BLE001
                logger.warning("KB JSONL line %d 解析失败: %s", ln, e)
    return defects
