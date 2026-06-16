# 统一对外接口 + Tool 化改造（V3）

> 日期：2026-06-16
> 关联：`docs/意图矩阵路由设计.md`（V1.1 路线图执行版）、`CLAUDE.md`、`PROJECT.md`
> 状态：草案 → 待执行

---

## 1. 背景

V2 服务化已落地 16 个 endpoint + IntentDispatcher（`src/router/dispatcher.py`）。本期目标：

1. **对外只保留单一入口** `POST /api/v1/ask`；前端/调用方一律走它，不再直接调 `/quality` `/cluster` 等子接口。
2. **能力 Tool 化**：把 `src/agent.py:DefectHunterAgent` 的 7 大方法重新封装为 `@tool` 装饰函数，沉淀到 `src/tools/`。
3. **多轮对话**：候选模式（路由阈值不达 / 歧义）下用户能用 `clarify_choice=1` 续接上一轮，服务端用 LangGraph MemorySaver 维护 session。
4. **补齐 §10 路线图剩余 4 步**：yaml 歧义修复、SlotExtractor、观测埋点、LLM 兜底裁决。

原 16 endpoint 删除 13 个，仅保留 `/health` `/info` `/api/v1/ask`。

## 2. 边界与决策

| 决策点 | 选择 | 理由 |
|---|---|---|
| 决策者 | **IntentRouter**（不是 LangChain Agent） | 与设计文档 §1.1 对齐：零 LLM 成本、毫秒级、可单测 |
| LangChain 角色 | 仅用 `langchain_core.tools.@tool` 装饰器 + `BaseTool.invoke` + `args_schema` 校验 | 不跑 ReAct/Function Calling 循环 |
| LLM 兜底 | 仅在候选模式且 `len(top) ≤ 3` 时调，从小集合二选一（§9.3） | 错误面积可控；无 Key 时降级到候选菜单 |
| Session 存储 | LangGraph `MemorySaver`（进程内） | 用户已确认；进程重启丢 session 可接受 |
| Session 存什么 | 仅 `pending_candidates` + `last_taizhang_hash`，不存对话历史 | YAGNI——这是工具调度系统，不是聊天机器人 |
| Python 版本 | **3.10+**（运行机已具备 `python3.12`） | langgraph 强依赖 |

## 3. 目录结构（改造后）

```
src/
├── api/app.py                  ← 大幅瘦身：3 endpoint
├── agent.py                    ← 保留为内部装配类（tool 内部仍调它的 7 大方法）
├── analyzers/                  ← 不动
├── tools/                      ← ⭐ 新建
│   ├── __init__.py             ← TOOL_REGISTRY: dict[str, BaseTool]
│   ├── _ctx.py                 ← ContextVar：注入 agent + defects
│   ├── quality.py
│   ├── cluster.py
│   ├── trend.py
│   ├── rca.py
│   ├── governance.py
│   ├── responsibility.py       ← 含 single + batch 两个 tool
│   ├── dedup.py
│   ├── kb.py                   ← profile / cross_check / historical 三个 tool
│   └── full_analyze.py
├── storage/                    ← ⭐ 新建
│   └── memory/
│       ├── __init__.py
│       └── checkpointer.py     ← MemorySaver 包装：read/write session
├── router/
│   ├── intent_router.py        ← 不动
│   ├── slots.py                ← ⭐ 新建：SlotExtractor 从 yaml 抽 defect_id/period/raw_log/pattern_id
│   └── dispatcher.py           ← 改造：_invoke 大 if-else 改 TOOL_REGISTRY[h].invoke()
└── utils/                      ← 不动
```

## 4. /api/v1/ask 协议

### 请求

```json
{
  "question": "BUG-007 是谁的锅",
  "session_id": "u-123-abc",
  "taizhang": {"defects": [...]},
  "period": "",
  "raw_log": "",
  "defect_id": "",
  "clarify_choice": null
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `question` | 是 | 自然语言问题 |
| `session_id` | 否 | 缺则后端生成 UUID 并回传 |
| `taizhang` | 否 | 台账数据；命中 `needs:[defects]` 类意图时必填 |
| `period` | 否 | trend 周期，如 `2025-01 ~ 2025-12` |
| `raw_log` | 否 | rca 错误日志 |
| `defect_id` | 否 | 显式缺陷 ID；缺则从 question 抽 |
| `clarify_choice` | 否 | 候选模式续接：`"1"` / `"2"` / `"3"` 或 `intent_id` |

### 响应

```json
{
  "session_id": "u-123-abc",
  "status": "decided",
  "intent": "responsibility",
  "intent_name": "单条责任界定",
  "handler": "responsibility",
  "score": 3.0,
  "report_md": "...",
  "top": [...],
  "reason": "命中 [responsibility] 得分 3.0",
  "hint": null
}
```

`status` 四态：`decided` / `candidates` / `missing` / `no_match`，与 V2 一致。

### 候选模式续接流程

```
轮 1：question="做查重" → status=candidates, top=[dedup, kb_cross_check]
       后端 session.put(sid, {"pending_candidates": [...], "ts": ...})

