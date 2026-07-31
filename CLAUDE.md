# CLAUDE.md

LabAgent — LangGraph Agent + React 前端，通过 WebSocket 通信，协议层统一数据格式。

```
浏览器 (React + Vite, :5173) ──WebSocket──▶ FastAPI (:8000) ──▶ 协议层 ──▶ LangGraph Agent
```

- **后端**：[`Script/CLAUDE.md`](Script/CLAUDE.md) — StateGraph 图、工具、协议层、模型切换
- **前端**：[`WebUI/CLAUDE.md`](WebUI/CLAUDE.md) — 组件、叠加层、Markdown 渲染、天气渐变系统
- **`.env`**: `LLM_PROVIDER`、`DEEPSEEK_API_KEY`、`LONGCAT_API_KEY`、`LONGCAT_BASE_URL`、`LONGCAT_MODEL`、`AMAP_API_KEY`、`VISA_BACKEND`
- **`Script/devices/devices_inventory.json`**: 设备库存，结构 `{serial: {model, address, idn, name}}`。由 `get_connected_devices` 工具自动生成/更新。

## 启动

```bash
python start.py         # 一键启动：后端 + 前端 + 浏览器，回车停止
cd Script && python server.py  # 仅后端
cd WebUI && npm run dev        # 仅前端
```

## 模型切换

`.env` 中 `LLM_PROVIDER=deepseek|longcat`。

| 值 | 后端 | LangChain 类 | 环境变量 |
|-----|------|-------------|---------|
| `deepseek`（默认） | DeepSeek | `ChatDeepSeek` | `DEEPSEEK_API_KEY` |
| `longcat` | LongCat | `ChatOpenAI`（OpenAI 兼容格式，base_url 指向 `/openai` 端点） | `LONGCAT_API_KEY`、`LONGCAT_BASE_URL`、`LONGCAT_MODEL`（默认 `LongCat-2.0`） |

## LangGraph 架构

Agent 使用显式 `StateGraph`。

### 当前图结构

```
START → router ──route_after_router──┬→ chat_llm ──tools_condition──→ chatllm_tools ──→ chat_llm
                                     │         └──END→ router
                                     ├→ dev ──route_dev──┬→ instrument → dev
                                     │                   ├→ dev_llm ──tools_condition──┬→ dev_tools → dev_llm
                                     │                   │     (messages_key=dev_context)│   └→ dev
                                     │                   └→ END
                                     └→ END
```

**route_after_router**：`mode == "workflow"` → dev / 最后消息是 HumanMessage → chat_llm / 其他 → END

**route_dev**：`device_command` 有内容 → instrument / `run == "llm"` → dev_llm / 其他 → END

**tools_condition (dev)**：`dev_context` 最后消息有 tool_calls → dev_tools / 其他 → dev

**LLM 实例**：一个 `llm` 实例，chat 和 dev_llm 共用，靠不同 messages 列表隔离上下文。

### AgentState 字段

| 字段 | 类型 | Reducer | 用途 |
|---|---|---|---|
| `messages` | list | add_messages | 对话历史 |
| `mode` | str | 覆盖 | `"chat"` \| `"workflow"` |
| `workflow` | dict | 覆盖 | `{"md": "xxx.md", "json": "xxx.json", "supplement": ""}` |
| `device_command` | list | 覆盖 | `[{"address": "...", "command": "..."}]` |
| `run` | str | 覆盖 | `"script"` \| `"llm"` \| `"idle"` |
| `step_count` | int | 覆盖 | instrument 节点每执行一条 +1 |
| `dev_context` | list | add_messages | workflow 级短记忆，退出 workflow 时清空 |
| `need_user` | bool | 覆盖 | human-in-the-loop 暂停标记 |

### 文件结构

| 文件 | 职责 |
|---|---|
| `agent.py` | StateGraph 图编译 + 节点 + 工具 + LLM 工厂 |
| `protocol.py` | 协议层：原始 event → 统一事件（token/tool/done/error） |
| `server.py` | FastAPI + WebSocket 端点，收发转发 |

### 协议层

协议层统一前后端数据格式，使用 `stream_mode="messages"` 流式输出所有消息。

**前端 → 后端**：
```json
{"type": "chat", "content": "用户输入", "session_id": "xxx"}
{"type": "clear"}
```

**后端 → 前端**：
```json
{"type": "token", "content": "文本碎片"}
{"type": "done"}
{"type": "error", "message": "错误信息"}
```

**核心代码**：
```python
async for msg, metadata in agent.astream(input_data, config=config, stream_mode="messages"):
    text = _extract_text(msg.content)
    if text:
        yield make_token(text)
```

## 对话记忆

当前使用 `MemorySaver`（内存）：

| 特点 | 说明 |
|------|------|
| 存储位置 | 内存（RAM） |
| 重启后 | 丢失所有对话 |
| 多客户端共享 | 同一个 agent 实例 |
| 适用场景 | 开发测试 |

**会话隔离**：每个 WebSocket 连接独立 `session_id`（`uuid`）→ `thread_id`。

