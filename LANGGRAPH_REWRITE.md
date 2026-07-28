# LangGraph 架构迁移 — 改写清单

> 目标：把 `agent.py` 的 `create_react_agent` 换成显式 `StateGraph`，为 workflow / human-in-the-loop 铺路。
> 只列**要改写的代码**，不动行为，不添新功能。

**文件**: `Script/agent.py`

---

## 1. State + LLM 工厂

现在：
```python
agent = create_agent(model=llm, tools=[...], checkpointer=checkpointer, system_prompt=_SYSTEM_PROMPT)
```

改后：

```python
import json
from pydantic import BaseModel, Field, ValidationError
from typing import Annotated, Literal, Optional, TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.types import Command

# ── State ──
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    mode: str                                 # "chat" | "workflow"
    workflow: dict                            # {"md": "...", "supplement": "..."}
    device_command: list                      # [{"address": "...", "command": "..."}]
    run: str                                  # "script" | "llm" | "idle"
    step_count: int
    dev_context: Annotated[list, add_messages] # workflow 级短记忆（追加 reducer），退出 workflow 时清空
    need_user: bool

# ── LLM 工厂 ──
def _build_llm(model_name: str):
    """构造 LLM 实例。chat 和 devllm 共用同一个实例，靠 messages 隔离上下文。"""
    provider = os.getenv("LLM_PROVIDER", "deepseek")
    if provider == "longcat":
        api_key = os.getenv("LONGCAT_API_KEY", "not-needed")
        return ChatAnthropic(
            model=os.getenv("LONGCAT_MODEL", "LongCat-2.0"),
            base_url=os.getenv("LONGCAT_BASE_URL", "https://api.longcat.chat/anthropic"),
            api_key=api_key,
            default_headers={"Authorization": f"Bearer {api_key}"},
            temperature=0,
        )
    return ChatDeepSeek(model=model_name, temperature=0)
```

---

## 2. 图编译（`create_lab_agent`）

```python
def create_lab_agent(model_name: str = "deepseek-chat"):
    llm = _build_llm(model_name)  # 一个实例，chat/devllm 共用

    # checkpointer 构造不变
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Memory", "conversations.db")
    conn = sqlite3.connect(db_path, check_same_thread=False)
    checkpointer = SqliteSaver(conn)

    graph = StateGraph(AgentState)
    graph.add_node("chat_llm", chat_llm_node)
    graph.add_node("chatllm_tools", chatllm_tools)
    graph.add_node("device_control", device_control)
    graph.add_node("dev_llm", dev_llm_node)
    graph.add_node("devllm_tools", devllm_tools)
    graph.add_node("instrument", instrument)

    graph.add_edge(START, "chat_llm")
    graph.add_edge("instrument", "device_control")                  # 固定：硬件跑完回路由

    graph.add_conditional_edges("chat_llm", tools_condition, {
        "tools": "chatllm_tools",
        END: END,
    })
    graph.add_conditional_edges("chatllm_tools", route_after_chatllm_tools, {
        "device_control": "device_control",                          # workflow 有内容 → 进设备子图
        "chat_llm": "chat_llm",                                      # 普通工具 → 回 LLM 继续
    })
    graph.add_conditional_edges("dev_llm", tools_condition, {
        "tools": "devllm_tools",
        END: "device_control",
    })
    graph.add_conditional_edges("devllm_tools", route_after_devllm_tools, {
        "dev_llm": "dev_llm",                                       # load_workflow_doc → 继续决策
        "device_control": "device_control",
    })

    return graph.compile(checkpointer=checkpointer)
```

**ponytail**: `device_control` 返回 `Command.goto` 跳内部节点，不需要 `add_conditional_edges`——goto 本身就是路由。`devllm_tools` 按工具名分两条边（load_workflow_doc 回 devllm 循环，其他出 devllm 进 device_control）。

---

## 3. `chat_llm` 节点

```python
from langgraph.prebuilt import tools_condition

def chat_llm(state: AgentState):
    messages = [SystemMessage(content=_SYSTEM_PROMPT)] + state["messages"]
    response = llm.invoke(messages)  # 一个实例，靠 messages 隔离上下文
    return {"messages": [response]}
```

