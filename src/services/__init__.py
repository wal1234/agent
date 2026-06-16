"""服务层：装配多个底层模块成一个统一对外接口

- ask.py: 统一自然语言问答入口（关键词路由 + LLM 兜底）
"""
from .ask import AskResult, AskService

__all__ = ["AskResult", "AskService"]
