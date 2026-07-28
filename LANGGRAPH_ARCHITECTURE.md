# LangGraph 架构设计

## 图总览

```
主图（chat 模式）：
START → chat_llm ──有工具调用──→ chatllm_tools ──workflow 有内容──→ device_control
              │                         │
              │                         └──workflow 为空──→ 回 chat_llm
              └──没有工具调用──→ END

设备子图（chat_llm 不直接连边，由 Command.goto 进入）：
device_control（条件边节点，返回 Command.goto）
              │
              ├──goto=dev_llm──→ dev_llm ──有工具调用──→ devllm_tools
              │                      │                │
              │                      │                ├──load_workflow_doc──→ 回 dev_llm（device_command 为空）
              │                      │                │
              │                      │                └──submit_device_commands──→ 出 dev_llm（device_command 有内容）
              │                      │
              │                      └──无工具调用──→ 回 device_control
              │
              ├──goto=script_exec──→ script_exec → instrument → 回 device_control
              │
              └──goto=instrument──→ instrument ──执行完 device_command=[]──→ 回 device_control
```

### 退出 devllm 子图

`route_after_devllm_tools` 只看 `device_command` 有无：
- `submit_device_commands` 写了 `device_command` → 出 dev_llm → `device_control` 跳 `instrument`
- `load_workflow_doc` 没写 `device_command` → 回 dev_llm 继续决策

## LLM 实例

**一个 `llm` 实例**，chat 和 dev_llm 共用，靠不同 messages 列表隔离上下文：

```python
llm = _build_llm(model_name)  # 一个实例

# chat 模式
llm.invoke([SystemMessage(content=CHAT_PROMPT)] + state["messages"])

# devllm 模式
llm.bind_tools(DEVLLM_TOOLS).invoke([SystemMessage(content=DEVLLM_PROMPT)] + state["dev_context"])
```

## 节点清单

| 节点             | 职责                                               | 调 LLM？ | 路由方式 |
|------------------|----------------------------------------------------|----------|----------|
| `chat_llm`       | 把 messages 喂给 LLM，拿到 AIMessage 追加到 messages（纯聊天，不解析 DeviceCommand） | ✅        | — |
| `chatllm_tools`  | 执行 chat_llm 声明的工具调用（ToolNode，内部跑 @tool 函数） | ❌        | — |
| `device_control` | **条件边节点**：看 `device_command` 有无，返回 `Command.goto` 跳到下一节点 | ❌ | `Command.goto` |
| `dev_llm`        | 调 LLM（与 chat_llm 共用实例）：LLM 决策，需要文档时调 `load_workflow_doc`，决策完调 `submit_device_commands` | ✅ | — |
| `devllm_tools`   | ToolNode：执行 devllm 专用工具（`load_workflow_doc`、`submit_device_commands`） | ❌ | `device_command` 有无 |
| `script_exec`    | 执行外部 py 脚本：确定性指令直接 subprocess 执行，结果回写 state | ❌ | — |
| `instrument`     | 确定性硬件 I/O：遍历 `device_command`，按 `address` 通过 VISA 发送 `command`（`?` 结尾 query，其余 write），执行完清空 `device_command` | ❌ | — |

## 边清单

| 从 → 到                | 类型   | 条件                            |
|------------------------|--------|---------------------------------|
| START → chat_llm       | 固定   | —                               |
| chat_llm → chatllm_tools | 条件 | `tools_condition`：LLM 有 tool_calls |
| chat_llm → END         | 条件   | `tools_condition`：LLM 没有 tool_calls |
| chatllm_tools → device_control | 条件 | `route_after_chatllm_tools`：`workflow.md` 或 `workflow.json` 有内容 |
| chatllm_tools → chat_llm | 条件 | `route_after_chatllm_tools`：workflow 为空 → 回 LLM 继续 |

| device_control → dev_llm | **Command.goto** | 节点返回 `Command(goto="dev_llm")` |
| device_control → script_exec | **Command.goto** | 节点返回 `Command(goto="script_exec")` |

| dev_llm → devllm_tools | 条件 | `tools_condition`：LLM 有 tool_calls |
| dev_llm → device_control | 条件 | `tools_condition`：LLM 无工具调用（workflow 完成） |
| devllm_tools → dev_llm | 条件 | `route_after_devllm_tools`：`device_command` 为空 → 回 dev_llm 继续决策 |
| devllm_tools → device_control | 条件 | `route_after_devllm_tools`：`device_command` 有内容 → 出 dev_llm 进 device_control |

