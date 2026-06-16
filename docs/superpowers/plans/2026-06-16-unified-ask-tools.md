# 统一对外接口（Ask + Tools）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `/api/v1/ask` 升级为统一对外接口：关键词路由优先 + LLM tool-use 兜底，CLI/HTTP 同步，TOOL_REGISTRY 成为唯一调用契约。

**Architecture:** 新增 `src/services/ask.py::AskService` 一站式装配；改造 `dispatcher._invoke` 走 TOOL_REGISTRY；`LLMClient` 增加 `complete_with_tools`；`AskRequest/Response` 扩三路数据来源 + 三种 route_path。

**Tech Stack:** Python 3.8+ / FastAPI / Click / pytest / langchain-core>=0.3 / 火山方舟 OpenAI 兼容协议（tool_choice="auto"）

---

## File Map

**新增**
- `src/services/__init__.py` — 包标识
- `src/services/_loader.py` — `resolve_defects()` 三路优先级加载
- `src/services/_llm_fallback.py` — 单步 tool-use（LLM 选 tool）
- `src/services/ask.py` — `AskService` 主类 + `AskResult` dataclass
- `tests/test_ask_loader.py`
- `tests/test_ask_llm_fallback.py`
- `tests/test_ask_service.py`

**改造**
- `requirements.txt` — 加 `langchain-core>=0.3`
- `src/utils/llm_client.py` — 加 `is_configured()` + `complete_with_tools()`
- `src/router/dispatcher.py` — `_invoke` 改用 `TOOL_REGISTRY`；接入 `SlotExtractor`
- `src/api/schemas.py` — `AskRequest/Response` 扩字段
- `src/api/app.py` — `/api/v1/ask` 改调 `AskService`
- `main.py` — `ask` 子命令改调 `AskService`，加 `--no-kb-fallback` 等参数

**不动**
- `src/tools/*` `src/agent.py` `src/analyzers/*` `src/router/{intent_router,slots,__init__}.py` 其他 15 个 endpoint

---

## Task 1：requirements 加 langchain-core

**Files:**
- Modify: `requirements.txt`

- [ ] **Step 1: 看一眼现状**

Run: `cat /mnt/d/AI/zhinengtest/requirements.txt | head -20`

- [ ] **Step 2: 追加依赖行**

在 `requirements.txt` 末尾追加：
```
langchain-core>=0.3,<1.0
```

- [ ] **Step 3: 安装并校验 import 不破**

Run:
```bash
cd /mnt/d/AI/zhinengtest && pip install 'langchain-core>=0.3,<1.0' 2>&1 | tail -5
python -c "from langchain_core.tools import BaseTool; from langchain_core.utils.function_calling import convert_to_openai_tool; print('ok')"
```
Expected: `ok`

- [ ] **Step 4: 跑一遍现有 test_tools 确认未破坏现状**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_tools.py -v 2>&1 | tail -15`
Expected: 全绿（langchain-core 已经是 src/tools 的隐式依赖，显化后不应改变行为）

- [ ] **Step 5: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add requirements.txt
git commit -m "build: 显式声明 langchain-core>=0.3 依赖

src/tools/*.py 已使用 langchain_core.tools.tool 装饰器，
本次将事实依赖写入 requirements.txt。"
```

---

## Task 2：LLMClient 加 is_configured() 工具方法（TDD）

**Files:**
- Test: `tests/test_llm_client.py`
- Modify: `src/utils/llm_client.py`

- [ ] **Step 1: 看一下 test_llm_client 现有结构**

Run: `cd /mnt/d/AI/zhinengtest && grep -n "def test_" tests/test_llm_client.py | head -10`

- [ ] **Step 2: 写失败测试**

在 `tests/test_llm_client.py` 末尾追加：
```python
def test_is_configured_true_when_api_key_present(monkeypatch):
    """有 api_key 时 is_configured() 返回 True"""
    from src.utils.llm_client import LLMClient
    client = LLMClient(provider="volcengine", model="glm-5.1", api_key="sk-test")
    assert client.is_configured() is True


def test_is_configured_false_when_api_key_missing(monkeypatch):
    """无 api_key 时 is_configured() 返回 False"""
    from src.utils.llm_client import LLMClient
    # 清掉所有可能的 ARK 环境变量
    for k in ("ARK_API_KEY", "VOLC_ARK_API_KEY", "VOLCENGINE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    client = LLMClient(provider="volcengine", model="glm-5.1", api_key="")
    assert client.is_configured() is False
```

- [ ] **Step 3: 跑测试验证失败**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_llm_client.py::test_is_configured_true_when_api_key_present -v 2>&1 | tail -5`
Expected: FAIL with `AttributeError: 'LLMClient' object has no attribute 'is_configured'`

- [ ] **Step 4: 实现方法**

在 `src/utils/llm_client.py` 的 `LLMClient` 类里、`get_status` 方法之前插入：
```python
    def is_configured(self) -> bool:
        """LLM 是否就绪可调用（仅看 api_key 是否非空，不发起网络）"""
        return bool(self.api_key)

```

- [ ] **Step 5: 跑两条新测试通过**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_llm_client.py::test_is_configured_true_when_api_key_present tests/test_llm_client.py::test_is_configured_false_when_api_key_missing -v 2>&1 | tail -10`
Expected: PASS x 2

- [ ] **Step 6: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add src/utils/llm_client.py tests/test_llm_client.py
git commit -m "feat(llm_client): 加 is_configured() 工具方法

