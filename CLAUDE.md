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

**Python:** `langchain`、`langchain-deepseek`、`langchain-openai`、`langchain-anthropic`、`langgraph`、`langgraph-checkpoint-sqlite`、`python-dotenv`、`fastapi`、`uvicorn`、`langchain-chroma`、`chromadb`、`langchain-community`、`langchain-text-splitters`、`sentence-transformers`、`pyvisa`、`pyvisa-py`。

**Node:** `react@18`、`react-dom@18`、`katex`、`react-markdown`、`remark-gfm`、`remark-math`、`rehype-katex`、`vite`、`tailwindcss@3`、`typescript`。
