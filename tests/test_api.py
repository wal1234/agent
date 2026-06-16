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


# ============================================================
# AskService 升级版 endpoint 测试（V3）
# ============================================================
def test_ask_endpoint_returns_route_path_field():
    """response 应包含 route_path / defects_source 字段（V3 新增）"""
    resp = client.post("/api/v1/ask", json={
        "question": "知识库画像",
        "use_kb_fallback": True,
    })
    assert resp.status_code == 200
    body = resp.json()
    assert "route_path" in body
    assert "defects_source" in body
    assert "tool_called" in body
    # 知识库画像 needs 为空，无台账时走 kb_fallback 或 missing 都可
    assert body["status"] in ("decided", "missing", "no_match", "candidates", "decided_by_llm")


def test_ask_endpoint_inline_defects_source():
    """传 taizhang 时 defects_source=inline"""
    resp = client.post("/api/v1/ask", json={
        "question": "做一份数据质量分析",
        "taizhang": {
            "defects": [
                {"id": "BUG-1", "defect_name": "x", "module": "科技缺陷", "priority": "P2"},
            ]
        },
    })
    assert resp.status_code == 200
    body = resp.json()
    if body["status"] == "decided":
        assert body["defects_source"] == "inline"
        assert body["route_path"] == "keyword"
