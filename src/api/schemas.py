"""API Pydantic Schema"""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

PriorityLiteral = Literal["P0", "P1", "P2", "P3",
                            "HIGH", "MEDIUM", "LOW", "UNKNOWN"]
DefectTypeLiteral = Literal["CODE_ISSUE", "DESIGN_ISSUE",
                              "REQUIREMENT_ISSUE", "UNKNOWN"]


# ============================================================
# 请求模型
# ============================================================
class DefectIn(BaseModel):
    """单条缺陷输入（与 Defect 模型字段对齐）"""
    id: str
    defect_name: Optional[str] = None
    occurrence_time: Optional[str] = None
    task_id: Optional[str] = None
    module: str = "UNKNOWN"
    has_loss: Optional[bool] = None
    defect_type: DefectTypeLiteral = "UNKNOWN"
    problem_type: Optional[str] = None
    discovery_channel: Optional[str] = None
    priority: PriorityLiteral = "UNKNOWN"
    root_cause: Optional[str] = None
    fix_method: Optional[str] = None
    fix_status: Optional[str] = None
    fixer: Optional[str] = None
    tester: Optional[str] = None
    planned_release_time: Optional[str] = None
    scope: Optional[str] = None
    issue_owner: Optional[str] = None
    responsibility_ratio: Optional[str] = None
    dev_owner: Optional[str] = None
    test_owner: Optional[str] = None
    responsibility: Optional[str] = None
    story_id: Optional[str] = None
    story_name: Optional[str] = None
    story_release_time: Optional[str] = None
    test_cause_analysis: Optional[str] = None
    is_automated: Optional[bool] = None
    automation_analysis: Optional[str] = None
    source: Optional[str] = None
    original_index: Optional[int] = None

    class Config:
        extra = "allow"   # 允许额外字段，避免破坏前向兼容


class TaiZhangIn(BaseModel):
    """台账完整输入"""
    metadata: Optional[Dict[str, Any]] = None
    defects: List[DefectIn] = Field(default_factory=list)


class AnalyzeRequest(BaseModel):
    """统一分析请求"""
    period: Optional[str] = ""
    governance_pattern: Optional[str] = None
    taizhang: TaiZhangIn


class TrendRequest(BaseModel):
    period: Optional[str] = ""
    taizhang: TaiZhangIn


class GovernanceRequest(BaseModel):
    pattern: Optional[str] = None
    taizhang: TaiZhangIn


class RCAFromTaiZhangRequest(BaseModel):
    defect_id: str
    raw_log: Optional[str] = ""
    taizhang: TaiZhangIn


class RCAFromLogRequest(BaseModel):
    raw_log: str


# ============================================================
# P2 请求模型
# ============================================================
class ResponsibilitySingleRequest(BaseModel):
    """单条责任界定（指定缺陷 ID）"""
    defect_id: str
    context: Optional[str] = ""
    taizhang: TaiZhangIn


class ResponsibilityBatchRequest(BaseModel):
    """批量责任画像"""
    taizhang: TaiZhangIn


class KBImportRequest(BaseModel):
    """批量入库"""
    taizhang: TaiZhangIn


class KBCrossCheckRequest(BaseModel):
    """批量交叉查重"""
    taizhang: TaiZhangIn


# ============================================================
# 响应模型
# ============================================================
class MarkdownReport(BaseModel):
    """Markdown 报告响应"""
    report_md: str = Field(..., description="Markdown 格式报告")


class QualityResponse(BaseModel):
    summary: Dict[str, Any]
    issues: List[Dict[str, Any]]
    report_md: str


class AnalysisSummary(BaseModel):
    total_defects: int
    valid_defects: int
    completeness: float
    pollution_count: int


class FullAnalysisResponse(BaseModel):
    """一键分析的完整响应"""
    summary: AnalysisSummary
    reports: Dict[str, str]   # quality / cluster / trend / governance
    issues: List[Dict[str, Any]]


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "defect-hunter"
    version: str = "1.0.0"
    llm_configured: bool
    llm_provider: str = ""
    llm_model: str = ""


# ============================================================
# P2 响应模型
# ============================================================
class KBImportResponse(BaseModel):
    imported: int
    skipped_invalid: int
    skipped_duplicate: int
    total: int
    kb_size_after: int


class KBCrossCheckSummary(BaseModel):
    total: int
    new: int
    similar: int
    regression: int
    kb_size: int


class KBCrossCheckItem(BaseModel):
    defect_id: str
    defect_name: str
    module: str
    judgement: str
    top_score: float
    matches: List[Dict[str, Any]]


class KBCrossCheckResponse(BaseModel):
    summary: KBCrossCheckSummary
    items: List[KBCrossCheckItem]


# ============================================================
# 统一收口入口 /api/v1/ask
# ============================================================
class AskRequest(BaseModel):
    """统一智能问答入口（V3）

    数据来源三路优先级：taizhang > file_path > 知识库回退。
    """
    question: str = Field(..., description="自然语言问题，如 'BUG-007 是谁的锅'")
    taizhang: Optional[TaiZhangIn] = Field(None, description="台账数据（最高优先）")
    file_path: Optional[str] = Field("", description="服务端可读的台账 JSON 路径")
    use_kb_fallback: bool = Field(True, description="前两个都没有时是否回退知识库")
    period: Optional[str] = Field("", description="趋势分析周期")
    raw_log: Optional[str] = Field("", description="错误日志（rca 用）")
    defect_id: Optional[str] = Field("", description="缺陷 ID（responsibility/dedup/rca 用）")


class IntentScoreOut(BaseModel):
    intent: str
    name: str
    score: float
    strong_hits: List[str] = []
    weak_hits: List[str] = []


class AskResponse(BaseModel):
    """统一应答（V3）

    status:
      - decided          关键词路由命中并执行成功
      - decided_by_llm   LLM 兜底命中并执行成功（V3 新增）
      - candidates       关键词路由有候选/歧义
      - missing          意图正确但缺前置上下文
      - no_match         完全无法识别
    """
    status: str = Field(..., description="decided / decided_by_llm / candidates / missing / no_match")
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
    route_path: str = "keyword"
    defects_source: Optional[str] = None
