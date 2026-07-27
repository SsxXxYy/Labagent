# Server 改写 — 三文件架构

> 把现有 `server.py` 的 chat 部分拆成 **端点 / 处理器 / 推送器** 三层。
> 先只留 `set_theme` 一个工具验证主路径，后续加工具只改 `agent.py` 的 `TOOLS` 列表 + `push_handlers.py` 的 `_TOOL_DISPATCH`。

---

## 三层职责

| 层 | 文件 | 做什么 | 不做什么 |
|---|---|---|---|
| 端点 | `server.py` | 收 WebSocket 消息，按 `type` 分发 | 不调图、不推消息 |
| 处理器 | `chat_handler.py` | 调图、遍历事件、累加 usage | 不直接 `ws.send_json` |
| 推送器 | `push_handlers.py` | 所有 `ws.send_json` 出口、工具分流 | 不调图、不碰事件循环 |

---

## 调用链

```
ws_endpoint(type="chat", content, session_id, ws)
  │
  └─▶ handle_chat(content, session_id, ws)          ← 处理器入口，拿三个参数
        │
        ├─ agent.astream_events(input, config)        ← 调图，拿事件流
        │
        │   for event in stream:
        │     ├─ on_chat_model_stream ──▶ push_text(ws, text)
        │     ├─ on_chat_model_end    ──▶ 累加 usage（局部变量）
        │     ├─ on_tool_end          ──▶ dispatch_tool(tool_name, output, ws)
        │     └─ (其他事件忽略)
        │
        ├─ push_done(ws)              ← 循环结束，推 done
        └─ push_usage(ws, in_t, out_t) ← 有 usage 才推
```

---

## 各层传参明细

### 端点 → 处理器

| 参数 | 类型 | 来源 | 用途 |
|---|---|---|---|
| `content` | str | WebSocket `data["content"]` | 用户输入，塞进 HumanMessage |
| `session_id` | str | 端点生成/复用 | 当 thread_id 传给 checkpointer |
| `ws` | WebSocket | FastAPI 注入 | 透传给推送器发消息 |

端点不调图、不生成 session_id 之外的上下文，只把原始数据往下传。

### 处理器内部

| 数据 | 来源 | 怎么流转 |
|---|---|---|
| `config` | 处理器用 `session_id` 拼 | `{"configurable": {"thread_id": session_id}}`，传给 `astream_events` |
| `input` | 处理器用 `content` 拼 | `{"messages": [HumanMessage(content=content)]}`，传给 `astream_events` |
| `input_tokens` / `output_tokens` | 局部变量累加 | 每个 `on_chat_model_end` 事件从 `output.usage_metadata` 取，循环结束后传给 `push_usage` |
| `event` | 图 yield 的字典 | 按 `event["event"]` 字段分流 |

### 处理器 → 推送器

| 调用 | 传的参数 | 推送器干什么 |
|---|---|---|
| `push_text(ws, text)` | ws + 文本字符串 | 推 `{"type": "chat_token", "content": text, "done": False}` |
| `push_done(ws)` | 只传 ws | 推 `{"type": "chat_token", "content": "", "done": True}` |
| `push_usage(ws, in_t, out_t)` | ws + 两个整数 | 推 `{"type": "usage", ...}` |
| `dispatch_tool(name, output, ws)` | 工具名 + 工具输出对象 + ws | 按工具名查映射表，调对应的专用推送器 |

### 推送器内部（`dispatch_tool`）

- 查 `_TOOL_DISPATCH` 字典：`{"set_theme": push_background, ...}`
- 命中 → 调对应的 `push_xxx(ws, tool_output)`
- 没命中 → 静默丢弃

### 专用推送器参数

| 推送器 | 参数 | 从 tool_output 里取什么 |
|---|---|---|
| `push_background` | ws + tool_output | `tool_output.content` → 关键词匹配天气类型 → 推 `background` |

---

## 数据流全貌

