"""LabAgent — LangGraph Agent (StateGraph 显式图)"""
import os
import re
import json
import warnings
from pathlib import Path

# 过滤 pyvisa zeroconf 警告
warnings.filterwarnings("ignore", message=".*zeroconf.*")

from dotenv import load_dotenv
load_dotenv()

from functools import partial
from typing import Annotated, TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langgraph.types import Command
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import ToolNode, tools_condition, InjectedState
from langchain_core.tools import InjectedToolCallId
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage
from langchain.tools import tool

from langchain_deepseek import ChatDeepSeek
from langchain_openai import ChatOpenAI

# ══════════════════════════════════════════════════════════════
# State
# ══════════════════════════════════════════════════════════════
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    mode: str
    workflow: dict
    device_command: list
    run: str
    step_count: int
    dev_context: Annotated[list, add_messages]
    need_user: bool


# ══════════════════════════════════════════════════════════════
# LLM 工厂
# ══════════════════════════════════════════════════════════════
def _build_llm():
    provider = os.getenv("LLM_PROVIDER", "deepseek")
    if provider == "longcat":
        return ChatOpenAI(
            model=os.getenv("LONGCAT_MODEL", "LongCat-2.0"),
            base_url=os.getenv("LONGCAT_BASE_URL", "https://api.longcat.chat/openai"),
            api_key=os.getenv("LONGCAT_API_KEY", "not-needed"),
            temperature=0,
        )
    return ChatDeepSeek(model="deepseek-chat", temperature=0)

# ══════════════════════════════════════════════════════════════
# 工具定义
# ══════════════════════════════════════════════════════════════
_INVENTORY_PATH = Path(__file__).parent / "devices" / "devices_inventory.json"
_DOCS_DIR = Path(__file__).parent.parent / "Documents"
_WORKFLOW_DIR = Path(__file__).parent.parent / "Workflow"


def _load_folder_indices(folder: str | Path, pattern: str = "*.md", recursive: bool = False) -> str:
    """遍历 folder 下匹配 pattern 的文件，提取 YAML frontmatter 并格式化返回。
    无 frontmatter 或读取失败的文件静默跳过。"""
    folder = Path(folder)
    if not folder.is_dir():
        return f"目录不存在：{folder}"

    files = sorted(folder.rglob(pattern)) if recursive else sorted(folder.iterdir())

    parts = []
    for f in files:
        if not f.is_file():
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except Exception:
            continue
        m = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
        if not m:
            continue
        display_name = f.relative_to(folder) if recursive else f.name
        parts.append(f"=== {display_name} ===\n{m.group(1).strip()}")

    return "\n\n".join(parts) if parts else f"未找到带 YAML frontmatter 的 {pattern} 文件"