**ponytail**: `chat_llm` 只做"调 LLM → 追加 AIMessage"，纯聊天。`DeviceCommand` 解析逻辑已删除——chat_llm 不连 device_control，解析出 mode/workflow/device_command 也没人消费。设备子图由工具返回的字典更新 state 后路由进入。边用内置 `tools_condition`（有 tool_calls → chatllm_tools，无 → END），不写自定义路由函数。

### `load_workflow` 工具（chat_llm 可调用）

```python
@tool
def load_workflow(mode: str, md_files: str, json_files: str = "", supplement: str = "") -> dict:
    """加载 workflow。当用户要求执行仪器工作流 / 设备控制流程时调用。
    mode: 模式名（如 "workflow"）。
    md_files: 规范文档文件名，逗号分隔（如 "DG.md,ASG24100.md"）。
    json_files: 配置文件文件名，逗号分隔（可选）。
    supplement: 用户额外说明（可选）。
    返回 dict 更新 state：mode + workflow（只存文件名，不读内容）。"""
    return {
        "mode": mode,
        "workflow": {
            "md": md_files.strip(),
            "json": json_files.strip(),
            "supplement": supplement.strip(),
        },
    }
```

**ponytail**: chat_llm 可调的 workflow 入口工具。LLM 判断用户要跑设备流程时显式调用，传模式名 + 文件名，返回字典更新 state。`workflow` 字典只存文件名——文件内容加载由 devllm 子图的 `load_workflow_doc` 工具按需做。`chat_llm` 节点本身不连 device_control，工具只改状态，路由由 `route_after_chatllm_tools` 按 state 判断。

### `route_after_chatllm_tools` 路由

```python
def route_after_chatllm_tools(state: AgentState):
    """chatllm_tools 后的两路分支：workflow 有内容 → device_control；否则 → 回 chat_llm。"""
    wf = state.get("workflow") or {}
    if wf.get("md") or wf.get("json"):
        return "device_control"
    return "chat_llm"
```

**ponytail**: 工具执行完看 state 里 `workflow` 是否有内容。`load_workflow` 工具写了 `workflow.md`/`.json` → 进设备子图；普通工具（set_theme 等）没写 workflow → 回 chat_llm 继续对话。

---

## 4. `device_control` 节点

```python
def device_control(state: AgentState) -> Command:
    """条件边节点：看 device_command 有无决定跳 instrument 还是 devllm。

    有指令 → instrument（送硬件执行）
    无指令 → devllm（调 LLM 子 agent 决策生成新指令）
    """
    if state.get("device_command"):
        return Command(goto="instrument")
    return Command(goto="devllm")
```

**ponytail**: 纯路由节点，不调 LLM、不执行硬件。`script_exec` 分支等实现脚本执行节点时再加。

---

## 5. `devllm` 节点 + `devllm_tools` + 路由

```python
from langchain.messages import SystemMessage
from langgraph.prebuilt import ToolNode, tools_condition

DEVLLM_TOOLS = [load_workflow_doc, submit_device_commands]
devllm_tools = ToolNode(DEVLLM_TOOLS)

def dev_llm(state: AgentState) -> dict:
    """隔离子 agent：不拼 state["messages"]，上下文只有 workflow + dev_context。"""
    wf = state.get("workflow") or {}
    parts = [
        "你是设备控制子 agent。根据规范与用户需求，生成要执行的 SCPI 指令列表。",
        "需要规范文档但上下文中没有时，调 load_workflow_doc 工具加载。",
        "决策完成后，调 submit_device_commands 工具提交指令列表（入参 commands 是 list，每项 {\"address\": \"VISA 地址\", \"command\": \"SCPI 指令\"}）。",
        "不要输出纯文本指令，必须通过 submit_device_commands 工具提交。",
    ]
    if wf.get("md"):
        parts.append(f"工作流文档：{wf['md']}")
    if wf.get("json"):
        parts.append(f"信息文件：{wf['json']}")
    if wf.get("supplement"):
        parts.append(f"用户需求：{wf['supplement']}")

    bound_llm = llm.bind_tools(DEVLLM_TOOLS)  # 与 chat_llm_node 共用实例
    history = [SystemMessage(content="\n".join(parts))] + state.get("dev_context", [])
    resp = bound_llm.invoke(history)
    return {"dev_context": [resp]}

def route_after_devllm(state: AgentState):
    """dev_llm 后的两路分支：有工具调用 → devllm_tools；无 → 回 device_control。"""
    last = state["messages"][-1]
    tool_calls = getattr(last, "tool_calls", None) or []
    if tool_calls:
        return "tools"
    return "device_control"

def route_after_devllm_tools(state: AgentState):
    """devllm_tools 后的两路分支：看 device_command 有无决定下一步。

    有指令 → device_control（device_control 看到有内容会跳 instrument 执行）
    无指令 → 回 dev_llm 继续决策（如刚加载完文档，需要进一步推理）
    """
    if state.get("device_command"):
        return "device_control"
    return "dev_llm"

```