轮 2：question="选 dedup" + session_id + clarify_choice="1"
       后端 dispatcher 优先解析 clarify_choice
       从 session 读 pending_candidates → 取第 1 个 → 直接执行
       清空 session.pending_candidates
```

## 5. Tool 形态

`@tool` 装饰函数 + Pydantic args_schema + ContextVar 注入"流转上下文"：

```python
# src/tools/_ctx.py
from contextvars import ContextVar
from dataclasses import dataclass
from typing import List

@dataclass
class ToolCtx:
    agent: object              # DefectHunterAgent
    defects: List[object]      # List[Defect]

_current_ctx: ContextVar[ToolCtx] = ContextVar("tool_ctx")

def get_ctx() -> ToolCtx:
    try:
        return _current_ctx.get()
    except LookupError:
        raise RuntimeError("tool 必须在 ctx_set() with 块内调用")

def set_ctx(ctx: ToolCtx):
    return _current_ctx.set(ctx)

def reset_ctx(token):
    _current_ctx.reset(token)
```

```python
# src/tools/responsibility.py
from langchain_core.tools import tool
from pydantic import BaseModel, Field
from ._ctx import get_ctx

class ResponsibilityArgs(BaseModel):
    defect_id: str = Field(..., description="目标缺陷 ID，如 BUG-007")
    context: str = Field("", description="额外上下文，可选")

@tool("responsibility", args_schema=ResponsibilityArgs)
def responsibility_tool(defect_id: str, context: str = "") -> str:
    """单条责任界定。"""
    ctx = get_ctx()
    target = next((d for d in ctx.defects if d.id == defect_id), None)
    if target is None:
        raise ValueError(f"未找到缺陷 {defect_id}")
    return ctx.agent.responsibility(target, context=context)
```

```python
# src/tools/__init__.py
from .quality import quality_tool
from .cluster import cluster_tool
# ... 其他

TOOL_REGISTRY = {
    "quality":               quality_tool,
    "cluster":               cluster_tool,
    "trend":                 trend_tool,
    "rca":                   rca_tool,
    "governance":            governance_tool,
    "responsibility":        responsibility_tool,
    "responsibility_batch":  responsibility_batch_tool,
    "dedup":                 dedup_tool,
    "kb_profile":            kb_profile_tool,
    "kb_cross_check_report": kb_cross_check_tool,
    "kb_historical_patterns":kb_historical_tool,
    "analyze":               full_analyze_tool,
}
```

## 6. SlotExtractor

把现 `dispatcher.py` 内联的 `_BUG_ID_RE` 抽到独立模块，规则写进 yaml：

```yaml
# config/intents.yaml 追加
- id: rca
  ...
  slots:
    defect_id:
      regex: '([A-Z]+[A-Z0-9_-]*\d{2,})'
    raw_log:
      hint: 多行或含 Exception/Traceback 视为日志

- id: trend
  ...
  slots:
    period:
      regex: '(\d{4}-\d{2})\s*[~～-]\s*(\d{4}-\d{2})'
      template: "{0} ~ {1}"
```

```python
# src/router/slots.py
@dataclass
class ExtractedSlots:
    raw: dict           # {slot_name: value}
    missing: list = []
    notes: str = ""

class SlotExtractor:
    @classmethod
    def from_yaml(cls, path) -> "SlotExtractor": ...
    def extract(self, intent_id: str, question: str, **explicit) -> ExtractedSlots: ...
```

显式参数（API 传的 `defect_id` `period` `raw_log`）优先级 > 抽取结果。

## 7. Dispatcher 流程

```
question + session_id + ctx + clarify_choice
      │
      ▼
[A] clarify_choice 非空？
      │       是 → 从 session 读 pending_candidates → 取对应 intent → 跳 [D]
      ▼ 否
[B] IntentRouter.route(question)
      ├─ no_match    → 返回
      ├─ candidates  → 写 session.pending_candidates → 若 LLM 可用走 §9.3 兜底；否则返回候选
      └─ decided     → 跳 [C]
      ▼
[C] SlotExtractor.extract(intent, question, **explicit)
      │
[D] NeedsGuard.check(intent, ctx, slots)
      ├─ missing → 返回
      └─ pass    →
      ▼
[E] tool = TOOL_REGISTRY[intent.handler]
    with set_ctx(ToolCtx(agent, defects)):
        report = tool.invoke({"defect_id": ..., "period": ..., ...})
      │
      ▼
