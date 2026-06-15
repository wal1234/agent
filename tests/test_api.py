from fastapi.testclient import TestClient
from src.api.app import app

client = TestClient(app)

def test_health_check():
    """测试健康检查接口"""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "version" in data

def test_api_info():
    """测试API信息接口"""
    response = client.get("/info")
    assert response.status_code == 200
    data = response.json()
    assert "llm_configured" in data
    assert "analyzers_count" in data
