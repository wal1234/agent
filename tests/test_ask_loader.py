"""resolve_defects 三路优先级加载（C4）"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.models import Defect


@pytest.fixture
def sample_defect():
    return Defect.from_dict({"id": "BUG-001", "defect_name": "x"})


@pytest.fixture
def taizhang_file(tmp_path, sample_defect):
    p = tmp_path / "tz.json"
    p.write_text(json.dumps({
        "metadata": {},
        "defects": [{"id": "BUG-FILE-1", "defect_name": "from_file"}],
    }), encoding="utf-8")
    return str(p)


@pytest.fixture
def kb_file(tmp_path):
    p = tmp_path / "kb.jsonl"
    p.write_text(json.dumps({"id": "KB-1", "defect_name": "from_kb"}) + "\n",
                 encoding="utf-8")
    return str(p)


def test_resolve_defects_inline_wins(sample_defect, taizhang_file, kb_file):
    """inline > file_path > kb"""
    from src.services._loader import resolve_defects
    defects, src = resolve_defects(
        inline=[sample_defect],
        file_path=taizhang_file,
        use_kb_fallback=True,
        kb_path=kb_file,
    )
    assert src == "inline"
    assert defects[0].id == "BUG-001"


def test_resolve_defects_file_when_no_inline(taizhang_file, kb_file):
    from src.services._loader import resolve_defects
    defects, src = resolve_defects(
        inline=None, file_path=taizhang_file,
        use_kb_fallback=True, kb_path=kb_file,
    )
    assert src == "file_path"
    assert defects[0].id == "BUG-FILE-1"


def test_resolve_defects_kb_fallback(kb_file):
    from src.services._loader import resolve_defects
    defects, src = resolve_defects(
        inline=None, file_path="",
        use_kb_fallback=True, kb_path=kb_file,
    )
    assert src == "kb_fallback"
    assert defects[0].id == "KB-1"


def test_resolve_defects_none_when_kb_fallback_off():
    from src.services._loader import resolve_defects
    defects, src = resolve_defects(
        inline=None, file_path="",
        use_kb_fallback=False, kb_path="/no/such/path",
    )
    assert defects == []
    assert src == "none"


def test_resolve_defects_kb_missing_silent():
    from src.services._loader import resolve_defects
    defects, src = resolve_defects(
        inline=None, file_path="",
        use_kb_fallback=True, kb_path="/definitely/not/exist.jsonl",
    )
    assert defects == []
    assert src == "none"


def test_resolve_defects_file_not_found_raises():
    from src.services._loader import resolve_defects
    with pytest.raises(FileNotFoundError):
        resolve_defects(
            inline=None, file_path="/no/such/file.json",
            use_kb_fallback=False, kb_path="",
        )