| script_exec → device_control | 固定 | — |
| instrument → device_control | 固定 | — |

## State Schema

```python
class AgentState(TypedDict):
    # ── 基础对话 ──
    messages: Annotated[list, add_messages]   # 对话历史（追加 reducer）
    mode: str                                 # "chat" | "workflow"

    # ── Workflow 模式专用 ──
    workflow: dict   # {
                     #   "md": "spec1.md, spec2.md",       # 规范提示词文件（多文件逗号分隔）
                     #   "json": "config.json",             # 配置文件（多文件逗号分隔）
                     #   "supplement": "额外备注"            # 补充说明文本
                     # }
    device_command: list   # LLM 生成的设备指令：[{"address": "...", "command": "..."}, ...]
    run: str               # "script" | "llm" | "idle" — 下一步执行方式
    step_count: int        # 当前 workflow 已执行的指令步数
    dev_context: Annotated[list, add_messages]  # workflow 级短记忆（追加 reducer），退出 workflow 时清空

    # ── 控制标记 ──
    need_user: bool        # True = 需人工干预，配合 interrupt 暂停
```

| 字段             | 类型         | Reducer            | 用途           |
|------------------|--------------|--------------------|----------------|
| `messages`       | list         | add_messages（追加） | 全部对话上下文 |
| `dev_context`    | list         | add_messages（追加） | workflow 级短记忆，退出 workflow 时清空 |
| `mode`           | str          | 覆盖               | `chat` 正常对话 / `workflow` 进入设备控制节点 |
| `workflow`       | dict         | 覆盖               | 工作流文件引用。`md` 加载规范提示词（多文件逗号分隔）、`json` 加载配置（多文件逗号分隔）、`supplement` 补充说明文本。由 `get_device_spec` 工具填充 |
| `device_command` | list         | 覆盖               | 待操作设备的指令集：`[{"address": "IP/地址", "command": "指令内容"}, ...]`。`mode="workflow"` 时由 `call_model` 直写，不走 messages 追加 |
| `run`            | str          | 覆盖               | `device_control` 判断下一步：`script` 跑 py / `llm` 调子 agent / `idle` 空闲 |
| `step_count`     | int          | 覆盖               | instrument 节点每执行一条指令 +1，超阈值中断 |
| `need_user`      | bool         | 覆盖               | 设备需人工干预时置 True，配合 interrupt 暂停等用户操作完 resume |

## 流式传输

### 方法对比

| 方法                              | 返回                                          | 适合                                   |
|-----------------------------------|-----------------------------------------------|----------------------------------------|
| `astream(stream_mode="messages")` | `(msg_chunk, metadata)` 元组                   | 简单场景，最接近现在                    |
| `astream_events(version="v2")`    | event 字典流（需按 event 类型过滤）             | 要同时拿 token + 工具结果              |
| `astream_events(version="v3")`    | `GraphRunStream`（直接 `.messages` 迭代）       | 新项目推荐（experimental）             |

### `stream_mode` 参数（`astream` 专用）

| mode          | chunk 里是什么                                    | 用途                          |
|---------------|---------------------------------------------------|-------------------------------|
| `values`（默认） | 完整 State                                      | 看全局                        |
| `updates`     | 只返回改动的字段                                  | **推荐**，最干净              |
| `messages`    | `(msg_chunk, metadata)` 元组                      | 拿 LLM token（你现在用的）     |
| `custom`      | 节点通过 `get_stream_writer()` 发出的自定义事件     | 进度通知                      |
| `checkpoints` | 完整 checkpoint（需要 checkpointer）              | 持久化追踪                    |
| `tasks`       | 任务 start/finish + 结果/错误（需要 checkpointer） | 任务级追踪                    |
| `debug`       | 所有信息（checkpoints + tasks + 元数据）           | 调试                          |

可以同时用多个：`stream_mode=["updates", "custom"]`

### 推荐写法（v3）

```python
stream = agent.astream_events(input, config=config, version="v3")
async for message in stream.messages:
    for token in message.text:   # 文本 token
        await ws.send_json({"type": "chat_token", "content": token, "done": False})
```

### v3 返回的 GraphRunStream

