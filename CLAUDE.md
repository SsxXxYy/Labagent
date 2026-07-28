# CLAUDE.md

LabAgent — LangChain Agent + React 前端，通过 WebSocket 通信。

```
浏览器 (React + Vite, :5173) ──WebSocket──▶ FastAPI (:8000) ──▶ LangChain Agent
```

- **后端**：[`Script/CLAUDE.md`](Script/CLAUDE.md) — 工具、模型切换、对话记忆、天气 API
- **前端**：[`WebUI/CLAUDE.md`](WebUI/CLAUDE.md) — 组件、叠加层、Markdown 渲染、天气渐变系统
- **`.env`**: `LLM_PROVIDER`、`DEEPSEEK_API_KEY`、`LONGCAT_API_KEY`、`LONGCAT_BASE_URL`、`LONGCAT_MODEL`、`AMAP_API_KEY`、`VISA_BACKEND`
- **`Script/devices/devices_inventory.json`**: 设备库存，结构 `{serial: {model, address, idn, name}}`。由 `list_instruments` 工具自动生成/更新。**name 字段始终存在**，未命名时值为 `""`（key 不删除）

## 启动

```bash
python start.py         # 一键启动：后端 + 前端 + 浏览器，回车停止
cd Script && python server.py  # 仅后端
cd WebUI && npm run dev        # 仅前端
```

## 模型切换

`.env` 中 `LLM_PROVIDER=deepseek|longcat`。详见 `Script/CLAUDE.md`。

## 网络搜索

```bash
agent-reach doctor --json       # 检查可用后端
curl -s "https://r.jina.ai/URL" # 读取网页为 markdown
```
触发：调用 `Skill` 工具，skill 名 `agent-reach`。

## RAG 文档检索

```
Documents/*.txt, *.md, *.pdf, ...  →  RecursiveCharacterTextSplitter  →  BGE-small-zh  →  Chroma
（用户放文件）                           （1000 字/块）                     （本地 CPU）       Chroma/
```

- **Embedding**: `BAAI/bge-small-zh-v1.5`，本地运行，零 API 费用。模型缓存到 `Models/`
- **懒加载**: `rag_tools` 在 Agent 首次调用 `search_documents` 时导入，不拖 server 启动。Agent 本身也延迟加载（后台预热），health 端点 <1s 就绪
- **持久化**: `Chroma/` + `Memory/conversations.db` 落盘，重启不丢失
- **增量索引**: 对 Agent 说"更新知识库"即可，只向量化新文件，跳过已索引的
- **支持格式**: `.txt` `.md` `.json` `.csv`（内置）、`.pdf`（需 pypdf）、`.docx`（需 docx2txt）、`.html`（需 beautifulsoup4）

## LangGraph 架构（改写中）

Agent 已从 `create_react_agent` 迁移到显式 `StateGraph`。设计文档：[`LANGGRAPH_ARCHITECTURE.md`](LANGGRAPH_ARCHITECTURE.md)，改写清单：[`LANGGRAPH_REWRITE.md`](LANGGRAPH_REWRITE.md)，Server 三文件架构：[`SERVER_REWRITE.md`](SERVER_REWRITE.md)。

### 当前图结构

```
主图（chat 模式）：
START → chat_llm ──有工具调用──→ chatllm_tools ──workflow 有内容──→ device_control
              │                         │
              │                         └──workflow 为空──→ 回 chat_llm
              └──没有工具调用──→ END

设备子图（chat_llm 不直接连边，由工具返回值路由进入）：
device_control（条件边节点，返回 Command.goto）
              │
              ├──goto=instrument──→ instrument ──执行完 device_command=[]──→ 回 device_control
              │
              ├──goto=dev_llm──→ dev_llm ──有工具调用──→ devllm_tools
              │                      │                │
              │                      │                ├──load_workflow_doc → 回 dev_llm
              │                      │                └──submit_device_commands → 出 dev_llm
              │                      │
              │                      └──无工具调用──→ 回 device_control
              │
              └──goto=chat_llm──→ 退出设备子图（追加"操作已完成"提示）
```

**LLM 实例**：一个 `llm` 实例，chat 和 dev_llm 共用，靠不同 messages 列表隔离上下文。

**退出 devllm 子图**：`route_after_devllm_tools` 只看 `device_command` 有无——`submit_device_commands` 写了指令 → 出 dev_llm；`load_workflow_doc` 没写 → 回 dev_llm 继续决策。

**退出到 chat**：`device_control` 看 `run` 字段——`run="llm"` 进 dev_llm，其他（idle/script/空）回 chat_llm 并追加 AIMessage("操作已完成")。

### AgentState 字段