```
                              处理器内部
                             ┌─────────────┐
                             │ usage 累加   │
                             │ (局部变量)   │
                             └──────┬──────┘
                                    │ 循环结束
                                    ▼
  ┌────────┐   content        ┌───────────┐   text        ┌──────────┐
  │        │   session_id ──▶ │           │ ───────────▶ │ push_text │
  │ 端点   │   ws             │ 处理器    │   name        └──────────┘
  │        │                  │           │   output ──▶ │ dispatch  │
  └────────┘                  │           │              │ _tool     │
                              │           │   end ─────▶ └────┬─────┘
                              └───────────┘                   │
                                    │              ┌──────────┼──────────┐
                                    │              ▼          ▼          ▼
                                    │         push_background
                                    │              │
                                    ▼              ▼
                              ┌──────────┐    ┌──────────────────────┐
                              │push_usage│    │   ws.send_json(...)   │
                              │push_done │    └──────────────────────┘
                              └──────────┘
```

---

## 要改的代码

### `server.py` —— 端点只留分发

```python
"""FastAPI + WebSocket 端点，只负责消息分发。"""
import sys
import uuid
import threading
from contextlib import asynccontextmanager

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from agent import get_agent
from chat_handler import handle_chat


@asynccontextmanager
async def lifespan(app: FastAPI):
    threading.Thread(target=get_agent, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
async def health():
    from agent import _agent
    return {"status": "ok", "agent_ready": _agent is not None}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    session_id = uuid.uuid4().hex
    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type")

            if msg_type == "chat":
                content = data.get("content", "").strip()
                if content:
                    await handle_chat(content, session_id, ws)
                else:
                    await ws.send_json({"type": "error", "content": "消息为空"})

            elif msg_type == "clear":
                get_agent().checkpointer.delete_thread(session_id)
                session_id = uuid.uuid4().hex
                await ws.send_json({"type": "cleared"})

            else:
                await ws.send_json({"type": "error", "content": f"未知消息类型: {msg_type}"})
    except WebSocketDisconnect:
        pass


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)
```

**ponytail**: 端点 25 行，只认 `type` 分发。删掉 `instrument_rename`——没设备工具了。

---

### `chat_handler.py` —— 调图 + 事件循环

```python
"""Chat 处理器：调图、遍历事件、累加 usage，转发到推送器。"""
from langchain.messages import HumanMessage
from agent import get_agent
from push_handlers import dispatch_tool, push_text, push_done, push_usage


async def handle_chat(content: str, session_id: str, ws):
    """一轮 chat：调图 → 按事件类型分流 → 推 done + usage。"""
    agent = get_agent()
    config = {"configurable": {"thread_id": session_id}}

    input_tokens = 0
    output_tokens = 0

    stream = agent.astream_events(
        {"messages": [HumanMessage(content=content)]},
        config=config,
        version="v3",
    )

    async for event in stream:
        kind = event.get("event")

        if kind == "on_chat_model_stream":
            chunk = event["data"]["chunk"]
            text = _extract_text(chunk.content)
            if text:
                await push_text(ws, text)

        elif kind == "on_chat_model_end":
            usage = getattr(event["data"]["output"], "usage_metadata", None) or {}
            input_tokens += usage.get("input_tokens", 0)
            output_tokens += usage.get("output_tokens", 0)

        elif kind == "on_tool_end":
            tool_name = event["name"]
            tool_output = event["data"]["output"]
            await dispatch_tool(tool_name, tool_output, ws)

    await push_done(ws)
    if input_tokens or output_tokens:
        await push_usage(ws, input_tokens, output_tokens)


def _extract_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict))
    return str(content)
```

**ponytail**: handler 只分流，不调 `ws.send_json`。后续加工具不需要改这个文件。

---

### `push_handlers.py` —— 推送出口统一