**ponytail**: `dev_llm` 不拼 `state["messages"]`，上下文只有 workflow + `dev_context`，与 chat 对话记忆完全隔离。`bound_llm = llm.bind_tools(DEVLLM_TOOLS)` 与 `chat_llm` 共用实例，靠不同 messages 隔离上下文。`route_after_devllm_tools` 不按工具名路由——只看 `device_command` 有无：`submit_device_commands` 写了指令 → 出 dev_llm；`load_workflow_doc` 没写指令 → 回 dev_llm 继续决策。`DEVLLM_TOOLS` 与 chat 的 `TOOLS` 完全隔离。

---

## 6. `load_workflow_doc` 工具

```python
from langchain.messages import ToolMessage

@tool
def load_workflow_doc(filename: str) -> dict:
    """加载 workflow 文档内容（.md 规范 / .json  / 其他文本）。
    当上下文中没有所需文档时调用，传入文件名（如 DG.md 或 config.json）。
    返回 dict，dev_context 键追加 ToolMessage 进状态，供 devllm 下一轮决策使用。"""
    if not filename:
        return {"dev_context": [ToolMessage(content="错误：未指定文件名", name="load_workflow_doc")]}
    base = os.path.join(os.path.dirname(__file__), "..", "Documents")
    path = os.path.join(base, filename.strip())
    if not os.path.isfile(path):
        return {"dev_context": [ToolMessage(content=f"错误：文件不存在 {filename}", name="load_workflow_doc")]}
    with open(path, encoding="utf-8") as f:
        content = f.read()
    return {"dev_context": [ToolMessage(content=content, name="load_workflow_doc")]}
```

**ponytail**: devllm 专用，按文件名读 `Documents/` 下的文档（.md / .json / 其他）。返回 dict → 追加 reducer 把 ToolMessage 写进 `dev_context` → devllm 下一轮能看到文档内容。

---

## 6.1 `load_all_doc_indices` 工具

```python
import os, re
from langchain.messages import ToolMessage

DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Documents")

@tool
def load_all_doc_indices() -> dict:
    """遍历 Documents/ 下所有 .md 文件，返回每份仪器说明的 YAML frontmatter。"""
    if not os.path.isdir(DOCS_DIR):
        return {"dev_context": [ToolMessage(content="文档目录不存在", name="load_all_doc_indices")]}

    parts = []
    for fname in sorted(os.listdir(DOCS_DIR)):
        if not fname.endswith(".md"):
            continue
        with open(os.path.join(DOCS_DIR, fname), "r", encoding="utf-8") as f:
            text = f.read()
        match = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
        if not match:
            continue
        parts.append(match.group(1).strip())

    content = "\n---\n".join(parts)
    return {"dev_context": [ToolMessage(content=content, name="load_all_doc_indices")]}
```

**ponytail**: devllm 专用，一次性注入全部文档的 YAML 目录到 dev_context。假设 Documents/ 下所有 .md 都有 YAML frontmatter。返回 ToolMessage 格式，与 `load_workflow_doc` 一致，LangGraph 自动追加到 dev_context。

---

## 6.2 `read_doc_lines` 工具

