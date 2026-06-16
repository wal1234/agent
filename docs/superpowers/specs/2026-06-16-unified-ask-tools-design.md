# 统一对外接口（Ask + Tools）设计文档

**日期**：2026-06-16
**分支**：`feat/unified-ask-tools`
**状态**：设计已确认，待实现

---

## 1. 背景

仓库当前已有：

- `src/agent.py` — `DefectHunterAgent` 门面（10 个能力方法）
- `src/api/app.py` — 16 个 endpoint，含 `POST /api/v1/ask` 现存关键词路由实现
- `src/router/{intent_router,dispatcher,slots}.py` — 关键词路由 + Slot 抽取（`SlotExtractor` 已在 P0-2 落地，但 `dispatcher` 尚未引用）
- `src/tools/*.py` — 11 个 `@tool`（langchain-core）+ `_ctx.py` ContextVar 注入；`TOOL_REGISTRY` 已定义但 `dispatcher` 还在用 if-else 反射

**问题**：`tools/` 与 `router/dispatcher.py` 实质上是两套并行实现。`AskRequest/AskResponse` 也只覆盖了关键词路由的输出。Tool-use 路径（让 LLM 自主选 tool）尚未接通。

**目标**：把 `/api/v1/ask` 升级为唯一统一入口，关键词路由优先 + LLM tool-use 兜底；CLI 同步加 `python main.py ask` 子命令；底层 16 endpoint 不动。

---

## 2. 决策清单

| # | 决策 | 选择 |
|---|------|------|
| Q1 | 统一封装形态 | **A** — 一个自然语言 `ask(query)` 入口；底层 16 endpoint 保留 |
| Q2 | 路由机制 | **B3** — 关键词路由优先（零 LLM 成本快路径）；候选/歧义/未命中时回退 LLM tool-use |
| Q3 | 数据来源 | **C4** — 三轨：`defects` 内联 > `file_path` 服务端文件 > 知识库回退；不引入 session 状态 |
| Q4 | LLM 回退形态 | **D1** — 单步 tool-use（LLM 1 次 tool_call 即终结），不做 ReAct |
| Q5 | 无 LLM Key 降级 | **E3** — 返回候选清单 + 一行配 Key 引导 |
| Q6 | Tool 装饰器 | **F1** — 显式承认 `langchain-core>=0.3` 依赖，写进 `requirements.txt` |

---

## 3. 总体架构

```
       CLI: python main.py ask "..."
       HTTP: POST /api/v1/ask
                    │
                    ▼
       ┌─────────────────────────────┐
       │  AskService（新）            │  ← 统一收口
       │  (src/services/ask.py)      │
       └─────────────────────────────┘
            │           │           │
            ▼           ▼           ▼
       defect 加载   关键词路由    LLM 兜底
       (3 路优先级) (现有 router) (新写, ~80 行)
            │           │           │
            └───────────┴───────────┘
                        │
                        ▼
            ┌──────────────────────┐
            │  TOOL_REGISTRY       │  ← 唯一调用契约
            │  (langchain BaseTool)│
            └──────────────────────┘
                        │
                        ▼  ToolCtx (agent + defects) via ContextVar
            ┌──────────────────────┐
            │  DefectHunterAgent   │  ← 不变，11 个 tool 透传到这里
            └──────────────────────┘
```

**核心约束**：
- **`TOOL_REGISTRY` 是唯一调用契约**——关键词路由命中后不再走反射 if-else（替换 `dispatcher._invoke` 里 35 行 if-else），改为 `TOOL_REGISTRY[handler].invoke(slot_args)`。
- **LLM 兜底单步终结**——不做 ReAct，LLM 看 11 个 tool 描述 + 用户原话，返回 1 个 tool_call，harness 调它，结果直接是 Markdown。
- **数据加载在 AskService 入口处一次性完成**——下游 router/dispatcher/tool 只看到 `List[Defect]`。

---

## 4. 模块边界

### 4.1 新增模块

| 路径 | 职责 | 行数估算 |
|------|------|---------|
| `src/services/__init__.py` | 包标识 | < 5 |
| `src/services/ask.py` | `AskService`：一站式装配 router + dispatcher + LLM fallback；对外只暴露 `ask(question, ...) → AskResult` | ~150 |
| `src/services/_loader.py` | `resolve_defects(defects, file_path, fallback_kb) → List[Defect]`，三路优先级 | ~50 |
| `src/services/_llm_fallback.py` | 单步 tool-use：把 11 个 tool 序列化成 OpenAI tool spec → 1 次 LLM 调用 → 调对应 tool → 返回 Markdown | ~80 |

### 4.2 改造模块