| 字段 | 类型 | Reducer | 用途 |
|---|---|---|---|
| `messages` | list | add_messages | 对话历史 |
| `mode` | str | 覆盖 | `"chat"` \| `"workflow"` |
| `workflow` | dict | 覆盖 | `{"md": "DG.md", "json": "config.json", "supplement": "备注"}` |
| `device_command` | list | 覆盖 | `[{"address": "...", "command": "..."}]` |
| `run` | str | 覆盖 | `"script"` \| `"llm"` \| `"idle"` — device_control 判断下一步 |
| `step_count` | int | 覆盖 | instrument 节点每执行一条 +1 |
| `need_user` | bool | 覆盖 | human-in-the-loop 暂停标记 |

### 进入 device_control

1. `device_command` 有内容 → `instrument`（送硬件执行）
2. 无指令 + `run="llm"` → `dev_llm`（LLM 决策）
3. 无指令 + 其他（idle/script/空）→ 回 `chat_llm`（退出设备子图）

### 文件结构（server 三文件）

| 文件 | 职责 |
|---|---|
| `server.py` | FastAPI + WebSocket 端点，只按 `type` 分发 |
| `chat_handler.py` | 调图 + 事件循环 + 累加 usage |
| `push_handlers.py` | 所有 `ws.send_json` 出口 + 工具分流 |

### `chat_llm` 节点分支逻辑

| LLM 返回格式 | 处理 |
|---|---|
| 有 tool_calls | 追加 AIMessage 到 messages，路由到 chatllm_tools |
| 普通文本 | 追加 AIMessage 到 messages，路由到 END |

### `chatllm_tools` → 下游路由（`route_after_chatllm_tools`）

| 条件 | 去哪 |
|---|---|
| `workflow.md` 或 `workflow.json` 或 `supplement` 有值 | `device_control`（进设备子图） |
| workflow 为空 | 回 `chat_llm`（继续对话） |

### `device_control` 节点路由

| 条件 | 去哪 |
|---|---|
| `device_command` 有内容 | `instrument`（送硬件执行） |
| 无指令 + `run="llm"` | `dev_llm`（LLM 子 agent 决策） |
| 无指令 + 其他（idle/script/空） | 回 `chat_llm`（退出设备子图，追加"操作已完成"） |

### 架构文档清单

| 文件 | 内容 |
|---|---|
| [`LANGGRAPH_ARCHITECTURE.md`](LANGGRAPH_ARCHITECTURE.md) | 图总览、节点清单、边清单、State Schema、路由函数 — 完整设计 |
| [`LANGGRAPH_REWRITE.md`](LANGGRAPH_REWRITE.md) | 改写清单：图编译 / chat_llm / chatllm_tools / load_workflow 工具 / device_control 路由 / 流式传输 / Server 架构 — 要改的代码 |
| [`SERVER_REWRITE.md`](SERVER_REWRITE.md) | Server 三文件架构：端点 / 处理器 / 推送器 — 完整代码 + 改动边界 |

## VISA 仪器控制

```
用户对话 → Agent → instrument_tools → pyvisa → 仪器设备
                                         │
            devices_inventory.json (设备库存 + 持久化命名)
```

- **后端**: `pyvisa` + `pyvisa-py`（纯 Python，无 NI-VISA 依赖）。`VISA_BACKEND=py|nivisa`
- **工具**: `list_instruments` 枚举设备、`query_instrument`/`write_instrument`/`read_instrument` SCPI 通信、`get_waveform_state` 读取波形发生器通道（返回 JSON）
- **inventory 系统**: `Script/devices/devices_inventory.json` 结构 `{serial: {model, address, idn, name}}`，serial 为 key
  - `list_instruments` → `_scan_devices()` VISA 枚举 → `_build_inventory()` 合并旧命名 → `_save_inventory()` 落盘
  - 离线设备保留命名骨架（model/name），address/idn 清空；再次上线后自动回填
  - `_resolve_device()` 按 serial 精确查 key，或按 name/address/model 前缀模糊匹配
  - `_set_device_name(serial, name)` 按 serial 直接定位写 name（空串保留 key，不删除）
- **前端**: 右侧设备面板，**仅波形发生器**（通过 idn+address 关键词匹配）显示为可拖动卡片。header 显示名：`displayName || model || idn`（重命名名 → 型号 → idn 回退），型号不可作为重命名。CH1/CH2 通道数据（频率/幅度/偏移/波形/输出状态）。通过 WebSocket `instrument_rename` 重命名
- **server.py** 推 `instrument_state` 时机：`list_instruments` / `get_waveform_state` 工具后、`instrument_rename` 处理后。推送含 `{address, idn, model, serial}`，前端据此渲染。`ws_endpoint` 已拆分为 `_handle_chat` / `_handle_rename` / `_dispatch_tool` + `_on_xxx` 推送函数

## ASG24100 数字延迟脉冲发生器