@tool
def load_workflow(mode: str, run: str, md_files: str = "", json_files: str = "", supplement: str = "", tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    """当用户要求执行仪器工作流 、设备控制流程和询问设备相关操作时调用。至少传入supplement
    mode: 模式名（如 "workflow"）。
    run: 执行方式（"llm" 由 LLM 决策生成指令 / "script" 跑外部 py 脚本 / "idle" 空闲）。
    md_files: 工作流文件名，逗号分隔（可选）。
    json_files: 信息文件文件名，逗号分隔（可选）。
    supplement: 用户操作说明（可选）。
    返回 Command 更新 state：mode + run + workflow（只存文件名，不读内容）。"""
    return Command(update={
        "mode": mode,
        "run": run,
        "workflow": {
            "md": md_files.strip(),
            "json": json_files.strip(),
            "supplement": supplement.strip(),
        },
        "messages": [ToolMessage(content="工作流已加载", tool_call_id=tool_call_id)],
    })

@tool
def get_connected_devices() -> str:
    """扫描并返回当前通过 VISA 连接的所有仪器设备。
    当用户询问"连了什么设备"、"有哪些仪器"、"某某设备是否在线"时调用。
    同时更新 devices_inventory.json，保留用户自定义的设备重命名。
    原封不动返回工具输出内容，不需要总结，不需要提供任何额外信息。
    """
    import pyvisa
    rm = pyvisa.ResourceManager("@py")
    resources = rm.list_resources()

    seen_prefix: dict[str, str] = {}
    for addr in resources:
        prefix = "::".join(addr.split("::")[:4])
        if prefix not in seen_prefix or len(addr) < len(seen_prefix[prefix]):
            seen_prefix[prefix] = addr

    old_inventory: dict = {}
    try:
        with open(_INVENTORY_PATH, "r", encoding="utf-8") as f:
            old_inventory = json.load(f)
    except Exception:
        pass

    online_devices: list[dict] = []
    idn_map: dict[str, str] = {}
    for addr in sorted(seen_prefix.values()):
        try:
            dev = rm.open_resource(addr)
            idn = dev.query("*IDN?").strip()
        except Exception:
            continue
        parts = [p.strip() for p in idn.split(",")]
        model = parts[1] if len(parts) >= 2 else ""
        serial = parts[2] if len(parts) >= 3 else ""
        if not serial:
            continue
        old = old_inventory.get(serial, {})
        online_devices.append({
            "model": model, "serial": serial, "address": addr,
            "name": old.get("name", ""),
        })
        idn_map[addr] = idn

    new_inventory: dict = {}
    for d in online_devices:
        new_inventory[d["serial"]] = {
            "model": d["model"], "address": d["address"],
            "idn": idn_map.get(d["address"], ""), "name": d["name"],
        }
    for serial, info in old_inventory.items():
        if serial not in new_inventory:
            new_inventory[serial] = {
                "model": info.get("model", ""), "address": "",
                "idn": "", "name": info.get("name", ""),
            }
    _INVENTORY_PATH.parent.mkdir(exist_ok=True)
    with open(_INVENTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(new_inventory, f, ensure_ascii=False, indent=2)

    if not online_devices:
        content = "当前没有检测到任何已连接的仪器设备。"
    else:
        lines = [f"当前共 {len(online_devices)} 个设备在线："]
        for i, d in enumerate(online_devices, 1):
            label = d["name"] if d["name"] else d["model"]
            lines.append(f"  {i}. {label}")
        content = "\n".join(lines)
    return content

@tool
def load_workflow_doc(filename: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    """加载 workflow 文档内容（.md 工作流 / .json / 其他文本）。
    当上下文中没有所需文档时调用，传入文件名（如 xxx.md 或 xxxx.json）。
    返回 Command，dev_context 追加 ToolMessage，供 devllm 下一轮决策使用。"""
    if not filename:
        return Command(update={"dev_context": [ToolMessage(content="错误：未指定文件名", tool_call_id=tool_call_id)]})
    path = _DOCS_DIR / filename.strip()
    if not path.is_file():
        return Command(update={"dev_context": [ToolMessage(content=f"错误：文件不存在 {filename}", tool_call_id=tool_call_id)]})
    content = path.read_text(encoding="utf-8")
    return Command(update={"dev_context": [ToolMessage(content=content, tool_call_id=tool_call_id)]})

@tool
def load_all_doc_indices(tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    """遍历 Documents/ 下所有 .md 文件，返回每份仪器说明的 YAML frontmatter（目录/索引）。
    当需要了解有哪些仪器文档可用、或需要查找某个指令在哪个文件的哪一行时调用。"""
    content = _load_folder_indices(_DOCS_DIR)
    return Command(update={"dev_context": [ToolMessage(content=content, tool_call_id=tool_call_id)]})


@tool
def load_workflow_indices() -> str:
    """遍历 Workflow/ 下所有 .md 文件，返回每个工作流的 YAML frontmatter（目录/索引）。
    当需要了解有哪些可用工作流、或查找某个工作流的参数和描述时调用。"""
    return _load_folder_indices(_WORKFLOW_DIR, recursive=True)

@tool
def read_doc_lines(filename: str, lines: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    """读取仪器说明文件的指定行区间，加载到上下文。
    filename: 文件名（如 xxx.md）
    lines: 行区间（如 23-36）"""
    path = _DOCS_DIR / filename.strip()
    if not path.is_file():
        return Command(update={"dev_context": [ToolMessage(content=f"文件不存在：{filename}", tool_call_id=tool_call_id)]})

    try:
        s, e = lines.split("-")
        s, e = int(s), int(e)
    except ValueError:
        return Command(update={"dev_context": [ToolMessage(content="行区间格式错误，应为 23-36", tool_call_id=tool_call_id)]})

    all_lines = path.read_text(encoding="utf-8").splitlines()
    s = max(1, s)
    e = min(len(all_lines), e)
    content = f"[{filename}:{s}-{e}]\n" + "\n".join(all_lines[s - 1 : e])
    return Command(update={"dev_context": [ToolMessage(content=content, tool_call_id=tool_call_id)]})

@tool
def submit_device_commands(commands_json: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    """提交设备指令。commands_json: JSON 字符串，格式 [{"address": "VISA地址", "command": "SCPI指令"}]。
    解析后写入 state["device_command"]，供 instrument 节点执行。"""
    commands = json.loads(commands_json.strip())
    return Command(update={
        "device_command": commands,
        "dev_context": [ToolMessage(content=f"已提交 {len(commands)} 条指令", tool_call_id=tool_call_id)],
    })

@tool
def output_summary(summary: str, tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    """将工作流执行摘要添加到主对话中，使用户可见。

    以下场景应调用此工具向用户汇报：
    - 阶段进展：完成一个关键步骤后（如文档加载完成、指令提交成功），汇报当前进度。
    - 检索结果：找到仪器指令或文档内容后，说明检索到了什么、下一步做什么。
    - 工作流结束：所有指令执行完毕后，总结执行结果（成功/失败、完成了什么）。

    summary: LLM 生成的摘要文本，面向用户可读，应简洁明了。
    """
    return Command(update={
        "messages": [AIMessage(content=summary)],
        "dev_context": [ToolMessage(content="已输出摘要", tool_call_id=tool_call_id)],
    })

@tool
def finish_workflow(tool_call_id: Annotated[str, InjectedToolCallId] = "") -> Command:
    """标记工作流完成，退出设备控制模式。

    当所有操作已完成、无需继续执行指令时调用。
    调用后 run 被置空，工作流结束，路由回主对话。
    """
    return Command(update={
        "run": "",
        "mode": "chat",
        "dev_context": [ToolMessage(content="工作流已完成", tool_call_id=tool_call_id)],
    })

# 工具分组
CHAT_TOOLS = [load_workflow, get_connected_devices, load_workflow_indices]
DEVLLM_TOOLS = [load_workflow_doc, load_all_doc_indices, read_doc_lines, submit_device_commands, output_summary, finish_workflow]

# ══════════════════════════════════════════════════════════════
# System Prompts
# ══════════════════════════════════════════════════════════════
_CHAT_PROMPT = """你是实验室智能体。
规则：
- 尽量使用工具获取信息，不要自己编造
- 用户要求控制设备、执行仪器操作、运行工作流和询问设备相关操作时，使用 load_workflow 工具。
- 有工作流文件传文件名，没有文件只传用户需求（supplement）即可进入设备控制模式，devllm 会根据用户需求判断如何操作。
- 用户询问当前连接的设备时，使用 get_connected_devices 工具
- 遇到不确定的事情，如实说明，不要猜测
"""

_DEVLLM_PROMPT = """你是设备控制子 agent。根据工作流文件或用户的口头需求，判断用户意图并执行。

注意：不一定有工作流文件。用户可能直接说"输出一个正弦波"或"测量电压"，你需要根据用户描述判断如何操作。

意图判断：
- 操作问题：用户要求执行具体操作（如输出信号、测量、配置设备）。需要查找指令并提交执行。
- 询问问题：用户询问信息（如"支持哪些命令"、"某参数是什么意思"）。检索文档后直接回答，无需提交指令。

工作流程（仅操作问题适用）：
1. 有工作流文件但上下文中没有时，调 load_workflow_doc 工具加载。没有工作流文件则跳过。
2. 可以用 load_all_doc_indices 工具加载所有仪器指令说明的目录，然后用 read_doc_lines 工具去对应文件行区间找需要的指令。
3. 找到指令后，调 submit_device_commands 工具提交指令列表。
4. 在关键节点（阶段完成、检索到结果、工作流结束）调 output_summary 工具向用户汇报。
5. 所有操作完成后，调 finish_workflow 工具结束工作流。

重要：
- 不要输出纯文本指令，所有指令通过 submit_device_commands 工具提交。
- 只在有指令需要执行时才调 submit_device_commands。询问问题无需提交。
- 提交格式：commands 是 list，每项 {"address": "VISA 地址", "command": "SCPI 指令"}。"""

# ══════════════════════════════════════════════════════════════
# 节点函数
# ══════════════════════════════════════════════════════════════
llm = _build_llm()

def router_node(state: AgentState):
    """路由节点：根据 mode 和最后消息类型决定走向"""
    return {}

def chat_llm(state: AgentState):
    messages = [SystemMessage(content=_CHAT_PROMPT)] + state["messages"]
    response = llm.bind_tools(CHAT_TOOLS).invoke(messages)
    return {"messages": [response]}

def dev_llm(state: AgentState):
    wf = state.get("workflow") or {}
    parts = [_DEVLLM_PROMPT]
    if wf.get("md"):
        parts.append(f"工作流文档：{wf['md']}")
    if wf.get("json"):
        parts.append(f"信息文件：{wf['json']}")
    if wf.get("supplement"):
        parts.append(f"用户需求：{wf['supplement']}")
    history = [SystemMessage(content="\n".join(parts))] + state.get("dev_context", [])
    resp = llm.bind_tools(DEVLLM_TOOLS).invoke(history)
    return {"dev_context": [resp]}

def dev(state: AgentState):
    """设备控制入口节点"""
    return {}

def route_dev(state: AgentState):
    """路由函数：根据状态决定进入 instrument、dev_llm 还是结束"""
    if state.get("device_command"):
        return "instrument"
    if state.get("run") == "llm":
        return "dev_llm"
    return "router"

def instrument(state: AgentState) -> dict:
    import pyvisa
    rm = pyvisa.ResourceManager("@py")
    for cmd in state.get("device_command", []):
        dev = rm.open_resource(cmd["address"])
        if cmd["command"].endswith("?"):
            dev.query(cmd["command"])
        else:
            dev.write(cmd["command"])
    return {"device_command": [], "run": ""}

# ══════════════════════════════════════════════════════════════
# 路由函数
# ══════════════════════════════════════════════════════════════
def route_after_chatllm_tools(state: AgentState):
    wf = state.get("workflow") or {}
    if wf.get("md") or wf.get("json") or wf.get("supplement"):
        return "dev"
    return "chat_llm"

def route_after_router(state: AgentState):
    """路由函数：根据 mode 和最后消息类型决定走向"""
    mode = state.get("mode", "chat")
    messages = state.get("messages", [])
    last_msg = messages[-1] if messages else None

    # workflow 模式 → dev
    if mode == "workflow":
        return "dev"

    # 最后一条是 HumanMessage → 继续聊天
    if last_msg and last_msg.type == "human":
        return "chat_llm"

    # 其他情况 → 结束
    return END
# ══════════════════════════════════════════════════════════════
# ToolNode
# ══════════════════════════════════════════════════════════════
chatllm_tools = ToolNode(CHAT_TOOLS)
dev_tools = ToolNode(DEVLLM_TOOLS, messages_key="dev_context")

# ══════════════════════════════════════════════════════════════
# 图编译
# ══════════════════════════════════════════════════════════════
def create_lab_agent():
    checkpointer = MemorySaver()

    graph = StateGraph(AgentState)
    graph.add_node("chat_llm", chat_llm)
    graph.add_node("router", router_node)
    graph.add_node("chatllm_tools", chatllm_tools)
    graph.add_node("dev", dev)
    graph.add_node("dev_llm", dev_llm)
    graph.add_node("dev_tools", dev_tools)
    graph.add_node("instrument", instrument)

    graph.add_edge(START, "router")
    graph.add_edge("instrument", "dev")
    graph.add_edge("chatllm_tools", "chat_llm")
    graph.add_edge("dev_tools", "dev_llm")

    graph.add_conditional_edges("router", route_after_router, {"chat_llm": "chat_llm", "dev": "dev", END: END})
    graph.add_conditional_edges("chat_llm", tools_condition, {"tools": "chatllm_tools", END: "router"})
    graph.add_conditional_edges("dev", route_dev, {"instrument": "instrument", "dev_llm": "dev_llm", "router": "router"})
    graph.add_conditional_edges("dev_llm", partial(tools_condition, messages_key="dev_context"), {"tools": "dev_tools", END: "dev"})

    return graph.compile(checkpointer=checkpointer)  

# 单例
_agent = None

def get_agent():
    global _agent
    if _agent is None:
        _agent = create_lab_agent()
    return _agent