## VISA 仪器控制

```
用户对话 → Agent → protocol.py → pyvisa → 仪器设备
```

- **后端**: `pyvisa` + `pyvisa-py`（纯 Python，无 NI-VISA 依赖）。`VISA_BACKEND=py|nivisa`
- **工具**: `get_connected_devices` 枚举设备、`load_workflow` 加载工作流、`load_workflow_indices` 加载工作流索引、`load_workflow_doc` 加载文档、`load_all_doc_indices` 加载文档索引、`read_doc_lines` 读取文档片段、`submit_device_commands` 提交指令、`output_summary` 输出摘要、`finish_workflow` 结束工作流、`instrument` 执行 SCPI 通信

## LangGraph Studio（图形化调试）

启动命令：
```bash
PYTHONUTF8=1 python -c "from langgraph_cli.cli import cli; cli()" dev --port 2024
```

或在 PowerShell：
```powershell
$env:PYTHONUTF8=1
langgraph dev --port 2024
```

访问：
- Studio UI: https://smith.langchain.com/studio/?baseUrl=http://127.0.0.1:2024
- API: http://127.0.0.1:2024
- API Docs: http://127.0.0.1:2024/docs

**注意**：
- 需要 Docker Desktop 运行中
- 需要 LangSmith 账号（smith.langchain.com）
- `.env` 不能有中文注释（GBK 编码问题）
- 必须设 `PYTHONUTF8=1`

配置文件 `langgraph.json`：
```json
{
  "dependencies": ["./Script"],
  "graphs": {
    "labagent": "./Script/agent.py:get_agent"
  },
  "env": ".env"
}
```

## LangGraph 开发注意事项

### 工具返回 Command 的规则

当工具返回 `Command(update={...})` 时，LangGraph **要求** `update` 中包含 `messages` 字段（一个与 `tool_call_id` 匹配的 `ToolMessage`），否则会报错：

> Expected to have a matching ToolMessage in Command.update for tool 'xxx', got: []

正确写法：
```python
from typing import Annotated
from langchain_core.tools import tool, InjectedToolCallId
from langchain_core.messages import ToolMessage
from langgraph.types import Command

@tool
def my_tool(arg: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    return Command(update={
        "messages": [ToolMessage(content="完成", tool_call_id=tool_call_id)],
        # 其他 state 字段...
    })
```

要点：
- `InjectedToolCallId` 从 `langchain_core.tools` 导入（不是 `langgraph.helpers`）
- `tool_call_id` 参数由 LangGraph 自动注入，LLM 不可见
- `Command.update["messages"]` 中的 `ToolMessage.tool_call_id` 必须与调用的 `tool_call_id` 一致

### Windows GBK 编码问题

`langgraph_api` 在 Windows 上用系统默认编码（GBK）读取 `openapi.json`（UTF-8），会导致启动失败：
```
UnicodeDecodeError: 'gbk' codec can't decode byte 0x94 in position 1660
```

**临时修复**（langgraph 更新后需重新应用）：
文件：`D:\Software\Python\Lib\site-packages\langgraph_api\validation.py` 第 13 行
```python
# 修改前
with open(pathlib.Path(__file__).parent.parent / "openapi.json") as f:
# 修改后
with open(pathlib.Path(__file__).parent.parent / "openapi.json", encoding="utf-8") as f:
```

### ToolNode + messages_key

LangGraph 1.2.9 的 `ToolNode` 支持 `messages_key` 参数，可读写任意消息字段，同时正确处理 `Command` 中的多字段更新。

**当前实现**：
```python
chatllm_tools = ToolNode(CHAT_TOOLS)
dev_tools = ToolNode(DEVLLM_TOOLS, messages_key="dev_context")
```

**条件边**：
```python
from functools import partial
from langgraph.prebuilt import tools_condition

graph.add_conditional_edges("chat_llm", tools_condition, {"tools": "chatllm_tools", END: "router"})
graph.add_conditional_edges("dev_llm", partial(tools_condition, messages_key="dev_context"), {"tools": "dev_tools", END: "dev"})
```

`tools_condition` 支持 `messages_key` 参数，可检查非 `messages` 字段。返回 `"tools"` 时有工具调用，`"__end__"` 时无工具调用。

### LangGraph Studio 热重新加载

Windows 上 `langgraph dev` 的文件监视（watchfiles）可能不稳定，多次修改后不会触发 reload。

**症状**：修改 `agent.py` 后日志无 `WatchFiles detected changes in 'Script\agent.py'. Reloading...`

**解决**：直接重启服务器（kill 进程后重新 `langgraph dev`）。

## 依赖

**Python:** `langchain`、`langchain-deepseek`、`langchain-openai`、`langgraph`、`python-dotenv`、`fastapi`、`uvicorn`、`pyvisa`、`pyvisa-py`。

**Node:** `react@18`、`react-dom@18`、`katex`、`react-markdown`、`remark-gfm`、`remark-math`、`rehype-katex`、`vite`、`tailwindcss@3`、`typescript`。
