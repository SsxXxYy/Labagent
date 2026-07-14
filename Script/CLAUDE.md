# Script/CLAUDE.md

Python 后端：LangChain Agent + FastAPI WebSocket 服务端。

## 架构

```
FastAPI (:8000) ──▶ LangChain Agent ──▶ LLM (可切换)
                        │
                        ├── Tools: set_theme, get_current_weather, get_current_time, file_op, search_documents, update_knowledge_base, list_instruments, query_instrument, write_instrument, read_instrument, get_waveform_state
                        ├── Checkpointer: SqliteSaver → Memory/conversations.db
                        ├── RAG: Chroma + BGE-small-zh → Chroma/（增量索引）
                        └── VISA: pyvisa + pyvisa-py → 仪器设备
```

## 文件

- **`agent.py`**: 工具定义（`@tool`）+ `create_lab_agent()` 工厂函数。通过 `LLM_PROVIDER` 环境变量切换后端。RAG 工具懒加载（`_search_documents` / `_update_knowledge_base` 代理）
- **`file_tools.py`**: 文件操作工具 `file_op`，三合一（创建文件/文件夹/重命名），路径基准为 `Script/`，防目录穿越
- **`instrument_tools.py`**: VISA 仪器控制。
  - inventory 结构：`{serial: {model, address, idn, name}}`，serial 为 key。**name 字段始终存在**，未命名时值为空串 `""`（不删 key）
  - `_scan_devices()` — 原始 VISA 总线扫描，对每个地址发 *IDN?，返回 `[{address, idn, model, serial}]`。**纯硬件 I/O**，不读旧 inventory、不合并、不写盘
  - `_build_inventory(scanned)` — 拿扫描结果 + 旧 inventory 合并，返回 `{serial: {model, address, idn, name}}`。在线设备保留旧 name，离线设备保留骨架（address/idn 清空）。**不写盘**，调用方自行 `_save_inventory(result)`
  - `_resolve_device(identifier)` — 按 serial 精确查 key，或按 name/address 匹配，或按 model 前缀模糊匹配
  - `_set_device_name(serial, name)` — 按 serial 直接定位写 name 字段（空串也保留 key，不删除）
  - 工具：`list_instruments`（调 `_scan_devices` + `_build_inventory` + `_save_inventory`）、`query/write/read_instrument`（均经 `_resolve_device`）、`get_waveform_state`
- **`rag_tools.py`**: RAG 文档检索。`_BGEZhEmbeddings` 直接包 `SentenceTransformer`（绕过 `langchain_huggingface` 在 Python 3.13 + Windows 的卡死 bug）。增量索引：只向量化新文件。`_report()` 进度回调供 server 推送
- **`server.py`**: FastAPI + WebSocket，`/ws` 端点流式输出。`lifespan` 后台预热 agent，`_extract_text()` 统一 ChatDeepSeek/ChatAnthropic 的 content。`stream_mode="messages"` 流式推送。每轮对话结束推送 `usage` 消息
  - **ws_endpoint** 仅做消息 dispatch，具体逻辑拆成：`_handle_chat()`、`_handle_rename()`、`_dispatch_tool()` + `_on_xxx` 系列推送函数（天气推 `background`、仪器推 `instrument_state`、知识库推进度、其余推 `chat_token`）
  - `instrument_state` 推送时机：`list_instruments` 工具后 / `get_waveform_state` 工具后 / `instrument_rename` 处理后。推送含 `{address, idn, model, serial}`，前端据此显示
  - `_apply_names()` 从 inventory 取 name 填充 `displayName`
  - **LLM 日志**：`LLMLogger(BaseCallbackHandler)` 挂在 `config.callbacks` 上，通过 `on_chat_model_start` / `on_llm_end` 拦截每次 LLM 调用的请求和响应，打印到终端。**唯一的日志出口**（旧的 `_log_stream` / `_flush_stream` 文本累积逻辑已删除）
  - **Token 用量**：从 `msg.usage_metadata.input_tokens/output_tokens` 累加（`_handle_chat` 循环内），每轮结束通过 `ws.send_json({"type": "usage", ...})` 推给前端。`LLMLogger.on_llm_end` 读的是 `response.llm_output["token_usage"]`（LongCat 下该值为 0，字段名不匹配 Anthropic 格式；真实 token 在 chunk 的 `usage_metadata` 里）
- **`main.py`**: CLI 交互式循环（遗留，已不存在）

## 模型切换

通过 `.env` 中 `LLM_PROVIDER` 切换：

| 值 | 后端 | LangChain 类 | 环境变量 |
|-----|------|-------------|---------|
| `deepseek`（默认） | DeepSeek | `ChatDeepSeek` | `DEEPSEEK_API_KEY` |
| `longcat` | LongCat | `ChatAnthropic`（走 `api_key` + `Authorization: Bearer` header，base_url 指向 `/anthropic` 端点） | `LONGCAT_API_KEY`、`LONGCAT_BASE_URL`、`LONGCAT_MODEL`（默认 `LongCat-2.0`） |

环境变量：`LLM_PROVIDER`、`DEEPSEEK_API_KEY`、`LONGCAT_API_KEY`、`LONGCAT_BASE_URL`（如 `https://api.longcat.chat/anthropic`）、`LONGCAT_MODEL`（默认 `LongCat-2.0`）。

## 对话记忆

`SqliteSaver` → `Memory/conversations.db`（相对于 `Script/` 的 `..`）。

- **会话隔离**：每个 WebSocket 连接独立 `session_id`（`uuid`）→ `thread_id`
- **清除**：前端 `/clear` → `delete_thread(session_id)` → 新 `session_id`

## 工具

### `get_current_weather(city: str = "")` — 高德天气 API