| 投影             | 迭代得到                                       | 用途                 |
|------------------|------------------------------------------------|----------------------|
| `stream.messages` | message 对象（`.text`、`.tool_calls`、`.node`） | **拿文本 token**     |
| `stream.values`   | 每步结束后的完整 State                          | 看全局状态           |
| `stream.subgraphs`| 子图事件（`.graph_name`、`.path`）              | 追踪子图             |
| `stream.output`   | 最终 State（跑完后可读）                        | 拿最终结果           |
| `stream.interrupts`| 中断信息                                      | human-in-the-loop    |

投影之间不干扰——读 `messages` 不会消耗 `values` 需要的事件。

### 和现在的对应

```python
# 现在
for chunk in agent.stream(input, stream_mode="messages"):
    msg, _meta = chunk

# 改后（v3）
stream = agent.astream_events(input, version="v3")
async for message in stream.messages:
    ...
```

### 注意事项

- `version` 不是必须的，`astream_events` 默认 v2，`astream` 默认 values
- v3 是 experimental，API 可能变；要稳定就用 v2
- 工具结果分流逻辑（`_TOOL_HANDLERS`）不变，只是从 `msg.name` 改成 `event["name"]`

## 持久化

LangGraph 提供两套互补的持久化系统：**Checkpointer**（短期/线程级）和 **Store**（长期/跨线程）。

### Checkpointer（短期记忆）

每个 thread 的图状态存成 checkpoint，实现多轮对话、human-in-the-loop、容错恢复、时间旅行。

```python
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver

# 开发用（重启丢失）
checkpointer = InMemorySaver()

# 生产用（PostgreSQL）
with PostgresSaver.from_conn_string("postgresql://...") as checkpointer:
    checkpointer.setup()  # 首次建表
    graph = builder.compile(checkpointer=checkpointer)

# 调用时传 thread_id
config = {"configurable": {"thread_id": "thread-1"}}
graph.invoke({"messages": [...]}, config)
```

| 实现 | 用途 |
|------|------|
| `InMemorySaver` / `MemorySaver` | 开发/测试，重启丢失 |
| `SqliteSaver` | 本地文件，开发用 |
| `PostgresSaver` / `AsyncPostgresSaver` | 生产，需 `setup()` 建表 |
| `MongoDBSaver` / `RedisSaver` / `OracleSaver` | 对应数据库 |

**子图自动继承**：只需在父图 `compile(checkpointer=...)`，子图不用单独配。

### Store（长期记忆）

存应用自定义数据（用户偏好、事实、共享知识），跨 thread 共享。

```python
from langgraph.store.memory import InMemoryStore

store = InMemoryStore()
graph = builder.compile(store=store)
```

在节点内通过 `Runtime` 读写：

```python
from langgraph.runtime import Runtime
from dataclasses import dataclass

@dataclass
class Context:
    user_id: str

async def call_model(state, runtime: Runtime[Context]):
    user_id = runtime.context.user_id
    namespace = (user_id, "memories")

    # 搜记忆
    memories = await runtime.store.asearch(namespace, query=state["messages"][-1].content)

    # 存记忆
    await runtime.store.aput(namespace, str(uuid.uuid4()), {"data": "User prefers dark mode"})
```

调用时传 context：

```python
graph.invoke(
    {"messages": [...]},
    config={"configurable": {"thread_id": "1"}},
    context=Context(user_id="1"),
)
```

### 管理 API

| 操作 | 方法 |
|------|------|
| 查看当前 thread 状态 | `graph.get_state(config)` |
| 查看历史 checkpoints | `list(graph.get_state_history(config))` |
| 删除 thread 全部 checkpoint | `checkpointer.delete_thread(thread_id)` |
| 时间旅行（从某 checkpoint 重放） | 拿到历史 config 后重新 invoke |
| 修改/注入历史状态 | `graph.update_state(config, values)` |

### 常见坑

| 问题 | 解决 |
|------|------|
| `thread_id` 超 255 字符（Postgres 列宽限制） | 用 UUID 或 hash |
| Checkpoint 无限增长 | 定期清理或设保留策略 |
| 子图更新父图看不到 | 子图有独立 checkpoint namespace，跨图数据用 Store |
| MemorySaver 重启丢失 | 生产必须换持久化 checkpointer |

### 和 LabAgent 的对应

- **短期记忆**（对话上下文）→ `SqliteSaver` 或 `PostgresSaver` 替换现有 `conversations.db`
- **长期记忆**（RAG 文档、用户偏好）→ `Store`（可复用现有 Chroma 做语义搜索，Store 做结构化 KV）
- **thread_id** → 对应用户会话 ID（WebSocket 连接标识）
