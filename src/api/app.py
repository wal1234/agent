"""FastAPI 路由层 — V2 服务化 16 endpoints"""

from __future__ import annotations

import logging
import os
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.security import APIKeyHeader

from ..agent import DefectHunterAgent
from ..router import IntentDispatcher
from .converters import taizhang_to_defects
from .schemas import (
    AnalyzeRequest,
    AskRequest,
    AskResponse,
    FullAnalysisResponse,
    GovernanceRequest,
    HealthResponse,
    KBCrossCheckRequest,
    KBCrossCheckResponse,
    KBImportRequest,
    KBImportResponse,
    MarkdownReport,
    QualityResponse,
    RCAFromLogRequest,
    RCAFromTaiZhangRequest,
    ResponsibilityBatchRequest,
    ResponsibilitySingleRequest,
    TaiZhangIn,
    TrendRequest,
)

logger = logging.getLogger("defect_hunter.api")


# ============================================================
# 认证
# ============================================================
API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
ALLOWED_API_KEYS = (
    set(filter(None, os.environ.get("ALLOWED_API_KEYS", "").split(",")))
)


async def get_api_key(api_key: str = Depends(API_KEY_HEADER)):
    # 未配置 ALLOWED_API_KEYS 时为开发模式，跳过认证
    if not ALLOWED_API_KEYS:
        return api_key
    if api_key not in ALLOWED_API_KEYS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API Key",
        )
    return api_key