| 路径 | 改造点 |
|------|--------|
| `src/router/dispatcher.py` | ① `_invoke` 改为通过 `TOOL_REGISTRY[handler].invoke(slot_args)`，干掉现有 35 行 if-else；② 接入 `SlotExtractor`（替换内置 `_extract_defect_id` 正则），undoing 第 6 行注释 "故意不引入 Slot 抽取" 的留空。保留 `DispatchResult` 数据结构与 needs 守卫，对外 API 不破。 |
| `src/api/app.py` | `/api/v1/ask` handler 重写为薄包装：调 `AskService.ask(...)` 即可。schema 扩展三个新字段（见 4.3） |
| `src/api/schemas.py` | `AskRequest` 加 `file_path`、`use_kb_fallback`；`AskResponse` 加 `tool_called`（LLM 路径用） |
| `main.py` | 加 `ask` 子命令：`python main.py ask "..." [--file taizhang.json] [--period ...] [--raw-log ...]` |
| `src/tools/_ctx.py` | 不变 |
| `src/tools/__init__.py` | 不变（`TOOL_REGISTRY` 已就绪） |
| `requirements.txt` | 加 `langchain-core>=0.3` |

### 4.3 API 契约

**`AskRequest`** 扩展：

```python
class AskRequest(BaseModel):
    question: str
    # 数据来源（C4：三路优先级 内联 > file_path > 知识库回退）
    taizhang: Optional[TaiZhangIn] = None        # 已有，最高优先
    file_path: Optional[str] = None              # 新增，服务端相对路径
    use_kb_fallback: bool = True                 # 新增，前两个都没有时是否回退知识库
    # 显式 slot（保持向后兼容）
    period: Optional[str] = ""
    raw_log: Optional[str] = ""
    defect_id: Optional[str] = ""                # 新增（原本由正则从 question 抽，现 Slot 抽取也覆盖）
```

**`AskResponse`** 扩展：

```python
class AskResponse(BaseModel):
    status: str          # decided / candidates / missing / no_match / decided_by_llm
    intent: Optional[str]
    intent_name: Optional[str]
    handler: Optional[str]
    score: Optional[float]
    report_md: Optional[str]
    top: List[IntentScoreOut] = []
    reason: Optional[str]
    hint: Optional[str]
    # 新增
    tool_called: Optional[str] = None     # LLM 路径的 tool 名
    route_path: str = "keyword"           # "keyword" / "llm" / "fallback_no_key"
    defects_source: Optional[str] = None  # "inline" / "file_path" / "kb_fallback" / "none"
```

新增 status `decided_by_llm` 表示走了 LLM 兜底分支。

---

## 5. AskService 主流程

```
def ask(question, defects=None, file_path=None, use_kb_fallback=True,
        period="", raw_log="", defect_id="") -> AskResult:

    # ─ 1. 数据加载（C4 三路优先级）─
    resolved_defects, source = resolve_defects(defects, file_path,
                                               use_kb_fallback, agent.kb_path)

    # ─ 2. 关键词路由（B3 快路径）─
    decision = router.route(question)
    if decision.decided:
        slots = slot_extractor.extract(decision.decided.intent_id, question,
                                       period=period, raw_log=raw_log,
                                       defect_id=defect_id)
        miss = guard_needs(intent.needs, resolved_defects, slots)
        if miss:
            return AskResult(status="missing", hint=miss, ...)
        # 反射 → TOOL_REGISTRY 调用（不再走 if-else）
        with set_ctx(ToolCtx(agent=agent, defects=resolved_defects)):
            md = TOOL_REGISTRY[intent.handler].invoke(_slot_to_args(slots))
        return AskResult(status="decided", report_md=md,
                         route_path="keyword", ...)

    # ─ 3. 候选/歧义/未命中 → LLM 兜底（B3 + D1）─
    if not llm.is_configured():
        # E3：无 Key 时返回候选 + 一行引导
        return AskResult(status="candidates", top=decision.top,
                         hint="未命中。配置 ARK_API_KEY 后可启用自然语言兜底。",
                         route_path="fallback_no_key")

    with set_ctx(ToolCtx(agent=agent, defects=resolved_defects)):
        tool_name, tool_args = llm_pick_tool(question, TOOL_REGISTRY, llm)
        if not tool_name:  # LLM 也认怂
            return AskResult(status="no_match",
                             hint="LLM 未能从工具集中选定，请换一句更具体的话。",
                             route_path="llm")
        md = TOOL_REGISTRY[tool_name].invoke(tool_args)
        return AskResult(status="decided_by_llm", report_md=md,
                         tool_called=tool_name, route_path="llm")
```

### 5.1 LLM tool-use 单步实现（D1）

`_llm_fallback.py::llm_pick_tool` 关键点：

1. 把 `TOOL_REGISTRY` 转成 OpenAI 格式 tool spec（`langchain_core.utils.function_calling.convert_to_openai_tool` 现成可用）。
2. 走 `LLMClient.complete()` 的 chat completion，传 `tools=[...]` + `tool_choice="auto"`。
3. 解析响应：
   - 有 `tool_calls` → 取第一个，校验 `name in TOOL_REGISTRY`，返回 `(name, args)`
   - 无 `tool_calls`（LLM 直接说话） → 返回 `(None, {})`
4. **不再回灌 LLM**，不做第二轮（这是 D1 的核心约束）。

`LLMClient` 当前 `complete()` 不支持 tools 参数，需要在 `src/utils/llm_client.py` 新增 `complete_with_tools(messages, tools)` 方法（火山方舟兼容 OpenAI 协议，原生支持 tool_choice）。**这是本次改造唯一动到 utils/ 的地方。**

