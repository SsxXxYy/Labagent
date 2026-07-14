"""FastAPI server wrapping the LabAgent — WebSocket streaming chat."""
import sys
import uuid
import threading
from datetime import datetime as _dt

# ponytail: Windows terminal UTF-8
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from langchain.messages import HumanMessage, AIMessage, ToolMessage


def _log(label: str, content: str, prefix: str = "│"):
    """格式化输出对话日志。ponytail: 统一前缀 + 时间戳，一眼看清对话流程。"""
    ts = _dt.now().strftime("%H:%M:%S")
    print(f"\n{'─'*60}")
    print(f"[{ts}] {label}")
    print(f"{'─'*60}")
    for line in content.split("\n"):
        print(f"  {prefix} {line}")
    print(f"{'─'*60}\n", flush=True)


def _extract_text(content) -> str:
    """ponytail: ChatAnthropic 返回 list[dict]，ChatDeepSeek 返回 str，统一成 str。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(block.get("text", "") for block in content if isinstance(block, dict))
    return str(content)


# ── LLM 通信日志：拦截所有 LLM 请求/响应 ──
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage, SystemMessage, HumanMessage as _HM, AIMessage as _AIM, ToolMessage as _TM


class LLMLogger(BaseCallbackHandler):
    """ponytail: 记录每次 LLM 调用的完整请求和响应。"""

    def on_chat_model_start(self, serialized, messages, *, run_id, parent_run_id=None, tags=None, metadata=None, **kwargs):
        lines = []
        inv = kwargs.get("invocation_params") or {}
        tools = inv.get("tools") or kwargs.get("tools") or []
        if tools:
            lines.append(f" 工具定义 ({len(tools)} 个):")
            for t in tools:
                fn = t.get("function", t) if isinstance(t, dict) else {}
                name = fn.get("name", "?") if isinstance(fn, dict) else "?"
                desc = fn.get("description", "") if isinstance(fn, dict) else ""
                lines.append(f"    {name}: {desc[:120]}{'…' if len(desc)>120 else ''}")
            lines.append("")
        lines.append(f" 消息 ({sum(len(b) for b in messages)} 条):")
        for batch in messages:
            for msg in batch:
                role = type(msg).__name__.replace("Message", "").upper()
                content = _extract_text(msg.content) if hasattr(msg, "content") else ""
                truncated = content if len(content) <= 800 else content[:800] + f"\n  … (截断，共 {len(content)} 字)"
                lines.append(f"  [{role}] {truncated}")
                tc = getattr(msg, "tool_calls", None)
                if not tc:
                    tc_kwargs = getattr(msg, "additional_kwargs", {}) or {}
                    tc = tc_kwargs.get("tool_calls") or tc_kwargs.get("tool_calls_beta")
                if tc:
                    for tc_i in (tc if isinstance(tc, list) else [tc]):
                        tc_name = tc_i.get("name") if isinstance(tc_i, dict) else getattr(tc_i, "name", "?")
                        tc_args = tc_i.get("args") if isinstance(tc_i, dict) else getattr(tc_i, "args", {})
                        args_str = str(tc_args) if not isinstance(tc_args, str) else tc_args
                        if len(args_str) > 300: args_str = args_str[:300] + "..."
                        lines.append(f"    -> tool_call: {tc_name}({args_str})")
        _log("发送给 LLM", "\n".join(lines), prefix="")

    def on_llm_end(self, response, *, run_id, parent_run_id=None, **kwargs):
        llm_out = response.llm_output or {}
        token_usage = llm_out.get("token_usage", {})
        input_t = token_usage.get("input_tokens", 0) or token_usage.get("prompt_tokens", 0)
        output_t = token_usage.get("output_tokens", 0) or token_usage.get("completion_tokens", 0)
        total_t = token_usage.get("total_tokens", 0) or (input_t + output_t)
        lines = [f"tokens -> input={input_t} output={output_t} total={total_t}"]
        for gen_list in response.generations:
            for gen in gen_list:
                msg = gen.message
                text = _extract_text(getattr(msg, "content", ""))
                if text:
                    truncated = text if len(text) <= 2000 else text[:2000] + f"\n  … (截断，共 {len(text)} 字)"
                    lines.append(f"响应内容: {truncated}")
                tc = getattr(msg, "tool_calls", None) or getattr(msg, "additional_kwargs", {}).get("tool_calls", [])
                if tc:
                    for tc_i in (tc if isinstance(tc, list) else [tc]):
                        tc_name = tc_i.get("name") if isinstance(tc_i, dict) else getattr(tc_i, "name", "?")
                        tc_args = tc_i.get("args") if isinstance(tc_i, dict) else getattr(tc_i, "args", {})
                        args_str = str(tc_args) if not isinstance(tc_args, str) else tc_args
                        if len(args_str) > 300: args_str = args_str[:300] + "..."
                        lines.append(f"tool_call: {tc_name}({args_str})")
        _log("LLM 返回", "\n".join(lines), prefix="")


def _parse_weather(content: str) -> str | None:
    """从天气工具输出中提取天气类型。ponytail: 关键词匹配，够用。"""
    for keyword, wtype in [
        ("朝霞", "sunrise"),
        ("晨曦", "sunrise"),
        ("早上", "sunrise"),
        ("早晨", "sunrise"),
        ("晚霞", "sunset"),
        ("黄昏", "sunset"),
        ("夕阳", "sunset"),
        ("傍晚", "sunset"),
        ("夜晚", "night"),
        ("晚上", "night"),
        ("黑夜", "night"),
        ("雪", "snow"),
        ("雨", "rain"),
        ("晴", "clear"),
        ("白天", "clear"),
        ("中午", "clear"),
        ("下午", "clear"),
        ("云", "cloudy"),
        ("阴", "cloudy"),
        ("雾", "cloudy"),
        ("霾", "cloudy"),
    ]:
        if keyword in content:
            return wtype
    return None

# ── 仪器命名映射 ──
# ponytail: 命名走 instrument_tools._load_inventory / _set_device_name，instrument_names.json 已废弃
from instrument_tools import _load_inventory, _set_device_name, _get_resource

def _apply_names(devices: list[dict]) -> list[dict]:
    """为设备列表补 displayName，数据源为 inventory 文件（serial-keyed）。"""
    inv = _load_inventory()
    by_addr: dict[str, tuple[str, str]] = {}
    for sn, d in inv.items():
        addr = d.get("address", "")
        if addr:
            by_addr[addr] = (sn, d.get("name", ""))
    for d in devices:
        addr = d.get("address", "")
        idn = d.get("idn", "")
        # ponytail: 优先用调用方已给的 serial（离线设备也有），address 匹配退一回、idn 解析再退一回
        sn = d.get("serial", "")
        if not sn and addr in by_addr:
            sn, _ = by_addr[addr]
        if not sn:
            parts = [p.strip() for p in idn.split(",")]
            sn = parts[2] if len(parts) >= 3 else ""
        d["serial"] = sn
        d["displayName"] = inv.get(sn, {}).get("name", "")
    return devices



@asynccontextmanager
async def lifespan(app: FastAPI):
    # 后台预热 agent，不等它完成就响应 health
    threading.Thread(target=get_agent, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_agent = None
_agent_lock = threading.Lock()


def get_agent():
    """ponytail: 延迟加载 agent，让 FastAPI 先起来，首个 WebSocket 连接时再导入。"""
    global _agent
    if _agent is None:
        with _agent_lock:
            if _agent is None:
                from agent import create_lab_agent, _SYSTEM_PROMPT
                _agent = create_lab_agent()
                _log("系统提示词", _SYSTEM_PROMPT)
    return _agent


@app.get("/health")
async def health():
    return {"status": "ok", "agent_ready": _agent is not None}


# ── 工具返回分流 ──
_SILENT_TOOLS = frozenset({"_search_documents", "list_instruments", "query_instrument", "write_instrument", "get_waveform_state"})

async def _on_weather_tool(msg, ws):
    weather_type = _parse_weather(_extract_text(msg.content))
    if weather_type:
        await ws.send_json({"type": "background", "weather": weather_type})

async def _on_list_instruments(ws):
    devices = [
        {"address": d.get("address", ""), "idn": d.get("idn", ""), "model": d.get("model", ""), "serial": sn}
        for sn, d in _load_inventory().items()
    ]
    if devices:
        await ws.send_json({"type": "instrument_state", "devices": _apply_names(devices)})

async def _on_waveform_state(msg, ws):
    import json as _json
    try:
        state = _json.loads(_extract_text(msg.content))
        devs = _apply_names([{"address": "", "idn": state.get("idn", ""), "channels": state.get("channels", [])}])
        await ws.send_json({"type": "instrument_state", "devices": devs})
    except Exception:
        pass

async def _on_rag_progress(ws):
    from rag_tools import drain_progress
    for progress_msg in drain_progress():
        await ws.send_json({"type": "chat_token", "content": f"> {progress_msg}\n", "done": False})

async def _on_text_token(msg, ws):
    text = _extract_text(msg.content) if hasattr(msg, "content") else ""
    if text:
        await ws.send_json({"type": "chat_token", "content": text, "done": False})

_TOOL_HANDLERS = {
    "get_current_weather": _on_weather_tool,
    "set_theme": _on_weather_tool,
    "list_instruments": _on_list_instruments,
    "get_waveform_state": _on_waveform_state,
    "_update_knowledge_base": _on_rag_progress,
}

async def _dispatch_tool(msg, ws):
    """根据工具名分流推送。返回是否已处理。"""
    tool_name = getattr(msg, "name", None)
    if not tool_name:
        return False
    handler = _TOOL_HANDLERS.get(tool_name)
    if handler:
        await handler(msg, ws) if tool_name != "list_instruments" else await handler(ws)
        return True
    return False


async def _handle_chat(content: str, session_id: str, ws):
    """处理一轮 chat：调 agent 流式回复，推送 token / usage。"""
    config = {"configurable": {"thread_id": session_id}, "callbacks": [LLMLogger()]}
    input_tokens = 0
    output_tokens = 0
    _log(" 用户输入", content)
    try:
        llm_call_count = 0
        for chunk in get_agent().stream(
            {"messages": [HumanMessage(content=content)]},
            config=config,
            stream_mode="messages",
        ):
            msg, _meta = chunk
            usage = getattr(msg, "usage_metadata", None) or {}
            input_tokens += usage.get("input_tokens", 0)
            output_tokens += usage.get("output_tokens", 0)
            if usage.get("input_tokens"):
                llm_call_count += 1
            handled = await _dispatch_tool(msg, ws)
            if not handled and getattr(msg, "name", None) not in _SILENT_TOOLS:
                await _on_text_token(msg, ws)
        _log("对话轮次结束", f"input_tokens={input_tokens} output_tokens={output_tokens} total={input_tokens+output_tokens}")
        await ws.send_json({"type": "chat_token", "content": "", "done": True})
        if input_tokens or output_tokens:
            await ws.send_json({"type": "usage", "input_tokens": input_tokens, "output_tokens": output_tokens, "total_tokens": input_tokens + output_tokens})
    except Exception as e:
        await ws.send_json({"type": "error", "content": f"Agent 错误: {e}"})


async def _handle_rename(data, ws):
    serial = data.get("serial", "")
    name = data.get("name", "")
    if not serial:
        return
    _set_device_name(serial, name)
    devices = [
        {"address": d.get("address", ""), "idn": d.get("idn", ""), "model": d.get("model", ""), "serial": sn}
        for sn, d in _load_inventory().items()
    ]
    if devices:
        await ws.send_json({"type": "instrument_state", "devices": _apply_names(devices)})


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    session_id = uuid.uuid4().hex
    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type")

            if msg_type == "instrument_rename":
                await _handle_rename(data, ws)
            elif msg_type == "clear":
                get_agent().checkpointer.delete_thread(session_id)
                session_id = uuid.uuid4().hex
                await ws.send_json({"type": "cleared"})
            elif msg_type == "chat":
                content = data.get("content", "").strip()
                if content:
                    await _handle_chat(content, session_id, ws)
                else:
                    await ws.send_json({"type": "error", "content": "消息为空"})
            else:
                await ws.send_json({"type": "error", "content": f"未知消息类型: {msg_type}"})
    except WebSocketDisconnect:
        pass


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=8000, reload=True)
