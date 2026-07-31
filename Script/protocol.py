"""LabAgent 协议层 — 统一前后端数据交互格式"""
from enum import Enum
from typing import AsyncIterator


class EventType(str, Enum):
    """事件类型枚举"""
    # 前端 → 后端
    CHAT = "chat"
    CLEAR = "clear"
    # 后端 → 前端
    TOKEN = "token"
    TOOL = "tool"
    DONE = "done"
    ERROR = "error"


# ── 请求构造 ──

def make_request(content: str, session_id: str) -> dict:
    """构造聊天请求"""
    return {"type": EventType.CHAT, "content": content, "session_id": session_id}


# ── 响应构造 ──

def make_token(text: str) -> dict:
    """文本碎片事件"""
    return {"type": EventType.TOKEN, "content": text}


def make_tool(name: str) -> dict:
    """工具调用事件"""
    return {"type": EventType.TOOL, "name": name}


def make_done() -> dict:
    """完成事件"""
    return {"type": EventType.DONE}


def make_error(message: str) -> dict:
    """错误事件"""
    return {"type": EventType.ERROR, "message": message}


# ── 核心：LLM token → 统一事件 ──

async def stream_events(agent, input_data: dict, config: dict) -> AsyncIterator[dict]:
    """
    用 stream_mode="messages" 流式输出 LLM token。
    工具调用由 ToolNode 自动处理，LLM 能看到工具结果。

    参数:
        agent: 编译好的 LangGraph Agent
        input_data: 请求数据，如 {"messages": [HumanMessage(...)]}
        config: 配置，如 {"configurable": {"thread_id": "xxx"}}

    产出:
        统一格式的事件字典
    """
    try:
        async for msg, metadata in agent.astream(input_data, config=config, stream_mode="messages"):
            text = _extract_text(msg.content)
            if text:
                yield make_token(text)

        yield make_done()

    except Exception as e:
        yield make_error(str(e))


def _extract_text(content) -> str:
    """从各种 content 格式中提取纯文本（只返回字符串，跳过 dict/list）"""
    if isinstance(content, str):
        return content
    # dict/list 是状态更新，不是用户可见文本，跳过
    return ""
