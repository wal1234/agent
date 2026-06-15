import logging
import os
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import APIKeyHeader
from .schemas import HealthResponse
from ..agent import DefectHunterAgent

logger = logging.getLogger("defect_hunter.api")
app = FastAPI(
    title="DefectHunter API",
    description="智能缺陷分析平台",
    version="1.0.0",
)
agent = DefectHunterAgent()

# API 认证配置
API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
ALLOWED_API_KEYS = set(os.environ.get("ALLOWED_API_KEYS", "").split(",")) if os.environ.get("ALLOWED_API_KEYS") else set()

async def get_api_key(api_key: str = Depends(API_KEY_HEADER)):
    # 健康检查接口不需要认证
    if not ALLOWED_API_KEYS:
        # 未配置API key，开发环境模式，跳过认证
        return api_key
    if api_key not in ALLOWED_API_KEYS:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API Key",
        )
    return api_key

@app.get("/health", response_model=HealthResponse, tags=["基础"])
async def health_check():
    """健康检查接口，不需要认证"""
    return {
        "status": "ok",
        "version": "1.0.0",
        "llm_configured": bool(agent.llm.api_key),
    }

@app.get("/info", tags=["基础"], dependencies=[Depends(get_api_key)])
async def get_api_info():
    """获取API基本信息，需要认证"""
    return {
        "llm_configured": bool(agent.llm.api_key),
        "analyzers_count": len(agent.analyzers),
        "llm_status": agent.llm.get_status(),
    }

def create_app():
    return app