```python
"""所有 ws.send_json 出口集中在此，工具分流也在这。"""

# ── 工具名 → 推送器映射（先只留 set_theme）──
_TOOL_DISPATCH = {
    "set_theme": push_background,
}


# ── 推送出口 ──
async def push_text(ws, text: str):
    await ws.send_json({"type": "chat_token", "content": text, "done": False})


async def push_done(ws):
    await ws.send_json({"type": "chat_token", "content": "", "done": True})


async def push_usage(ws, input_t: int, output_t: int):
    await ws.send_json({
        "type": "usage",
        "input_tokens": input_t,
        "output_tokens": output_t,
        "total_tokens": input_t + output_t,
    })


# ── set_theme 专用推送器 ──
async def push_background(ws, tool_output):
    """set_theme：从 content 提取天气类型 → 推 background。"""
    text = _extract_text(tool_output.content)
    weather_type = _parse_weather(text)
    if weather_type:
        await ws.send_json({"type": "background", "weather": weather_type})


# ── 分流入口 ──
async def dispatch_tool(tool_name: str, tool_output, ws):
    handler = _TOOL_DISPATCH.get(tool_name)
    if handler:
        await handler(ws, tool_output)


# ── 辅助函数 ──
def _extract_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict))
    return str(content)


def _parse_weather(content: str) -> str | None:
    """关键词 → 天气类型。"""
    for keyword, wtype in [
        ("朝霞", "sunrise"), ("晨曦", "sunrise"), ("早上", "sunrise"),
        ("晚霞", "sunset"), ("黄昏", "sunset"), ("夕阳", "sunset"),
        ("夜晚", "night"), ("晚上", "night"),
        ("雪", "snow"), ("雨", "rain"),
        ("晴", "clear"), ("白天", "clear"),
        ("云", "cloudy"), ("阴", "cloudy"), ("雾", "cloudy"),
    ]:
        if keyword in content:
            return wtype
    return None
```

**ponytail**: `_TOOL_DISPATCH` 先一个键。后续加工具只加一行映射 + 一个 `push_xxx`。

---

## 改动边界

| 文件 | 增/删/改 |
|---|---|---|
| `server.py` | **重写**：删掉 `_handle_chat` / `_dispatch_tool` / `_on_xxx` / `_TOOL_HANDLERS` / `_SILENT_TOOLS` / `LLMLogger` / `_log` / `_parse_weather` / `_apply_names` / `_handle_rename`，只留端点骨架 |
| `chat_handler.py` | **新建**：从旧 `_handle_chat` 拆出事件循环 + `astream_events` v3 |
| `push_handlers.py` | **新建**：从旧 `_on_xxx` + `_dispatch_tool` 合并，加 `_TOOL_DISPATCH` 映射 |
| `agent.py` | **改**：`TOOLS` 列表只留 `[set_theme]`；`get_agent()` 不动 |
| `instrument_tools.py` | 不动（暂不调用） |
| `rag_tools.py` | 不动（暂不调用） |
| `file_tools.py` | 不动（暂不调用） |

---

## 不改的部分

| 文件 | 原因 |
|---|---|
| `file_tools.py` | 暂不调用，保留 |
| `instrument_tools.py` | 暂不调用，保留 |
| `rag_tools.py` | 暂不调用，保留 |
| `start.py` | 一键启动脚本不变 |
| 前端 (`WebUI/`) | WebSocket 协议不变（`chat_token` / `background` / `usage` / `error` / `cleared`） |
| `devices_inventory.json` | 数据文件不变 |

---

## 验证

跑通即通过：
1. `python start.py` → 前后端起来
2. 发"切换到夜晚模式" → 推 `background: night` + 文本
3. 发"你好" → 纯文本回复（不调工具）
4. `/clear` 后上下文清空
5. 多轮对话有记忆（问"刚才让我切换什么"能答出）

---

## 对比现在

| | 现在 server.py | 改后三文件 |
|---|---|---|
| 端点逻辑 | 混着 `_handle_chat` 30 行 | 只认 `type` 分发 |
| 推送出口 | 散落在 `_on_xxx` 函数 | 全在 `push_handlers.py` |
| 加新工具 | 改 `_TOOL_HANDLERS` + 加 `_on_xxx` | 改 `_TOOL_DISPATCH` + 加一个 `push_xxx` |
| 改协议格式 | 找所有 `ws.send_json` | 只动 `push_handlers.py` |
| 测试 | 必须起 WebSocket | 可单独测 `dispatch_tool`、`push_text` |
