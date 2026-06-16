import os
import pytest
from src.utils.llm_client import LLMClient

def test_api_key_resolution(monkeypatch):
    """测试API密钥环境变量解析逻辑"""
    monkeypatch.setenv("ARK_API_KEY", "test_key_123")
    client = LLMClient(provider="ark")
    assert client.api_key == "test_key_123"

def test_api_key_missing():
    """测试无环境变量时密钥为空"""
    if "ARK_API_KEY" in os.environ:
        del os.environ["ARK_API_KEY"]
    client = LLMClient(provider="ark")
    assert client.api_key == ""

def test_base_url_resolution():
    """测试不同厂商的base_url自动解析"""
    client = LLMClient(provider="ark")
    assert client.base_url == "https://ark.cn-beijing.volces.com/api/v3"
    
    client = LLMClient(provider="openai")
    assert client.base_url == ""

def test_config_loading():
    """测试从配置文件加载参数"""
    from src.utils.llm_client import load_llm_config
    config = load_llm_config()
    assert "provider" in config
    assert "model" in config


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
