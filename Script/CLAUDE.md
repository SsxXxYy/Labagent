# Script/CLAUDE.md

Python 后端：LangGraph Agent + 协议层 + FastAPI WebSocket 服务端。

## 架构

```
FastAPI (:8000) ──▶ protocol.py ──▶ agent.py (LangGraph StateGraph)
                         │
                         ├── 统一事件格式：token / tool / done / error
                         └── 翻译 LangGraph 原始 event
```

## 文件

- **`agent.py`**: StateGraph 图编译 + 节点 + 工具 + LLM 工厂。通过 `LLM_PROVIDER` 环境变量切换后端。
- **`protocol.py`**: 协议层，把 LangGraph 原始 event 翻译成统一格式。
- **`server.py`**: FastAPI + WebSocket 端点，收发转发，不解析事件内容。

## 图结构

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

## 节点清单

| 节点 | 职责 | 调 LLM？ |
|------|------|----------|
| `chat_llm` | 调 LLM（chat 模式），拿到 AIMessage 追加到 messages | ✅ |
| `chatllm_tools` | ToolNode：执行 chat_llm 声明的工具调用 | ❌ |
| `dev` | 设备控制入口节点（空节点，仅作为路由入口） | ❌ |
| `route_dev` | 路由函数：根据状态决定进入 instrument、dev_llm 还是 END | ❌ |
| `dev_llm` | 调 LLM（设备模式），决策生成 SCPI 指令 | ✅ |
| `dev_tools` | ToolNode(messages_key="dev_context")：执行 dev_llm 声明的工具调用 | ❌ |
| `instrument` | 确定性硬件 I/O：遍历 device_command，通过 VISA 发送 | ❌ |

## 工具清单

### CHAT_TOOLS（chat_llm 可调用）

| 工具 | 返回类型 | 说明 |
|------|----------|------|
| `load_workflow` | Command | 加载 workflow，返回 mode + run + workflow |
| `get_connected_devices` | str | 扫描 VISA 设备，返回设备列表文本 |
| `load_workflow_indices` | str | 遍历 Workflow/ .md 文件，返回 YAML frontmatter 索引 |

### DEVLLM_TOOLS（dev_llm 可调用）

| 工具 | 返回类型 | 说明 |
|------|----------|------|
| `load_workflow_doc` | Command | 加载文档内容到 dev_context |
| `load_all_doc_indices` | Command | 遍历 Documents/ .md 文件，返回 YAML frontmatter 索引 |
| `read_doc_lines` | Command | 按文件名 + 行区间读取文档片段（如 "882-1003"） |
| `submit_device_commands` | Command | 提交 SCPI 指令到 device_command |
| `output_summary` | Command | 将 LLM 生成的摘要写入 messages，用户可见 |
| `finish_workflow` | Command | 标记工作流完成，重置 run 和 mode |

## 模型切换

通过 `.env` 中 `LLM_PROVIDER` 切换：

| 值 | 后端 | LangChain 类 | 环境变量 |
|-----|------|-------------|---------|
| `deepseek`（默认） | DeepSeek | `ChatDeepSeek` | `DEEPSEEK_API_KEY` |
| `longcat` | LongCat | `ChatOpenAI`（OpenAI 兼容格式） | `LONGCAT_API_KEY`、`LONGCAT_BASE_URL`、`LONGCAT_MODEL`（默认 `LongCat-2.0`） |

环境变量：`LLM_PROVIDER`、`DEEPSEEK_API_KEY`、`LONGCAT_API_KEY`、`LONGCAT_BASE_URL`（如 `https://api.longcat.chat/openai`）、`LONGCAT_MODEL`。

## 对话记忆

当前使用 `MemorySaver`（内存）：

- **会话隔离**：每个 WebSocket 连接独立 `session_id`（`uuid`）→ `thread_id`
- **清除**：前端 `/clear` → `delete_thread(session_id)` → 新 `session_id`
- **重启后**：丢失所有对话（开发测试用）

## WebSocket 消息协议

前后端之间的契约，由 `useWebSocket.ts`（前端）和 `server.py`（后端）共同遵守：

**前端 → 后端**：
| type | 携带字段 |
|---|---|
| `chat` | `{content: string, session_id?: string}` |
| `clear` | 无 |

**后端 → 前端**（协议层产出）：
| type | 触发时机 | 携带字段 |
|---|---|---|
| `token` | AI 文本 chunk | `{content: string}` |
| `tool` | 工具调用 | `{name: string}` |
| `done` | 完成 | 无 |
| `error` | 异常 | `{message: string}` |

## 添加工具

### 简单工具（返回字符串）

```python
@tool
def my_tool(param: str) -> str:
    """工具描述。param: 参数说明。"""
    ...
    return result  # 返回字符串，ToolNode 自动创建 ToolMessage
```

**注意**：工具返回字符串，不要返回 ToolMessage（会缺少 tool_call_id）。

### 需要更新 State 的工具（返回 Command）

当工具需要同时更新 state 和提供 ToolMessage 时，必须返回 `Command`：

```python
from typing import Annotated
from langchain_core.tools import tool, InjectedToolCallId
from langchain_core.messages import ToolMessage
from langgraph.types import Command

@tool
def my_tool(arg: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    """工具描述。"""
    return Command(update={
        "messages": [ToolMessage(content="完成", tool_call_id=tool_call_id)],
        # 其他 state 字段...
        "some_state_field": "value",
    })
```

**关键规则**：
- `InjectedToolCallId` 从 `langchain_core.tools` 导入（不是 `langgraph.helpers`）
- `tool_call_id` 参数由 LangGraph 自动注入，LLM 不可见
- `Command.update` **必须包含** `messages` 字段，否则报错："Expected to have a matching ToolMessage"
- `ToolMessage.tool_call_id` 必须与注入的 `tool_call_id` 一致

## 命令

```bash
cd Script && python server.py      # 仅后端（:8000）
```

## 依赖

`langchain`、`langchain-deepseek`、`langchain-openai`、`langgraph`、`python-dotenv`、`fastapi`、`uvicorn`、`pyvisa`、`pyvisa-py`。

## 数据存储

```
Memory/
└── conversations.db      ← 预留（当前用 MemorySaver）
Script/
└── devices/devices_inventory.json ← 设备库存（serial-keyed: {serial: {model, address, idn, name}}）
```