### 5.2 三路 defects 加载（C4）

```python
def resolve_defects(inline, file_path, use_kb_fallback, kb_path):
    if inline:
        return inline, "inline"
    if file_path:
        return load_taizhang_json(file_path), "file_path"
    if use_kb_fallback and Path(kb_path).exists():
        return load_kb_jsonl(kb_path), "kb_fallback"
    return [], "none"
```

`load_taizhang_json` / `load_kb_jsonl` 复用 `src/loaders.py` 已有函数。

---

## 6. CLI 入口

`main.py` 加：

```bash
python main.py ask "BUG-007 是谁的锅" --file data/samples/your-taizhang.json
python main.py ask "做个数据质量分析"  --file data/samples/your-taizhang.json
python main.py ask "知识库画像"          # 走 kb fallback，不需要 file
python main.py ask "本周趋势如何" --file xxx.json --period "2025-01 ~ 2025-12"
```

实现：调 `AskService.ask(...)` 后把 `report_md` 打印到 stdout；非 `decided/decided_by_llm` 状态把 `top + hint` 打印为指引。

---

## 7. 错误处理

| 情景 | 行为 |
|------|------|
| LLM 调用失败（网络/超时/限流） | catch 后返回 `status="missing"`, `hint="LLM 兜底失败：…"`, `route_path="llm"` |
| Tool 调用内部抛错 | catch 后返回 `status="missing"`, `hint=f"执行 {tool_name} 失败：{e}"` |
| `file_path` 不存在 / 解析失败 | 返回 `status="missing"`, `hint="台账文件无法读取：…"` |
| 知识库 JSONL 损坏 | 单行容错，整体不阻塞；warning 日志 |
| LLM 选了不存在的 tool 名 | 视为 `tool_calls` 无效，走"no_match" 分支 |

---

## 8. 测试策略

新增 `tests/test_ask_service.py`：

| 测试用例 | 校验点 |
|---------|--------|
| `test_keyword_decided_path` | "数据质量分析" → `route_path=keyword`, `handler=quality` |
| `test_keyword_missing_defects` | 命中 quality 但无台账 → `status=missing` |
| `test_llm_fallback_with_key` | mock `complete_with_tools` 返回 `cluster` tool_call → `route_path=llm`, `tool_called=cluster` |
| `test_llm_fallback_no_key` | LLM 未配置 → `status=candidates`, `route_path=fallback_no_key` |
| `test_resolve_defects_priority` | 三路优先级 inline > file > kb 各 1 条 |
| `test_kb_fallback_when_no_data` | "知识库画像" 不传任何数据 → 走 kb_fallback 成功 |
| `test_dispatch_uses_tool_registry` | mock 一个 tool 抛错，校验 `dispatcher` 走的是 TOOL_REGISTRY 而非 if-else |

现有 `tests/test_tools.py`、`test_intent_router.py`、`test_dispatcher.py` 保持兼容（dispatch 改动需保 API 不破）。

---

## 9. 范围之外（明确不做）

- ❌ 多轮 ReAct（Q4 已确认）
- ❌ Session 状态 / 持久化（Q3 已确认，Postgres 是 M7+）
- ❌ 删除 `IntentDispatcher`（保留给底层 16 endpoint 复用）
- ❌ 目录搬迁（`agents/` `graphs/` `storage/` 不动；那是另一个 spec 的事）
- ❌ 把 `tools/_ctx.py` 改成多 tenant / 异步上下文
- ❌ 新增任何 LangChain 重型依赖（仅 `langchain-core`）

---

## 10. 文件改动清单

```
新增：
  src/services/__init__.py
  src/services/ask.py
  src/services/_loader.py
  src/services/_llm_fallback.py
  tests/test_ask_service.py

改造：
  src/router/dispatcher.py          # _invoke 改用 TOOL_REGISTRY
  src/api/app.py                     # /ask 改调 AskService
  src/api/schemas.py                 # AskRequest/Response 扩字段
  src/utils/llm_client.py            # 加 complete_with_tools
  main.py                            # 加 ask 子命令
  requirements.txt                   # 加 langchain-core>=0.3

不动：
  src/tools/*                        # 已就绪
  src/agent.py                       # 不变
  src/analyzers/*                    # 不变
  src/router/{intent_router,slots}.py
  其它 15 个 endpoint
```

---

## 11. 验收标准

1. `python main.py ask "做数据质量分析" --file taizhang.json` 输出与 `python main.py quality --file taizhang.json` **逐字一致**。
2. `POST /api/v1/ask` 传 `{question:"BUG-007 是谁的锅", taizhang:{...}}`，返回 `status=decided`, `handler=responsibility`, `defects_source=inline`。
3. 不传任何台账，`question="知识库画像"` → 走 kb_fallback 成功（前提：知识库非空）。
4. LLM 未配 Key + 关键词未命中 → 返回 `status=candidates`, `route_path=fallback_no_key`。
5. `pytest tests/` 全绿（含新增 7 个测试）。
6. `IntentDispatcher.dispatch()` 行为对**外**不变（保 16 endpoint 兼容）。
