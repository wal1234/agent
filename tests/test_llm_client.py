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
