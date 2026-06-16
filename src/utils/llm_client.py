"""
LLM客户端：封装多厂商大模型调用接口
支持火山方舟、OpenAI、Anthropic等，统一参数格式和错误处理
"""
import os
import time
import logging
from typing import Optional, Dict, Any
import yaml

logger = logging.getLogger(__name__)
class LLMNotConfiguredError(Exception):
    """LLM未配置API Key时抛出的异常"""
    pass
ARK_DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
ARK_DEFAULT_MODEL = "glm-5.1"
PROVIDER_ENV_KEYS = {
    "volcengine": ["ARK_API_KEY", "VOLC_ARK_API_KEY", "VOLCENGINE_API_KEY"],
    "ark": ["ARK_API_KEY", "VOLC_ARK_API_KEY", "VOLCENGINE_API_KEY"],
    "openai": ["OPENAI_API_KEY"],
    "anthropic": ["ANTHROPIC_API_KEY"],
}

class LLMClient:
    """
    统一LLM调用客户端，支持多厂商适配
    火山引擎方舟示例：
        client = LLMClient(
            provider="volcengine",
            model="glm-5.1",  # 或 endpoint ID 如 "ep-20251201-xxxx"
            api_key=os.environ["ARK_API_KEY"],
        )
        # 内部：实际使用 OpenAI SDK + base_url = ARK_DEFAULT_BASE_URL
    """
    def __init__(
        self,
        provider: str = "volcengine",
        model: str = ARK_DEFAULT_MODEL,
        api_key: Optional[str] = None,
        base_url: str = "",
        max_tokens: int = 4096,
        temperature: float = 0.2,
    ):
        self.provider = provider.lower()
        self.model = model
        self.api_key = api_key or self._resolve_api_key(self.provider)
        self.base_url = base_url or self._resolve_base_url(self.provider)
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._client = None

        # 敏感配置校验
        if not self.api_key:
            logger.warning("LLM API key is not configured, LLM functions will be disabled")

    @staticmethod
    def _resolve_api_key(provider: str) -> str:
        for env_key in PROVIDER_ENV_KEYS.get(provider, []):
            value = os.environ.get(env_key)
            if value:
                return value
        return ""

    @staticmethod
    def _resolve_base_url(provider: str) -> str:
        if provider in ["volcengine", "ark"]:
            return ARK_DEFAULT_BASE_URL
        return ""  # openai / anthropic 走官方默认

    # ---------- 客户端初始化（懒加载）----------
    def _ensure_client(self):
        if self._client is not None or not self.api_key:
            return

        if self.provider in ("volcengine", "ark", "openai"):
            # 火山引擎方舟使用 OpenAI 兼容协议
            from openai import OpenAI
            self._client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
            )
        elif self.provider == "anthropic":
            from anthropic import Anthropic
            self._client = Anthropic(
                api_key=self.api_key,
                base_url=self.base_url,
            )
        else:
            raise ValueError(f"Unsupported LLM provider: {self.provider}")

    def complete(self, system_prompt: str, user_prompt: str, max_retries: int = 3) -> Optional[str]:
        """
        调用LLM生成补全结果
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param max_retries: 最大重试次数，默认3次指数退避
        :return: LLM返回结果字符串，失败返回None
        """
        if not self.api_key:
            logger.error("LLM API key not configured, cannot call LLM")
            return None

        self._ensure_client()
        if not self._client:
            return None

        # 指数退避重试
        last_err: Optional[str] = None
        for retry in range(max_retries):
            try:
                if self.provider in ("volcengine", "ark", "openai"):
                    response = self._client.chat.completions.create(
                        model=self.model,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        max_tokens=self.max_tokens,
                        temperature=self.temperature,
                    )
                    result = response.choices[0].message.content
                elif self.provider == "anthropic":
                    response = self._client.messages.create(
                        model=self.model,
                        system=system_prompt,
                        messages=[
                            {"role": "user", "content": user_prompt},
                        ],
                        max_tokens=self.max_tokens,
                        temperature=self.temperature,
                    )
                    result = response.content[0].text
                else:
                    return None

                # 仅过滤真正空白的输出，不再做长度/关键词启发式
                if result and result.strip():
                    return result.strip()
                last_err = "empty result"
                logger.warning("LLM returned empty result, retry %d/%d",
                                retry + 1, max_retries)

            except Exception as e:
                last_err = str(e)
                logger.error("LLM call failed (retry %d/%d): %s",
                              retry + 1, max_retries, e)

            # 末轮不再 sleep
            if retry < max_retries - 1:
                time.sleep(2 ** retry)  # 1, 2 秒退避

        logger.error("LLM call failed after %d retries: %s", max_retries, last_err)
        return None

    def complete_with_tools(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: list,
        tool_choice: str = "auto",
        max_retries: int = 2,
    ):
        """单步 tool-use：返回 (tool_name, args_dict)；LLM 没选/失败 → (None, {})

        仅支持 OpenAI 兼容协议（volcengine / ark / openai），anthropic 暂走 None。
        """
        if not self.api_key:
            return None, {}
        if self.provider not in ("volcengine", "ark", "openai"):
            logger.warning("complete_with_tools: provider %s 暂不支持，回退 None",
                           self.provider)
            return None, {}

        self._ensure_client()
        if not self._client:
            return None, {}

        last_err = None
        for retry in range(max_retries):
            try:
                resp = self._client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    tools=tools,
                    tool_choice=tool_choice,
                    max_tokens=self.max_tokens,
                    temperature=self.temperature,
                )
                msg = resp.choices[0].message
                tool_calls = getattr(msg, "tool_calls", None) or []
                if not tool_calls:
                    return None, {}

                first = tool_calls[0]
                name = getattr(first.function, "name", None)
                raw_args = getattr(first.function, "arguments", "") or "{}"
                import json as _json
                try:
                    args = _json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    args = {}
                return name, args

            except Exception as e:  # noqa: BLE001
                last_err = str(e)
                logger.error("complete_with_tools failed (retry %d/%d): %s",
                             retry + 1, max_retries, e)
                if retry < max_retries - 1:
                    time.sleep(2 ** retry)

        logger.error("complete_with_tools exhausted retries: %s", last_err)
        return None, {}

    def is_configured(self) -> bool:
        """LLM 是否就绪可调用（仅看 api_key 是否非空，不发起网络）"""
        return bool(self.api_key)

    def get_status(self) -> Dict[str, Any]:
        """获取LLM客户端状态"""
        return {
            "provider": self.provider,
            "model": self.model,
            "api_key": "configured" if self.api_key else "missing",
            "max_tokens": self.max_tokens,
            "base_url": self.base_url,
        }

def load_llm_config(config_path: str = "config/config.yaml") -> Dict[str, Any]:
    """从配置文件加载LLM配置，支持环境变量占位符

    解析失败（文件存在但 yaml 损坏）时抛错，避免悄悄回退到默认 provider/model
    导致排错困难。文件不存在则返回空 dict（让 LLMClient 走自身默认值）。
    """
    if not os.path.exists(config_path):
        logger.info("Config %s 不存在，LLMClient 将使用内置默认值", config_path)
        return {}
    try:
        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
    except yaml.YAMLError as e:
        logger.error("Config %s YAML 解析失败：%s", config_path, e)
        raise

    llm_config = config.get("llm", {})
    # 解析环境变量占位符 ${ENV_VAR}
    api_key = llm_config.get("api_key", "")
    if isinstance(api_key, str) and api_key.startswith("${") and api_key.endswith("}"):
        env_var = api_key[2:-1]
        api_key = os.environ.get(env_var, "")
        llm_config["api_key"] = api_key

    return llm_config