独立于 VISA 的 **Python SDK 仪器**（非 SCPI/pyvisa）。厂商：**国仪量子（合肥）技术有限公司（CIQtek）**，官网 ciqtek.com。**不是普源精电（RIGOL）**。

### SDK 结构

```
D:\PyProject\PythonSDK\              ← 原始 SDK（厂商提供）
  asglib/                            ← ctypes 封装 DLL + 函数定义
    asglib.py                        ← 全部 API 实现（CDLL 调 C++ DLL）
    x64/ASG24100_SDK_x64.dll         ← 64 位 SDK 动态库
    Win32/ASG24100_SDK_Win32.dll     ← 32 位
  asgparser/                         ← 波形脚本解析器
    script-main.exe                  ← 波形代码→机器码的解析执行器
    copy_to_appdata.bat              ← 部署 parser 到 %APPDATA%\asg24100parser\
  test.py                            ← 官方调用示例（separateTest / continuousSquareWaveTest / freeSquareWaveTest）
```

- `脚本` 和 `asglib/` + `asgparser/` **必须同目录**（DLL 内部通过 AppData 路径调 parser，脚本目录决定 DLL 加载路径）。
- 已复制 `asglib/` + `asgparser/` 到项目根 `D:\PyProject\Labagent\`，可用 `asg_init.py` / `asg_waveform.py` / `asg_free_wave.py` 直接引用。

### 波形解析器部署

DLL 调 parser 流程：
1. DLL 把波形代码写成 JSON → `%APPDATA%\asg24100parser\asgscript`
2. DLL spawn `script-main.exe`，等其执行完毕
3. DLL 读 `%APPDATA%\asg24100parser\asg_parse_temp_value` 拿解析结果

**首次使用**必须先跑 `asgparser/copy_to_appdata.bat`（以当前用户写 AppData），否则报 **-307 "Waveform analysis failed"**。已部署后仍报 -307 / **-993 "Operation Timeout"** 属 SDK/设备环境问题（session 残留、设备 busy、ARP 未就绪），非代码错误。

### 关键经验

- **设备号格式**：`"ASG24100" + 设备编号`（如 `"ASG241002324070090"`），编号由 `ASG_GetDevicesList` 返回的 `asgDev_id` 字段提供。
- **`ASG_Init()` 后必须 `time.sleep(3)`**：ARP 搜索 2s/轮，立刻调 `GetDevicesList` 会返回空。
- **设备 ID 不是连上了**：`GetDevicesList` 只返回设备清单，必须调 `ASG_ConnectDevice(devName, localIP, localMAC)` 建立会话。
- **两种波形模式**：
  - 连续方波（`CompileMode=0`）：直接配通道 `Cycle`/`HighlevelDuration`/`Delay`/`SlightDelay` → `PlaybackState=1` 输出。**稳定可靠**。
  - 自由方波（`CompileMode=1`）：`Seq_Gen`/`Square_Gen`/`ASG_SEQ` 脚本描述波形 → `ASG_DownloadWaveformCode` 下载 → 播放。需 parser 参与，偶尔超时。
- **test.py 几个错**（遇到时注意）：
  - `freeSquareWaveTest` 设了 `CompileMode=0`（应是 1）
  - `TriggerSwitch` 注释写反 —— **实际测试结论：0=内部触发，1=外部触发**（手册和 test.py 注释都写反了）
  - `ChildCard1/OutputLevel` 重复设置两次（应该是 ChildCard2 的拷贝遗漏）

### 脚本清单（项目根目录）

| 文件 | 功能 |
|------|------|
| `asg_init.py` | 初始化 SDK → 搜索 → 连接 → 返回设备号 |
| `asg_waveform.py` | 连续方波：通道 1 输出指定频宽方波 |
| `asg_free_wave.py` | 自由方波：Seq_Gen 脚本自定义序列 |

### 文档

| 文件 | 内容 |
|------|------|
| `Documents/ASG24100.md` | ASG24100 全指令参考（序列编辑 + Python SDK + 参数指令表），从用户手册提取 |
| `Documents/DG.md` | DG800/900 系列编程指南（SCPI 指令参考） |
| `ASG24100用户手册.pdf` | 原始手册（67 页，根目录，未提交 git） |

## 依赖

**Python:** `langchain`、`langchain-deepseek`、`langchain-openai`、`langchain-anthropic`、`langgraph`（v1.2.9+，`Command` 从 `langgraph.types` 导入）、`langgraph-checkpoint-sqlite`、`python-dotenv`、`fastapi`、`uvicorn`、`langchain-chroma`、`chromadb`、`langchain-community`、`langchain-text-splitters`、`sentence-transformers`、`pyvisa`、`pyvisa-py`。

**Node:** `react@18`、`react-dom@18`、`katex`、`react-markdown`、`remark-gfm`、`remark-math`、`rehype-katex`、`vite`、`tailwindcss@3`、`typescript`。
