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
