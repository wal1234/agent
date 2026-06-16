"""一键全套分析 tool（V2 编排）"""
from langchain_core.tools import tool
from pydantic import BaseModel

from ._ctx import get_ctx


class FullAnalyzeArgs(BaseModel):
    pass


def _stringify(data) -> str:
    """把 analyze 的 dict 结果格式化成 Markdown 兼容字符串"""
    import json
    if isinstance(data, str):
        return data
    try:
        return "```json\n" + json.dumps(data, ensure_ascii=False, indent=2,
                                          default=str) + "\n```"
    except Exception:
        return str(data)


@tool("analyze", args_schema=FullAnalyzeArgs)
def full_analyze_tool() -> str:
    """一键全套分析：并行执行 quality / cluster / trend / governance。"""
    ctx = get_ctx()
    res = ctx.agent.analyze(ctx.defects)
    return _stringify(res)