IP 定位 → 地理编码 → 天气查询。Key：`AMAP_API_KEY`。

### `set_theme(weather: str)` — 主题切换

中文关键词→天气类型。"自动"模式调用 `get_current_weather` + `_time_to_theme()`。

### `get_current_time()` — 时间查询

### `file_op(action, path, content, target)` — 文件操作

`action`: `create_file` / `create_folder` / `rename`。

### `search_documents(query: str)` — 本地知识库搜索

BGE-small-zh 向量检索 Chroma，返回相关文档片段（仅给 Agent 内部参考，不显示在对话框）。Agent 用自己的话整合输出。找不到时 Agent 会告知"知识库中没有相关内容"。

### `update_knowledge_base()` — 更新知识库索引

增量索引：只向量化 `Documents/` 中**新文件**，跳过已索引的。进度通过 WebSocket 实时推送到对话框。支持 .txt/.md/.json/.csv/.pdf/.docx/.html。

### `list_instruments()` — 枚举 VISA 设备

调用 `_scan_devices()` 做实时 VISA 枚举，`_build_inventory()` 合并旧命名，`_save_inventory()` 落盘。输出格式：
```
发现 N 个设备：
  1. DHO814 @ TCPIP::169.254.112.67::INSTR
  2. DG852 Pro @ TCPIP::169.254.112.68::INSTR
```

### `query_instrument(address, command)` / `write_instrument(address, command)` / `read_instrument(address)` — SCPI 通信

`address` 支持自定义名/序列号/VISA 地址。均经 `_resolve_device()` 解析。

### `get_waveform_state(address)` — 波形发生器通道状态

查询 CH1/CH2 的波形类型、频率、幅度、偏移、输出状态。当波形类型为 USER/ARB 时，额外查询 `:SOUR{ch}:FUNC:ARB?` 获取内建任意波形名称（`arbName` 字段）。返回 JSON，服务端解析后推送前端卡片显示。

## WebSocket 消息协议

前后端之间的契约（dict 里 `type` 字段），由 `ws_endpoint`（读）和前端 `useWebSocket.ts`（发）共同遵守：

**前端 → 后端**（发送出口统一 `useWebSocket.ts` 的 `send()` → `ws.send(JSON.stringify(data))`）：
| type | 文件 | 携带字段 |
|---|---|---|
| `chat` | `ChatPanel.tsx` | `{content: string}` |
| `clear` | `ChatPanel.tsx` | 无 |
| `instrument_rename` | `InstrumentPanel.tsx` | `{serial, name, address}` |

**后端 → 前端**：
| type | 触发时机 | 携带字段 |
|---|---|---|
| `chat_token` | AI 文本 chunk / 结束 | `{content, done}` |
| `background` | 天气工具返回后 | `{weather: WeatherType}` |
| `instrument_state` | 仪器工具/重命名后 | `{devices: [...]}` |
| `usage` | 每轮对话结束 | `{input_tokens, output_tokens, total_tokens}` |
| `cleared` | clear 处理后 | 无 |
| `error` | 异常 | `{content}` |

## 天气解析

`server.py` `_parse_weather()`: 关键词 → WeatherType。优先级：朝霞/晨曦/早上/早晨→sunrise, 晚霞/黄昏/夕阳/傍晚→sunset, 夜晚/晚上/黑夜→night, 雪→snow, 雨→rain, 晴/白天/中午/下午→clear, 云/阴/雾/霾→cloudy。

服务端检测工具调用（`msg.name`），天气工具输出自动推送 `background` WebSocket 消息。

## 添加工具

```python
@tool
def my_tool(param: float) -> str:
    """工具描述。param: 参数说明。"""
    ...
    return result

# 加入 create_lab_agent() 的 tools 列表
```

工具间共享逻辑提取为模块级辅助函数。

## 命令

```bash
python start.py                    # 一键启动
cd Script && python server.py      # 仅后端（:8000）
cd Script && python main.py        # CLI 交互式（遗留）
```

## 依赖

`langchain`、`langchain-deepseek`、`langchain-openai`、`langchain-anthropic`、`langgraph`、`langgraph-checkpoint-sqlite`、`python-dotenv`、`fastapi`、`uvicorn`、`langchain-chroma`、`langchain-community`、`langchain-text-splitters`、`sentence-transformers`、`pyvisa`、`pyvisa-py`。

## 数据存储

```
Memory/
└── conversations.db      ← SqliteSaver 对话记忆
Chroma/                   ← Chroma 向量库（RAG 文档索引）
Models/                   ← BGE 模型缓存
Documents/                ← 知识库源文件（.txt/.md/.pdf 等）
Script/
└── devices/devices_inventory.json ← 设备库存（serial-keyed: {serial: {model, address, idn, name}}）
```

- **延迟加载**: Agent 和 RAG 工具均延迟加载，FastAPI 启动 <1s，health 端点立即可用。Agent 后台预热
- **增量索引**: `update_knowledge_base` 只向量化新文件，不重复处理已有文件
- **Python 3.13 注意**: `TOKENIZERS_PARALLELISM=false`，`_BGEZhEmbeddings` 直接包 `SentenceTransformer` 而非用 `langchain_huggingface`（`HuggingFaceEmbeddings.__init__` 在 Windows 下卡死）
- **内容适配**: `_extract_text()` 统一处理 ChatDeepSeek（`str`）和 ChatAnthropic（`list[dict]`）两种 content 返回类型
- **调试标记**: 已清理。`LLMLogger` 和 `_handle_chat` 内的 `[DEBUG]` print 行已全部删除
- **Windows 终端注意**: cmd / PowerShell 默认开启 QuickEdit 模式，点击终端会冻结后台进程（现象=卡死不输出），需按 Esc 解冻，或关掉 QuickEdit 属性