[F] 写埋点 data/logs/intent_history.jsonl（§8）→ 返回 DispatchResult
```

## 8. Session（MemorySaver）

```python
# src/storage/memory/checkpointer.py
from langgraph.checkpoint.memory import MemorySaver

class SessionStore:
    def __init__(self):
        self._mem = {}                 # session_id -> dict（langgraph MemorySaver 是 graph state 用，session metadata 自管）

    def get(self, sid: str) -> dict: ...
    def put(self, sid: str, payload: dict) -> None: ...
    def clear_pending(self, sid: str) -> None: ...
```

实际上候选续接只需要存一个小 dict，不必启用 MemorySaver 的 graph checkpoint 全套机制。先用进程内 dict + TTL（300s）实现，再把 MemorySaver 留给 V3+ 真正的多轮 graph。**实施时若发现 dict 已经够用，langgraph 仅作为依赖入项不真正调用，可接受。**

## 9. 删除清单

### Endpoint（删 13 留 3）

删：`/quality` `/cluster` `/trend` `/rca` `/rca/log` `/governance` `/responsibility` `/responsibility/batch` `/dedup` `/kb/import` `/kb/profile` `/kb/cross-check` `/kb/historical-patterns` `/analyze`

留：`/health` `/info` `/api/v1/ask`

### CLI 子命令（删 8+ 留 2）

删：`quality` `cluster` `trend` `analyze` `rca` `governance` `responsibility` `dedup` `kb import/profile/cross-check/historical-patterns`

留：`serve` `ask`

### Tests

`tests/test_api.py` 重写：删 sub-endpoint 用例，加 `/api/v1/ask` 各种场景（decided / candidates / missing / no_match / 续接）。

## 10. 优先级与执行顺序

| # | 任务 | 估时 | 依赖 |
|---|---|---|---|
| **P0-1** | yaml `dedup` vs `kb_cross_check` 歧义修复 + 回归用例 | 30 min | — |
| **P0-2** | `src/router/slots.py` SlotExtractor + yaml slots 段 + 单测 | 2 h | — |
| **P0-3** | `src/tools/`：12 @tool + ContextVar + TOOL_REGISTRY | 1 d | langchain-core |
| **P0-4** | `dispatcher.py` 改造为 `TOOL_REGISTRY[h].invoke()` | 2 h | P0-2、P0-3 |
| **P1-5** | `src/storage/memory/checkpointer.py` SessionStore | 2 h | — |
| **P1-6** | `/api/v1/ask` 加 `session_id` + `clarify_choice` 续接 | 2 h | P1-5、P0-4 |
| **P1-7** | 物理删 13 endpoint + 8 CLI 子命令 + 重写 tests | 4 h | P1-6 |
| **P2-8** | §9.3 LLM 兜底裁决（候选模式 fallback） | 2 h | P0-4 |
| **P2-9** | §8 观测埋点 `data/logs/intent_history.jsonl` | 1 h | P0-4 |
| **P2-10** | `requirements.txt` + Python 版本声明 | 30 min | — |

每个 P0 步骤完成后跑 `pytest -q`，全绿才进入下一步。

## 11. 风险与回退

| 风险 | 概率 | 影响 | 应对 |
|---|---|---|---|
| langchain-core/langgraph 与现 pydantic 2.7 冲突 | 中 | 阻塞 P0-3 | 先在虚拟环境跑 `pip install` 验证；冲突则 pin 版本 |
| 删 sub-endpoint 后被外部消费方破坏 | 低 | 集成方 4xx | 已确认对外只走 ask，删除是用户决策 |
| MemorySaver 进程重启丢 session | 已知 | 候选续接需重答 | 文档提示；后续可换 SqliteSaver |
| LLM 兜底返回非候选 ID（注入风险） | 低 | 路由错 | `assert intent_id in {t.intent_id for t in top}` |

## 12. 验收

P0 全部做完时，下面这条命令必须 0 改动跑通：

```bash
python main.py ask "BUG-007 是谁的锅，看根因" --file data/knowledge_base/defects.jsonl
```

P1 全部做完时：

```bash
# 轮 1
curl -X POST localhost:8000/api/v1/ask -d '{"question":"做查重", "taizhang":{...}}'
# → status=candidates, session_id=sid, top=[dedup, kb_cross_check]

# 轮 2
curl -X POST localhost:8000/api/v1/ask -d '{"question":"选 1", "session_id":"sid", "clarify_choice":"1", "taizhang":{...}}'
# → status=decided, intent=dedup
```

`pytest -q` 全绿（含新增 SlotExtractor、tool registry、session、ask 多轮的单测）。