# ============================================================
# 应用工厂
# ============================================================
def create_app(agent: Optional[DefectHunterAgent] = None) -> FastAPI:
    """通过工厂函数构造，避免模块级副作用并方便测试注入"""
    app = FastAPI(
        title="DefectHunter API",
        description="生产缺陷神探 - 智能缺陷分析平台",
        version="1.0.0",
    )

    # agent 实例随 app 生命周期管理
    app.state.agent = agent or DefectHunterAgent()
    app.state.dispatcher = IntentDispatcher.build(agent=app.state.agent)

    def _agent() -> DefectHunterAgent:
        return app.state.agent

    def _dispatcher() -> IntentDispatcher:
        return app.state.dispatcher

    # ------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------
    @app.get("/health", response_model=HealthResponse, tags=["基础"])
    async def health_check():
        """健康检查（不需要认证）"""
        a = _agent()
        return HealthResponse(
            status="ok",
            llm_configured=bool(a.llm.api_key),
            llm_provider=a.llm.provider,
            llm_model=a.llm.model,
        )

    @app.get("/info", tags=["基础"], dependencies=[Depends(get_api_key)])
    async def get_api_info():
        """API 元信息"""
        a = _agent()
        return {
            "llm_configured": bool(a.llm.api_key),
            "analyzers_count": len(a.analyzers),
            "llm_status": a.llm.get_status(),
        }

    # ------------------------------------------------------------
    # P0：quality / cluster / trend
    # ------------------------------------------------------------
    @app.post("/quality", response_model=QualityResponse,
                tags=["P0"], dependencies=[Depends(get_api_key)])
    async def quality(taizhang: TaiZhangIn):
        defects = taizhang_to_defects(taizhang)
        result = _agent().quality(defects)
        return QualityResponse(**result)

    @app.post("/cluster", response_model=MarkdownReport,
                tags=["P0"], dependencies=[Depends(get_api_key)])
    async def cluster(taizhang: TaiZhangIn):
        defects = taizhang_to_defects(taizhang)
        return MarkdownReport(report_md=_agent().cluster(defects))

    @app.post("/trend", response_model=MarkdownReport,
                tags=["P0"], dependencies=[Depends(get_api_key)])
    async def trend(req: TrendRequest):
        defects = taizhang_to_defects(req.taizhang)
        return MarkdownReport(report_md=_agent().trend(defects, period=req.period or ""))

    # ------------------------------------------------------------
    # P1：rca / governance
    # ------------------------------------------------------------
    @app.post("/rca/log", response_model=MarkdownReport,
                tags=["P1"], dependencies=[Depends(get_api_key)])
    async def rca_from_log(req: RCAFromLogRequest):
        return MarkdownReport(report_md=_agent().rca(raw_log=req.raw_log))

    @app.post("/rca", response_model=MarkdownReport,
                tags=["P1"], dependencies=[Depends(get_api_key)])
    async def rca_from_taizhang(req: RCAFromTaiZhangRequest):
        defects = taizhang_to_defects(req.taizhang)
        defect = next((d for d in defects if d.id == req.defect_id), None)
        if defect is None:
            raise HTTPException(404, f"未找到缺陷 {req.defect_id}")
        return MarkdownReport(
            report_md=_agent().rca(defect=defect, raw_log=req.raw_log or "")
        )

    @app.post("/governance", response_model=MarkdownReport,
                tags=["P1"], dependencies=[Depends(get_api_key)])
    async def governance(req: GovernanceRequest):
        defects = taizhang_to_defects(req.taizhang)
        return MarkdownReport(
            report_md=_agent().governance(defects, pattern_id=req.pattern)
        )

    # ------------------------------------------------------------
    # P2：responsibility / dedup
    # ------------------------------------------------------------
    @app.post("/responsibility", response_model=MarkdownReport,
                tags=["P2"], dependencies=[Depends(get_api_key)])
    async def responsibility(req: ResponsibilitySingleRequest):
        defects = taizhang_to_defects(req.taizhang)
        defect = next((d for d in defects if d.id == req.defect_id), None)
        if defect is None:
            raise HTTPException(404, f"未找到缺陷 {req.defect_id}")
        return MarkdownReport(
            report_md=_agent().responsibility(defect, context=req.context or "")
        )

    @app.post("/responsibility/batch", response_model=MarkdownReport,
                tags=["P2"], dependencies=[Depends(get_api_key)])
    async def responsibility_batch(req: ResponsibilityBatchRequest):
        defects = taizhang_to_defects(req.taizhang)
        return MarkdownReport(report_md=_agent().responsibility_batch(defects))

    @app.post("/dedup", response_model=MarkdownReport,
                tags=["P2"], dependencies=[Depends(get_api_key)])
    async def dedup(req: ResponsibilitySingleRequest):
        # 复用 ResponsibilitySingleRequest 的 defect_id + taizhang 结构
        defects = taizhang_to_defects(req.taizhang)
        defect = next((d for d in defects if d.id == req.defect_id), None)
        if defect is None:
            raise HTTPException(404, f"未找到缺陷 {req.defect_id}")
        return MarkdownReport(report_md=_agent().dedup(defect))

    # ------------------------------------------------------------
    # P2：知识库
    # ------------------------------------------------------------
    @app.post("/kb/import", response_model=KBImportResponse,
                tags=["KB"], dependencies=[Depends(get_api_key)])
    async def kb_import(req: KBImportRequest):
        defects = taizhang_to_defects(req.taizhang)
        return KBImportResponse(**_agent().kb_import(defects))

    @app.get("/kb/profile", response_model=MarkdownReport,
                tags=["KB"], dependencies=[Depends(get_api_key)])
    async def kb_profile():
        return MarkdownReport(report_md=_agent().kb_profile())

    @app.post("/kb/cross-check", response_model=KBCrossCheckResponse,
                tags=["KB"], dependencies=[Depends(get_api_key)])
    async def kb_cross_check(req: KBCrossCheckRequest):
        defects = taizhang_to_defects(req.taizhang)
        return KBCrossCheckResponse(**_agent().kb_cross_check(defects))

    @app.get("/kb/historical-patterns", response_model=MarkdownReport,
                tags=["KB"], dependencies=[Depends(get_api_key)])
    async def kb_historical_patterns():
        return MarkdownReport(report_md=_agent().kb_historical_patterns())

    # ------------------------------------------------------------
    # V2：一键并行分析
    # ------------------------------------------------------------
    @app.post("/analyze", response_model=FullAnalysisResponse,
                tags=["V2"], dependencies=[Depends(get_api_key)])
    async def analyze(req: AnalyzeRequest):
        defects = taizhang_to_defects(req.taizhang)
        a = _agent()
        quality_result = a.quality(defects)
        valid = [d for d in defects if d.is_valid]
        cluster_md = a.cluster(valid or defects)
        trend_md = a.trend(valid or defects, period=req.period or "")
        governance_md = a.governance(valid or defects, pattern_id=req.governance_pattern)

        summary = quality_result.get("summary", {})
        return FullAnalysisResponse(
            summary={
                "total_defects":   len(defects),
                "valid_defects":   len(valid),
                "completeness":    summary.get("completeness_score", 0),
                "pollution_count": summary.get("pollution_count", 0),
            },
            reports={
                "quality":    quality_result.get("report_md", ""),
                "cluster":    cluster_md,
                "trend":      trend_md,
                "governance": governance_md,
            },
            issues=quality_result.get("issues", []),
        )

    # ------------------------------------------------------------
    # 🌟 统一收口入口：自然语言一句话调度
    # ------------------------------------------------------------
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

    return app


# 模块级 app 实例（uvicorn "src.api:app" 入口仍然可用）
app = create_app()