供 AskService 在 LLM 兜底分支判断是否走 E3 降级路径。"
```

---

## Task 3：LLMClient 加 complete_with_tools()（TDD）

**Files:**
- Test: `tests/test_llm_client.py`
- Modify: `src/utils/llm_client.py`

- [ ] **Step 1: 写失败测试（mock OpenAI 客户端）**

在 `tests/test_llm_client.py` 末尾追加：
```python
class _FakeMessage:
    def __init__(self, content="", tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls


class _FakeChoice:
    def __init__(self, msg):
        self.message = msg


class _FakeResponse:
    def __init__(self, msg):
        self.choices = [_FakeChoice(msg)]


class _FakeToolCall:
    def __init__(self, name, args_json, call_id="call_1"):
        self.id = call_id
        self.type = "function"
        self.function = type("F", (), {"name": name, "arguments": args_json})()


class _FakeOpenAIClient:
    """记录传入参数 + 返回预设响应"""
    def __init__(self, response_msg):
        self._response_msg = response_msg
        self.last_kwargs = None
        self.chat = type("Chat", (), {"completions": self})()

    def create(self, **kwargs):
        self.last_kwargs = kwargs
        return _FakeResponse(self._response_msg)


def test_complete_with_tools_returns_tool_call(monkeypatch):
    """LLM 选了一个 tool，complete_with_tools 返回 (name, parsed_args)"""
    from src.utils.llm_client import LLMClient
    client = LLMClient(provider="volcengine", api_key="sk-test")

    fake_msg = _FakeMessage(
        content=None,
        tool_calls=[_FakeToolCall("quality", '{"foo": "bar"}')],
    )
    client._client = _FakeOpenAIClient(fake_msg)

    tools_spec = [{"type": "function",
                   "function": {"name": "quality", "description": "x",
                                "parameters": {"type": "object", "properties": {}}}}]
    name, args = client.complete_with_tools(
        system_prompt="route",
        user_prompt="做数据质量分析",
        tools=tools_spec,
    )
    assert name == "quality"
    assert args == {"foo": "bar"}
    # 校验 tool_choice 透传
    assert client._client.last_kwargs["tool_choice"] == "auto"
    assert client._client.last_kwargs["tools"] == tools_spec


def test_complete_with_tools_no_tool_call_returns_none(monkeypatch):
    """LLM 没选 tool 直接说话，返回 (None, {})"""
    from src.utils.llm_client import LLMClient
    client = LLMClient(provider="volcengine", api_key="sk-test")
    fake_msg = _FakeMessage(content="我不懂", tool_calls=None)
    client._client = _FakeOpenAIClient(fake_msg)

    name, args = client.complete_with_tools(
        system_prompt="x", user_prompt="y", tools=[],
    )
    assert name is None
    assert args == {}


def test_complete_with_tools_no_api_key_returns_none(monkeypatch):
    """无 api_key 时直接 (None, {})，不发起网络"""
    from src.utils.llm_client import LLMClient
    for k in ("ARK_API_KEY", "VOLC_ARK_API_KEY", "VOLCENGINE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    client = LLMClient(provider="volcengine", api_key="")
    name, args = client.complete_with_tools("x", "y", tools=[])
    assert name is None
    assert args == {}
```

- [ ] **Step 2: 跑测试验证失败**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_llm_client.py::test_complete_with_tools_returns_tool_call -v 2>&1 | tail -5`
Expected: FAIL with `AttributeError: 'LLMClient' object has no attribute 'complete_with_tools'`

- [ ] **Step 3: 实现 complete_with_tools**

在 `src/utils/llm_client.py` 的 `LLMClient.complete()` 之后插入：
```python
    def complete_with_tools(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list,
        tool_choice: str = "auto",
        max_retries: int = 2,
    ):
        """单步 tool-use：返回 (tool_name, args_dict)；LLM 没选/失败 → (None, {})

        仅支持 OpenAI 兼容协议（volcengine / ark / openai），anthropic 暂走 None。
        """
        if not self.api_key:
            return None, {}
        if self.provider not in ("volcengine", "ark", "openai"):
            logger.warning("complete_with_tools: provider %s 暂不支持，回退 None",
                           self.provider)
            return None, {}

        self._ensure_client()
        if not self._client:
            return None, {}

        last_err = None
        for retry in range(max_retries):
            try:
                resp = self._client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    tools=tools,
                    tool_choice=tool_choice,
                    max_tokens=self.max_tokens,
                    temperature=self.temperature,
                )
                msg = resp.choices[0].message
                tool_calls = getattr(msg, "tool_calls", None) or []
                if not tool_calls:
                    return None, {}

                first = tool_calls[0]
                name = getattr(first.function, "name", None)
                raw_args = getattr(first.function, "arguments", "") or "{}"
                import json as _json
                try:
                    args = _json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    args = {}
                return name, args

            except Exception as e:  # noqa: BLE001
                last_err = str(e)
                logger.error("complete_with_tools failed (retry %d/%d): %s",
                             retry + 1, max_retries, e)
                if retry < max_retries - 1:
                    time.sleep(2 ** retry)

        logger.error("complete_with_tools exhausted retries: %s", last_err)
        return None, {}

```

- [ ] **Step 4: 跑测试通过**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_llm_client.py -v 2>&1 | tail -20`
Expected: 全绿（含 3 条新测试 + 已有所有测试）

- [ ] **Step 5: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add src/utils/llm_client.py tests/test_llm_client.py
git commit -m "feat(llm_client): 加 complete_with_tools 单步 tool-use 接口

OpenAI 兼容协议（含火山方舟）原生支持 tool_choice='auto'，
返回 (tool_name, args_dict) 给 AskService 的 LLM 兜底分支使用。
不支持的 provider（如 anthropic）回退 (None, {})。"
```

---

## Task 4：services 包骨架 + AskResult dataclass

**Files:**
- Create: `src/services/__init__.py`
- Create: `src/services/ask.py`（仅放 AskResult，AskService 下个任务）
- Test: `tests/test_ask_service.py`

- [ ] **Step 1: 写包骨架**

新建 `src/services/__init__.py`：
```python
"""服务层：装配多个底层模块成一个统一对外接口

- ask.py: 统一自然语言问答入口（关键词路由 + LLM 兜底）
"""
from .ask import AskResult, AskService

__all__ = ["AskResult", "AskService"]
```

- [ ] **Step 2: 写 AskResult 单测**

新建 `tests/test_ask_service.py`：
```python
"""AskService 测试套（按任务顺序拆分文件，本文件覆盖主流程）"""
from __future__ import annotations


def test_ask_result_to_dict_minimal():
    from src.services.ask import AskResult
    r = AskResult(status="decided", report_md="# hi")
    d = r.to_dict()
    assert d["status"] == "decided"
    assert d["report_md"] == "# hi"
    assert d["top"] == []
    assert d["route_path"] == "keyword"  # 默认值


def test_ask_result_to_dict_full():
    from src.services.ask import AskResult
    r = AskResult(
        status="decided_by_llm",
        intent="quality", intent_name="数据质量分析", handler="quality",
        score=5.0, report_md="# x", top=[{"intent": "quality", "score": 5}],
        reason="ok", hint=None, tool_called="quality",
        route_path="llm", defects_source="inline",
    )
    d = r.to_dict()
    assert d["tool_called"] == "quality"
    assert d["route_path"] == "llm"
    assert d["defects_source"] == "inline"
    assert d["top"][0]["intent"] == "quality"
```

- [ ] **Step 3: 跑测试看失败**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_ask_service.py -v 2>&1 | tail -10`
Expected: FAIL with `ModuleNotFoundError: No module named 'src.services'`

- [ ] **Step 4: 实现 AskResult**

新建 `src/services/ask.py`：
```python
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
```

- [ ] **Step 5: 跑测试通过**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_ask_service.py -v 2>&1 | tail -10`
Expected: PASS x 2

- [ ] **Step 6: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add src/services/__init__.py src/services/ask.py tests/test_ask_service.py
git commit -m "feat(services): 新增 services 包骨架 + AskResult dataclass

AskResult 是 AskService 的对外应答模型，与 api.schemas.AskResponse 同构。
新增三个字段追踪 V3 兜底路径：tool_called / route_path / defects_source。"
```

---

## Task 5：resolve_defects 三路优先级加载（TDD）

**Files:**
- Create: `src/services/_loader.py`
- Test: `tests/test_ask_loader.py`

- [ ] **Step 1: 写失败测试**

新建 `tests/test_ask_loader.py`：
```python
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
```

- [ ] **Step 2: 跑测试看失败**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_ask_loader.py -v 2>&1 | tail -15`
Expected: 全部 FAIL with `ModuleNotFoundError: src.services._loader`

- [ ] **Step 3: 实现 resolve_defects**

新建 `src/services/_loader.py`：
```python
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
```

- [ ] **Step 4: 跑测试通过**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_ask_loader.py -v 2>&1 | tail -15`
Expected: PASS x 6

- [ ] **Step 5: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add src/services/_loader.py tests/test_ask_loader.py
git commit -m "feat(services): resolve_defects 三路优先级加载

inline > file_path > kb_fallback > none
KB JSONL 单行损坏 warning 跳过，不阻塞整体加载。"
```

---

## Task 6：LLM 单步 tool-use 兜底（TDD）

**Files:**
- Create: `src/services/_llm_fallback.py`
- Test: `tests/test_ask_llm_fallback.py`

- [ ] **Step 1: 写失败测试**

新建 `tests/test_ask_llm_fallback.py`：
```python
"""LLM 兜底分支：把 TOOL_REGISTRY 喂给 LLM 让它选一个调一次"""
from __future__ import annotations

from unittest.mock import MagicMock


def test_llm_pick_tool_returns_tool_name_and_args():
    """LLM 选了 cluster，返回 (cluster_tool, {})"""
    from src.services._llm_fallback import llm_pick_tool
    from src.tools import TOOL_REGISTRY

    fake_llm = MagicMock()
    fake_llm.complete_with_tools.return_value = ("cluster", {})

    name, tool, args = llm_pick_tool("帮我看共性问题", fake_llm, TOOL_REGISTRY)
    assert name == "cluster"
    assert tool is TOOL_REGISTRY["cluster"]
    assert args == {}
    # tools 参数应是 OpenAI tool spec 列表
    kwargs = fake_llm.complete_with_tools.call_args.kwargs
    tools_arg = kwargs["tools"]
    assert isinstance(tools_arg, list) and len(tools_arg) >= 10
    assert all(t["type"] == "function" for t in tools_arg)
    names = {t["function"]["name"] for t in tools_arg}
    assert "cluster" in names and "quality" in names


def test_llm_pick_tool_returns_none_when_llm_no_choice():
    """LLM 没选 → (None, None, {})"""
    from src.services._llm_fallback import llm_pick_tool
    from src.tools import TOOL_REGISTRY

    fake_llm = MagicMock()
    fake_llm.complete_with_tools.return_value = (None, {})

    name, tool, args = llm_pick_tool("天气怎么样", fake_llm, TOOL_REGISTRY)
    assert name is None
    assert tool is None
    assert args == {}


def test_llm_pick_tool_returns_none_when_llm_picks_unknown_tool():
    """LLM 编了一个不在 registry 的 tool 名 → 当无效"""
    from src.services._llm_fallback import llm_pick_tool
    from src.tools import TOOL_REGISTRY

    fake_llm = MagicMock()
    fake_llm.complete_with_tools.return_value = ("nonexistent_tool", {"x": 1})

    name, tool, args = llm_pick_tool("X", fake_llm, TOOL_REGISTRY)
    assert name is None
    assert tool is None
```

- [ ] **Step 2: 跑测试看失败**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_ask_llm_fallback.py -v 2>&1 | tail -10`
Expected: FAIL with `ModuleNotFoundError`

- [ ] **Step 3: 实现 llm_pick_tool**

新建 `src/services/_llm_fallback.py`：
```python
"""LLM 单步 tool-use 兜底（D1）

把 TOOL_REGISTRY 序列化成 OpenAI tool spec → 1 次 LLM 调用 → 解析 tool_call
不做 ReAct，不回灌结果给 LLM。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

logger = logging.getLogger(__name__)


_SYSTEM_PROMPT = (
    "你是生产缺陷分析助手。可调用以下工具帮用户回答问题。"
    "请只调用一次最合适的工具，不要给出额外解释。"
    "若所有工具都不合适，不要调用任何工具，直接说"无合适工具"。"
)


def build_openai_tools(registry: Dict[str, BaseTool]) -> list:
    """把 langchain BaseTool 注册表转成 OpenAI tools 数组"""
    return [convert_to_openai_tool(t) for t in registry.values()]


def llm_pick_tool(
    question: str,
    llm,                              # 鸭子类型：要有 complete_with_tools
    registry: Dict[str, BaseTool],
) -> Tuple[Optional[str], Optional[BaseTool], Dict[str, Any]]:
    """让 LLM 从 registry 中选一个 tool

    :return: (tool_name, tool_instance, args)；选不出 → (None, None, {})
    """
    tools_spec = build_openai_tools(registry)
    name, args = llm.complete_with_tools(
        system_prompt=_SYSTEM_PROMPT,
        user_prompt=question,
        tools=tools_spec,
    )
    if not name:
        return None, None, {}

    tool = registry.get(name)
    if tool is None:
        logger.warning("LLM picked unknown tool: %s（registry 内不存在）", name)
        return None, None, {}

    return name, tool, args or {}
```

- [ ] **Step 4: 跑测试通过**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_ask_llm_fallback.py -v 2>&1 | tail -10`
Expected: PASS x 3

- [ ] **Step 5: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add src/services/_llm_fallback.py tests/test_ask_llm_fallback.py
git commit -m "feat(services): LLM 单步 tool-use 兜底实现

把 TOOL_REGISTRY 转成 OpenAI tool spec 喂给 LLM，
1 次 tool_call 即终结，不做 ReAct。
LLM 选了不存在的 tool 名时降级为 (None, None, {})。"
```

---

## Task 7：AskService 主类装配（TDD）

**Files:**
- Modify: `src/services/ask.py`
- Test: `tests/test_ask_service.py`

- [ ] **Step 1: 看一下 IntentRouter / Intent / SlotExtractor 已有签名**

Run: `cd /mnt/d/AI/zhinengtest && grep -n "^class\|def route\|def extract\|def get_intent" src/router/intent_router.py src/router/slots.py | head -20`

- [ ] **Step 2: 在 tests/test_ask_service.py 末尾追加 AskService 测试**

```python
# ============================================================
# AskService 主流程测试
# ============================================================
from unittest.mock import MagicMock, patch

import pytest

from src.models import Defect


@pytest.fixture
def fake_agent():
    """伪 DefectHunterAgent：tools 用 ContextVar 拿，所以 agent 只需要 quality()/cluster()/...
    返回固定字符串"""
    a = MagicMock()
    a.kb_path = "/tmp/_ask_test_kb_does_not_exist.jsonl"
    a.quality.return_value = {"report_md": "# QUALITY"}
    a.cluster.return_value = "# CLUSTER"
    a.trend.return_value = "# TREND"
    a.kb_profile.return_value = "# KB_PROFILE"
    return a


@pytest.fixture
def sample_defects():
    return [Defect.from_dict({"id": "BUG-1", "defect_name": "x"})]


def test_ask_keyword_decided_path(fake_agent, sample_defects):
    """关键词路由命中 → status=decided, route_path=keyword"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)

    result = svc.ask(
        question="做一份数据质量分析",
        defects=sample_defects,
    )
    assert result.status == "decided"
    assert result.handler == "quality"
    assert result.route_path == "keyword"
    assert result.defects_source == "inline"
    assert result.report_md == "# QUALITY"


def test_ask_keyword_missing_defects(fake_agent):
    """命中 quality 但无台账 → status=missing"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)
    result = svc.ask(question="做一份数据质量分析", defects=None,
                     use_kb_fallback=False)
    assert result.status == "missing"
    assert "台账" in (result.hint or "")


def test_ask_no_match_no_llm_key_returns_candidates(fake_agent, sample_defects):
    """无 LLM Key 且关键词低分 → status=candidates, route_path=fallback_no_key（E3）"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)
    # 装一个 mock llm 模拟无 key
    svc.llm = MagicMock()
    svc.llm.is_configured.return_value = False

    result = svc.ask(question="今天天气怎么样", defects=sample_defects)
    assert result.status in ("no_match", "candidates")
    assert result.route_path == "fallback_no_key"
    assert "ARK_API_KEY" in (result.hint or "")


def test_ask_llm_fallback_decided(fake_agent, sample_defects):
    """关键词未命中但 LLM 选 cluster → status=decided_by_llm, route_path=llm"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)
    svc.llm = MagicMock()
    svc.llm.is_configured.return_value = True
    # mock 掉 _llm_fallback.llm_pick_tool 的内部依赖
    from src.tools import TOOL_REGISTRY
    cluster_tool = TOOL_REGISTRY["cluster"]
    with patch("src.services.ask.llm_pick_tool",
               return_value=("cluster", cluster_tool, {})):
        result = svc.ask(question="给我归归类那些莫名其妙的事", defects=sample_defects)

    assert result.status == "decided_by_llm"
    assert result.route_path == "llm"
    assert result.tool_called == "cluster"
    assert result.report_md == "# CLUSTER"


def test_ask_llm_fallback_no_match(fake_agent, sample_defects):
    """LLM 也选不出 → status=no_match"""
    from src.services.ask import AskService
    svc = AskService.build(agent=fake_agent)
    svc.llm = MagicMock()
    svc.llm.is_configured.return_value = True
    with patch("src.services.ask.llm_pick_tool", return_value=(None, None, {})):
        result = svc.ask(question="abcxyz123", defects=sample_defects)
    assert result.status == "no_match"
    assert result.route_path == "llm"
```

- [ ] **Step 3: 跑测试看失败**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_ask_service.py -v 2>&1 | tail -20`
Expected: 5 条新测试 FAIL（AskService 未实现）

- [ ] **Step 4: 实现 AskService**

替换 `src/services/ask.py` 的占位 `class AskService: pass`，把整个文件写成：

```python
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
            llm=agent.llm,
        )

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
```

- [ ] **Step 5: 跑测试通过**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_ask_service.py -v 2>&1 | tail -25`
Expected: 7 条全 PASS（含 task 4 的 2 条 + 本任务 5 条）

- [ ] **Step 6: 跑全量测试，确认未破坏现有**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/ -v 2>&1 | tail -30`
Expected: 全绿

- [ ] **Step 7: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add src/services/ask.py tests/test_ask_service.py
git commit -m "feat(services): AskService 主类装配（关键词路由 + LLM 兜底）

- B3 快路径：IntentRouter 命中 → SlotExtractor → TOOL_REGISTRY[handler]
- D1 兜底：LLM 单步 tool-use（非 ReAct）
- E3 降级：无 LLM Key 时返回候选 + 配 Key 引导
- 全部通过 ContextVar 给 tool 注入 (agent, defects)"
```

---

## Task 8：dispatcher 改用 TOOL_REGISTRY（替换 if-else）

**Files:**
- Modify: `src/router/dispatcher.py`

- [ ] **Step 1: 跑现有 dispatcher 相关测试，记录基线**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/ -k "dispatch or intent_router" -v 2>&1 | tail -20`
Expected: 全绿。**记录通过数**作为回归基线。

- [ ] **Step 2: 改造 _invoke**

打开 `src/router/dispatcher.py`，把 `_invoke` 整段（约 35 行 if-else，从 `def _invoke` 到 `raise ValueError`）替换为：
```python
    def _invoke(self, intent, defects: List[Defect],
                period: str, raw_log: str, defect_id: str, question: str) -> str:
        """通过 TOOL_REGISTRY 反射调用，不再写 if-else 分发"""
        from ..tools import TOOL_REGISTRY, ToolCtx, set_ctx

        h = intent.handler
        tool = TOOL_REGISTRY.get(h)
        if tool is None:
            raise ValueError(f"未在 TOOL_REGISTRY 中注册 handler: {h}")

        # period / raw_log / defect_id 当前 11 个 tool 都不显式吃；
        # 它们由 ToolCtx + agent 内部状态读取。新增 tool 如声明 args_schema
        # 字段，可在此 dict 拼装入参。
        tool_args: dict = {}

        with set_ctx(ToolCtx(agent=self.agent, defects=defects)):
            result = tool.invoke(tool_args)
        return result if isinstance(result, str) else _stringify(result)
```

- [ ] **Step 3: 检查 import 顺序**

确保 `src/router/dispatcher.py` 顶部 import 区不变（`from ..tools` 在 `_invoke` 内部 import 可避免循环依赖）。

- [ ] **Step 4: 跑回归**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/ -v 2>&1 | tail -30`
Expected: 全绿，与 Step 1 基线相同通过数 +（task 4-7 的新增）。

- [ ] **Step 5: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add src/router/dispatcher.py
git commit -m "refactor(router): dispatcher._invoke 改用 TOOL_REGISTRY 反射

干掉 35 行 if-else 分发，改为 TOOL_REGISTRY[handler].invoke()。
ToolCtx 注入 (agent, defects)，与 AskService 走同一调用契约。
对外 dispatch() 行为不变，16 endpoint 兼容。"
```

---

## Task 9：API schema/handler 升级（TDD）

**Files:**
- Modify: `src/api/schemas.py`
- Modify: `src/api/app.py`
- Test: `tests/test_api.py`

- [ ] **Step 1: 看一下 test_api.py 现有 ask 相关测试**

Run: `cd /mnt/d/AI/zhinengtest && grep -n "ask\|/api/v1/ask" tests/test_api.py | head -20`

- [ ] **Step 2: 在 tests/test_api.py 末尾追加新测试**

```python
# ============================================================
# AskService 升级版 endpoint 测试（V3）
# ============================================================
def test_ask_endpoint_returns_route_path_field(client_with_kb):
    """response 应包含 route_path / defects_source 字段"""
    client = client_with_kb
    resp = client.post("/api/v1/ask", json={
        "question": "知识库画像",
        "use_kb_fallback": True,
    })
    assert resp.status_code == 200
    body = resp.json()
    assert "route_path" in body
    assert "defects_source" in body
    # 知识库画像 needs 为空，即使无数据也应该 decided
    assert body["status"] in ("decided", "missing")


def test_ask_endpoint_inline_defects_source(client_with_kb, sample_taizhang_payload):
    """传 taizhang 时 defects_source=inline"""
    client = client_with_kb
    resp = client.post("/api/v1/ask", json={
        "question": "做一份数据质量分析",
        "taizhang": sample_taizhang_payload,
    })
    assert resp.status_code == 200
    body = resp.json()
    if body["status"] == "decided":
        assert body["defects_source"] == "inline"
        assert body["route_path"] == "keyword"
```

> **注意**：`client_with_kb` 和 `sample_taizhang_payload` 是 fixture。如果 `tests/test_api.py` 已有它们就直接用；否则在文件顶部相应位置新增（参考 `tests/test_api.py` 已有 fixture 模式）。如果不确定，**先看一眼现有 fixture**：
>
> Run: `cd /mnt/d/AI/zhinengtest && grep -nE "@pytest.fixture|def client|def sample" tests/test_api.py | head -20`
>
> 没有合适 fixture 时，可在测试函数顶部直接构造（自包含模式）：
> ```python
> from fastapi.testclient import TestClient
> from src.api import app as _app_module
> client = TestClient(_app_module.app)
> ```

- [ ] **Step 3: 跑测试看失败**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_api.py -k "ask_endpoint_returns_route_path or ask_endpoint_inline" -v 2>&1 | tail -10`
Expected: FAIL（response 缺 `route_path` / `defects_source`）

- [ ] **Step 4: 升级 AskRequest/AskResponse schema**

打开 `src/api/schemas.py`，把 `AskRequest` 整段替换：
```python
class AskRequest(BaseModel):
    """统一智能问答入口

    数据来源三路优先级：taizhang > file_path > 知识库回退。
    """
    question: str = Field(..., description="自然语言问题")
    taizhang: Optional[TaiZhangIn] = Field(None, description="台账数据（最高优先）")
    file_path: Optional[str] = Field("", description="服务端可读的台账 JSON 路径")
    use_kb_fallback: bool = Field(True, description="前两个都没有时是否回退知识库")
    period: Optional[str] = Field("", description="趋势分析周期")
    raw_log: Optional[str] = Field("", description="错误日志（rca 用）")
    defect_id: Optional[str] = Field("", description="缺陷 ID（responsibility/dedup/rca 用）")
```

把 `AskResponse` 整段替换：
```python
class AskResponse(BaseModel):
    """统一应答

    status:
      - decided          关键词路由命中并执行成功
      - decided_by_llm   LLM 兜底命中并执行成功（V3 新增）
      - candidates       关键词路由有候选/歧义
      - missing          意图正确但缺前置上下文
      - no_match         完全无法识别
    """
    status: str
    intent: Optional[str] = None
    intent_name: Optional[str] = None
    handler: Optional[str] = None
    score: Optional[float] = None
    report_md: Optional[str] = None
    top: List[IntentScoreOut] = []
    reason: Optional[str] = None
    hint: Optional[str] = None
    # V3 新增
    tool_called: Optional[str] = None
    route_path: str = "keyword"          # keyword / llm / fallback_no_key
    defects_source: Optional[str] = None  # inline / file_path / kb_fallback / none
```

- [ ] **Step 5: 升级 /api/v1/ask handler**

打开 `src/api/app.py`，找到 `@app.post("/api/v1/ask"` 那段（约 240–265 行），把整个 `async def ask(req: AskRequest):` 函数体替换为：

```python
    @app.post("/api/v1/ask", response_model=AskResponse,
                tags=["统一入口"], dependencies=[Depends(get_api_key)])
    async def ask(req: AskRequest):
        """统一智能问答入口（V3）

        关键词路由优先 + LLM tool-use 兜底；
        数据来源三路：taizhang > file_path > kb_fallback。
        """
        from ..services import AskService

        defects = taizhang_to_defects(req.taizhang) if req.taizhang else None
        svc = AskService.build(agent=_agent())  # 复用全局 agent 单例
        result = svc.ask(
            question=req.question,
            defects=defects,
            file_path=req.file_path or "",
            use_kb_fallback=req.use_kb_fallback,
            period=req.period or "",
            raw_log=req.raw_log or "",
            defect_id=req.defect_id or "",
        )
        return AskResponse(**result.to_dict())
```

> **注意**：`_agent()` 是 `src/api/app.py` 现有的全局 agent 取用方式。如果命名不同（如 `_dispatcher().agent`），用现存的同等手段。如果不确定：
>
> Run: `cd /mnt/d/AI/zhinengtest && grep -n "def _agent\|def _dispatcher\|DefectHunterAgent()" src/api/app.py | head`

- [ ] **Step 6: 跑回归 + 新测试**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/test_api.py -v 2>&1 | tail -25`
Expected: 全绿（含旧 ask 测试 + 2 条新测试）

- [ ] **Step 7: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add src/api/schemas.py src/api/app.py tests/test_api.py
git commit -m "feat(api): /api/v1/ask 升级为 AskService + V3 字段

AskRequest 新增 file_path / use_kb_fallback / defect_id；
AskResponse 新增 tool_called / route_path / defects_source。
status 增加 decided_by_llm（LLM 兜底命中）。
其余 15 个 endpoint 不动。"
```

---

## Task 10：CLI ask 子命令升级

**Files:**
- Modify: `main.py`

- [ ] **Step 1: 改 ask 子命令**

打开 `main.py`，找到 `@cli.command()` 之上的 `def ask` 那段（约 329–374 行），把整个 `def ask(...):` 函数（含 click options）替换为：

```python
@cli.command()
@click.argument("question")
@click.option("--file", "json_file", default="",
              help="台账 JSON（命中需要 defects 的意图时必传）")
@click.option("--no-kb-fallback", is_flag=True,
              help="禁止数据兜底回退到知识库")
@click.option("--period", default="", help="趋势分析周期，如 '2025年'")
@click.option("--raw-log", default="", help="错误日志")
@click.option("--defect-id", default="", help="缺陷 ID（rca/responsibility/dedup 用）")
@click.option("--output", default="", help="报告输出路径")
@click.pass_context
def ask(ctx, question, json_file, no_kb_fallback, period, raw_log, defect_id, output):
    """自然语言一句话调度（统一入口）

    \b
    示例：
      python main.py ask "做一份数据质量分析" --file data/samples/your-taizhang.json
      python main.py ask "BUG-007 是谁的锅"     --file your-taizhang.json --defect-id BUG-007
      python main.py ask "知识库画像"   # 走 kb_fallback，不需要 file
    """
    from src.services import AskService

    defects = load_defects(json_file) if json_file else None
    svc = AskService.build(agent=ctx.obj["agent"])
    result = svc.ask(
        question=question,
        defects=defects,
        use_kb_fallback=not no_kb_fallback,
        period=period,
        raw_log=raw_log,
        defect_id=defect_id,
    )

    if result.status in ("decided", "decided_by_llm"):
        tag = "命中" if result.status == "decided" else "LLM 兜底"
        path_label = result.route_path
        click.echo(f"✅ [{tag}] handler={result.handler}  route={path_label}  "
                   f"data_src={result.defects_source}")
        click.echo("─" * 60)
        click.echo(result.report_md or "")
        _output(result.report_md or "", output or None)
    elif result.status == "candidates":
        click.echo(f"⚠️  存在歧义 ({result.route_path}): {result.reason}")
        click.echo(f"   {result.hint or ''}")
        for s in result.top:
            click.echo(f"  - [{s['intent']}] {s['name']}  score={s['score']}")
    elif result.status == "missing":
        click.echo(f"❌ 缺少前置上下文（intent={result.intent}）")
        click.echo(f"   {result.hint}")
        sys.exit(1)
    else:  # no_match
        click.echo(f"❌ 未识别意图: {result.reason or ''}")
        click.echo(f"   {result.hint or ''}")
        sys.exit(1)
```

- [ ] **Step 2: 冒烟一下 CLI 帮助文本**

Run: `cd /mnt/d/AI/zhinengtest && python main.py ask --help 2>&1 | tail -20`
Expected: 显示新 `--no-kb-fallback / --defect-id` 等选项

- [ ] **Step 3: 知识库画像无文件路径冒烟（不依赖 LLM）**

Run:
```bash
cd /mnt/d/AI/zhinengtest && python main.py ask "知识库画像" --no-kb-fallback 2>&1 | head -10
```
Expected: 输出 `❌ 缺少前置上下文` 或 `命中`（取决于知识库当前是否存在），但**不崩溃**。

- [ ] **Step 4: 全量回归测试**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/ 2>&1 | tail -10`
Expected: 全绿

- [ ] **Step 5: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add main.py
git commit -m "feat(cli): ask 子命令切到 AskService + 新增三路兜底参数

新增 --no-kb-fallback / --defect-id 选项；
命中后输出 route_path 与 defects_source 帮排错。
旧 IntentDispatcher 路径仍被 16 个底层 endpoint 复用。"
```

---

## Task 11：等价性验收（spec §11.1）

**Files:** 仅运行验证，无代码改动

- [ ] **Step 1: 准备一份小台账**

Run:
```bash
cd /mnt/d/AI/zhinengtest
ls data/samples/ | head -5
# 找到任何一份现成的 *.json，否则生成一个最小 fixture：
python -c "
import json, pathlib
p = pathlib.Path('data/samples/_ask_smoke.json')
p.write_text(json.dumps({
  'metadata': {},
  'defects': [
    {'id':'BUG-1','defect_name':'积分异常','module':'科技缺陷','priority':'P2'},
    {'id':'BUG-2','defect_name':'越权访问','module':'安全漏洞','priority':'P1'},
  ]
}, ensure_ascii=False), encoding='utf-8')
print(p)
"
```

- [ ] **Step 2: 等价性 1 — quality**

Run:
```bash
cd /mnt/d/AI/zhinengtest
python main.py ask "做一份数据质量分析" --file data/samples/_ask_smoke.json --output /tmp/_ask_q.md 2>&1 | tail -3
python main.py quality --file data/samples/_ask_smoke.json --output /tmp/_direct_q.md 2>&1 | tail -3
diff /tmp/_ask_q.md /tmp/_direct_q.md && echo "EQ_PASS"
```
Expected: `EQ_PASS`（两份 Markdown 完全一致）

- [ ] **Step 3: 等价性 2 — cluster**

Run:
```bash
cd /mnt/d/AI/zhinengtest
python main.py ask "缺陷归类共性" --file data/samples/_ask_smoke.json --output /tmp/_ask_c.md 2>&1 | tail -3
python main.py cluster --file data/samples/_ask_smoke.json --output /tmp/_direct_c.md 2>&1 | tail -3
diff /tmp/_ask_c.md /tmp/_direct_c.md && echo "EQ_PASS"
```
Expected: `EQ_PASS`

> **若 LLM 已配 Key 导致两次输出非确定性差异**：把验收降级为"两份都 status=decided 且非空"。这是 LLM 行为，不是 ask 路径 bug。

- [ ] **Step 4: missing 路径冒烟**

Run:
```bash
cd /mnt/d/AI/zhinengtest
python main.py ask "做一份数据质量分析" --no-kb-fallback 2>&1
echo "exit=$?"
```
Expected: 输出 `❌ 缺少前置上下文` + `exit=1`

- [ ] **Step 5: HTTP 端点冒烟（启动服务后单 endpoint 测试，跳过此步如端口被占）**

Run（**可选**，端口空闲时）：
```bash
cd /mnt/d/AI/zhinengtest && python main.py serve --port 18000 &
SERVE_PID=$!
sleep 3
curl -s -X POST http://localhost:18000/api/v1/ask \
     -H "Content-Type: application/json" \
     -d '{"question": "知识库画像", "use_kb_fallback": true}' | python -m json.tool | head -20
kill $SERVE_PID 2>/dev/null
```
Expected: JSON 含 `status / route_path / defects_source` 字段

- [ ] **Step 6: 清理临时文件**

Run:
```bash
rm -f /tmp/_ask_q.md /tmp/_direct_q.md /tmp/_ask_c.md /tmp/_direct_c.md
rm -f /mnt/d/AI/zhinengtest/data/samples/_ask_smoke.json
```

- [ ] **Step 7: Commit（如果有任何改动；否则跳过）**

```bash
cd /mnt/d/AI/zhinengtest
git status
# 如果干净，跳过 commit
```

---

## Task 12：文档同步

**Files:**
- Modify: `PROJECT.md`
- Modify: `CLAUDE.md`

- [ ] **Step 1: PROJECT.md 加一节"V3：统一对外接口"**

打开 `PROJECT.md`，在 §3.2「V2 服务化」之后插入新节：

```markdown
### 3.3 V3 统一对外接口（已实现）

| 模块 | 状态 |
|------|------|
| `AskService`（关键词路由 + LLM 兜底）| ✅ |
| `TOOL_REGISTRY` 唯一调用契约 | ✅ |
| `LLMClient.complete_with_tools` 单步 tool-use | ✅ |
| `/api/v1/ask` 三路数据来源（inline / file_path / kb_fallback）| ✅ |
| CLI `python main.py ask "..."` 同源 | ✅ |
| 11 个 `@tool` 模块（langchain-core）| ✅ |

**调用链**：
```
ask(question)
 → resolve_defects [inline > file > kb]
 → IntentRouter (关键词 0 token)
   ├─ decided → SlotExtractor → TOOL_REGISTRY[handler].invoke
   └─ 未命中 → LLMClient.complete_with_tools (tool_choice=auto, 1 次)
              → TOOL_REGISTRY[name].invoke
              （LLM 未配 → 返回候选 + ARK_API_KEY 配置引导）
```
```

> 章节编号若与 §3.3「LLM 接入」重叠，把原 §3.3 顺延为 §3.4，下面所有引用一并顺延即可（用 sed 风格手工调整）。

- [ ] **Step 2: CLAUDE.md 加一段提示**

打开 `CLAUDE.md`，在 `## 架构核心` 末尾追加：

```markdown
### V3 统一接口约束（自 2026-06）

`/api/v1/ask` 与 `python main.py ask` 走 `src/services/ask.py::AskService`，
**不要绕过它**直接调 `IntentDispatcher`（dispatcher 仅服务于其他 15 个底层 endpoint）。

新增意图的步骤：
1. `src/agent.py` 加方法
2. `config/intents.yaml` 加 intent + slots
3. `src/tools/` 加 `@tool` 模块
4. `src/tools/__init__.py:TOOL_REGISTRY` 加一行映射

`AskService` 自动经由 `TOOL_REGISTRY` 反射，**不要再写 if-else 分发**。
```

- [ ] **Step 3: Commit**

```bash
cd /mnt/d/AI/zhinengtest
git add PROJECT.md CLAUDE.md
git commit -m "docs: 同步 V3 统一对外接口（AskService）现状

PROJECT.md 加 §3.3；CLAUDE.md 加 V3 接口约束。"
```

---

## 收尾验收

- [ ] **全量测试一次**

Run: `cd /mnt/d/AI/zhinengtest && python -m pytest tests/ -v 2>&1 | tail -40`
Expected: 全绿

- [ ] **commit log 检查**

Run: `cd /mnt/d/AI/zhinengtest && git log --oneline feat/unified-ask-tools -15`
Expected: 12 条新 commits（task 1-10 + task 12，task 11 视情况）

---

## 自检（spec 覆盖 / 一致性）

| Spec 要求 | 任务 | ✓ |
|----------|------|---|
| A: 一个 ask 入口 | 7, 9, 10 | ✓ |
| B3: 关键词路由优先 + LLM 兜底 | 6, 7 | ✓ |
| C4: 三路 defects 加载 | 5 | ✓ |
| D1: 单步 tool-use | 3, 6 | ✓ |
| E3: 无 Key 降级 + 配 Key 引导 | 7（_run_llm_fallback） | ✓ |
| F1: langchain-core 显式依赖 | 1 | ✓ |
| TOOL_REGISTRY 唯一契约 | 7, 8 | ✓ |
| AskRequest/Response 扩字段 | 9 | ✓ |
| `LLMClient.complete_with_tools` | 3 | ✓ |
| 16 endpoint 不破 | 8（dispatcher 行为不变）, 9 | ✓ |
| Spec §11.1 等价性验收 | 11 | ✓ |
| 测试套件 | 2,3,4,5,6,7,9 全 TDD | ✓ |