```python
@tool
def read_doc_lines(filename: str, lines: str) -> dict:
    """读取仪器说明文件的指定行区间，加载到上下文。
    filename: 文件名（如 DG.md）
    lines: 行区间（如 23-36）"""
    path = os.path.join(DOCS_DIR, filename)
    if not os.path.isfile(path):
        return {"dev_context": [ToolMessage(content=f"文件不存在：{filename}", name="read_doc_lines")]}

    try:
        s, e = lines.split("-")
        s, e = int(s), int(e)
    except ValueError:
        return {"dev_context": [ToolMessage(content="行区间格式错误，应为 23-36", name="read_doc_lines")]}

    with open(path, "r", encoding="utf-8") as f:
        all_lines = f.read().splitlines()

    s = max(1, s)
    e = min(len(all_lines), e)
    content = "\n".join(all_lines[s-1:e])

    return {"dev_context": [ToolMessage(content=f"[{filename}:{s}-{e}]\n{content}", name="read_doc_lines")]}
```

**ponytail**: devllm 专用，按文件名 + 行区间读取文档片段。LLM 从 `load_all_doc_indices` 拿到目录后，判断目标指令在哪个文件的哪一行，调此工具取片段。

**拿段落的方法**：按行号直接切片（`all_lines[s-1:e]`）。行号来自 YAML frontmatter 的 `sections` 字段（如 `'## 11. :SOURce 命令子系统': 1004`），LLM 拿到行号后传 `lines="1004-1050"` 即可。

---

## 7. `submit_device_commands` 工具

```python
@tool
def submit_device_commands(commands_json: str) -> dict:
    """提交设备指令。commands_json: JSON 字符串，格式 [{"address": "VISA地址", "command": "SCPI指令"}]。
    解析后写入 state["device_command"]，供 instrument 节点执行。"""
    commands = json.loads(commands_json.strip())
    return {"device_command": commands}
```

**ponytail**: devllm 专用，**唯一的 `device_command` 写入口**。devllm 决策完调此工具，返回 dict → LangGraph reducer 覆盖 `state["device_command"]` → `device_control` 看到有内容 → 跳 `instrument` 执行。提示词约束"纯 JSON 不包 markdown"，所以不剥代码块。

---

## 8. `instrument` 节点

```python
import pyvisa

_rm = pyvisa.ResourceManager("@py")

def instrument(state: AgentState) -> dict:
    """按地址发送指令到设备。query 指令（结尾 ?）读响应，其他写。执行完清空 device_command 防死循环。"""
    for cmd in state.get("device_command", []):
        dev = _rm.open_resource(cmd["address"])
        if cmd["command"].endswith("?"):
            dev.query(cmd["command"])
        else:
            dev.write(cmd["command"])
    return {"device_command": []}
```

**ponytail**: 确定性硬件 I/O 节点，不调 LLM。`endswith("?")` 区分 query/write。执行完清空 `device_command` → `device_control` 看到空 → 跳 devllm 继续决策。资源管理器单例复用，不开每条指令重连。

---

## 9. 删掉什么

| 旧代码 | 原因 |
|---|---|
| `_try_parse_dict`（`ast.literal_eval` 猜格式） | 被 `DeviceCommand.model_validate` 替代 |
| `get_device_spec` 工具 | 不再需要——workflow/chat 模式由 `DeviceCommand` Pydantic 契约隐式约束，不需要单独工具教 LLM 格式 |
| "两种模式对比" 表 | 契约统一后 workflow/chat 只是 `mode` 字段值，不再需要对比表 |

---

## 10. 流式传输

> 已迁移到 [`SERVER_REWRITE.md`](SERVER_REWRITE.md)。`astream_events` v3 的事件分流逻辑见 `chat_handler.py` 代码，事件 → 推送器映射见 `push_handlers.py`。

**关键映射**（`stream_mode="messages"` → `astream_events` v3）：

| 现在 | 改后 |
|---|---|
| `msg, _meta = chunk` | `event["event"]` 过滤 |
| `msg.usage_metadata` | `on_chat_model_end` 的 `output.usage_metadata` |
| `msg.name` 判工具名 | `on_tool_end` 的 `event["name"]` |
| 循环结束 = 跑完 | 流耗尽 |

**ponytail**: v3 是 experimental，要稳就降级 v2（`version="v2"` + 按 `event["type"]` 过滤）。