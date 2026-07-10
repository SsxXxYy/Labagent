import os
import json
import sqlite3
from datetime import datetime
from urllib.request import urlopen, quote

from dotenv import load_dotenv
load_dotenv()

from langchain.tools import tool
from langchain.agents import create_agent
from langchain_deepseek import ChatDeepSeek
from langchain_openai import ChatOpenAI
from langchain_anthropic import ChatAnthropic
from langgraph.checkpoint.sqlite import SqliteSaver

from file_tools import file_op
from instrument_tools import list_instruments, query_instrument, write_instrument, read_instrument, get_waveform_state

# ── Tool 定义 ──

def _time_to_theme() -> str:
    """根据当前小时返回时段主题名。"""
    h = datetime.now().hour
    if 5 <= h < 8:
        return "朝霞"
    elif 8 <= h < 17:
        return "白天"
    elif 17 <= h < 20:
        return "晚霞"
    else:
        return "夜晚"


@tool
def set_theme(weather: str) -> str:
    """切换界面背景主题。weather: 晴、白天、雨、阴天、多云、雪、朝霞、晚霞、夜晚、自动。传"自动"则根据实时天气+当前时间自动选择。返回切换结果。"""
    if weather == "自动":
        result = get_current_weather("")  # ponytail: 复用已有工具，不重复造 API 调用链
        # 从 "XX当前天气：晴，温度..." 中提取天气关键词
        if "天气：" in result:
            wt = result.split("天气：")[1].split("，")[0]
        else:
            wt = ""
        if wt:
            for kw in ["雨", "雪"]:
                if kw in wt:
                    weather = kw
                    break
            else:
                for kw in ["阴", "云", "雾", "霾"]:
                    if kw in wt:
                        weather = "阴"
                        break
                else:
                    weather = _time_to_theme()  # 晴天 → 走时间段
        else:
            weather = _time_to_theme()  # API 失败 → 回退时间段
    valid = {
        "晴": "clear", "白天": "clear", "晴天": "clear", "中午": "clear", "下午": "clear",
        "雨": "rain", "雨天": "rain", "下雨": "rain",
        "阴": "cloudy", "云": "cloudy", "阴天": "cloudy", "多云": "cloudy",
        "雪": "snow", "雪天": "snow", "下雪": "snow",
        "朝霞": "sunrise", "晨曦": "sunrise", "早上": "sunrise", "早晨": "sunrise", "朝霞/早上": "sunrise",
        "晚霞": "sunset", "黄昏": "sunset", "夕阳": "sunset", "傍晚": "sunset", "晚霞/傍晚": "sunset",
        "夜晚": "night", "晚上": "night", "黑夜": "night",
    }
    wtype = valid.get(weather)
    if not wtype:
        return f"不支持的主题「{weather}」，可选：晴、白天、雨、阴天、多云、雪、朝霞、晚霞、夜晚、自动"
    return f"主题已切换为：{weather}"

@tool
def get_current_time() -> str:
    """查询当前日期和时间。返回年月日、星期、时分秒。"""
    now = datetime.now()
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    return f"当前时间：{now.year}年{now.month}月{now.day}日 {weekdays[now.weekday()]} {now.hour:02d}:{now.minute:02d}:{now.second:02d}"

@tool
def get_current_weather(city: str = "") -> str:
    """查询城市实时天气。city: 城市中文名（可选），如 北京、上海、深圳。不传则自动IP定位当前城市。返回天气描述、温度、湿度、风力。"""
    key = os.getenv("AMAP_API_KEY", "")
    if not key:
        return "错误：未配置高德天气 API Key，请设置 AMAP_API_KEY 环境变量"

    try:
        # 0) 如果没给城市名，IP 定位获取当前城市
        if not city:
            ip_url = f"https://restapi.amap.com/v3/ip?key={key}"
            ip_data = json.loads(urlopen(ip_url, timeout=5).read())
            if ip_data.get("status") != "1":
                return "错误：IP定位失败，请手动指定城市名"
            city = ip_data.get("city", "") or ip_data.get("province", "")
            if not city:
                return "错误：IP定位失败，请手动指定城市名"

        # 1) 地理编码：地名 → adcode
        geo_url = f"https://restapi.amap.com/v3/geocode/geo?key={key}&address={quote(city)}"
        geo_data = json.loads(urlopen(geo_url, timeout=5).read())
        if geo_data.get("status") != "1" or not geo_data.get("geocodes"):
            return f"错误：未找到城市「{city}」，请检查城市名"

        geo = geo_data["geocodes"][0]
        adcode = geo["adcode"]
        province = geo.get("province", "")
        city_name = geo.get("city", "")
        # ponytail: 直辖市 province 和 city 重复，如 "北京市"+"北京市"
        if not city_name or city_name == province:
            full_name = province or city
        else:
            full_name = province + city_name

        # 2) 天气查询
        weather_url = f"https://restapi.amap.com/v3/weather/weatherInfo?key={key}&city={adcode}&extensions=base"
        weather_data = json.loads(urlopen(weather_url, timeout=5).read())
        if weather_data.get("status") != "1" or not weather_data.get("lives"):
            return "错误：获取天气失败，请稍后重试"

        live = weather_data["lives"][0]
        return (
            f"{full_name}当前天气：{live['weather']}，"
            f"温度{live['temperature']}°C，"
            f"湿度{live['humidity']}%，"
            f"{live['winddirection']}风{live['windpower']}级"
        )
    except Exception as e:
        return f"天气查询失败：{e}"


@tool
def _search_documents(query: str) -> str:
    """搜索本地知识库。query: 搜索查询（关键词或自然语言问题）。返回最相关的文档片段及来源文件。"""
    from rag_tools import search_documents
    return search_documents.invoke(query)


@tool
def _update_knowledge_base() -> str:
    """更新知识库。读取 Documents/ 文件夹中的所有 .txt/.md 文件，重新切片并向量化存入 Chroma 索引。有新文档时调用。返回索引的文档块数量。"""
    from rag_tools import update_knowledge_base
    return update_knowledge_base.invoke({})


# ── Agent 创建（跟 runoob create_agent 一致）────────────────────

_SYSTEM_PROMPT = """你是实验室智能体。
规则：
- 使用工具获取信息，不要自己编造
- 用户可以问天气，使用 get_current_weather 工具查询
- 用户可以问时间，使用 get_current_time 工具查询
- 用户可以要求切换界面主题/背景，使用 set_theme 工具（可选：晴、白天、雨、阴天、多云、雪、朝霞、晚霞、夜晚、自动）
- 用户可以要求创建/重命名文件或文件夹，使用 file_op 工具
- 用户可以搜索本地知识库文档，使用 search_documents 工具。搜索结果只作为内部参考，不要直接输出原文。用自己的话总结整合，提到"根据知识库"即可。找不到就说"知识库中没有相关内容"，然后用自己的知识回答
- 用户可以要求更新知识库，使用 update_knowledge_base 工具重新索引 Documents/ 文件夹中的文档
- 用户可以控制 VISA 仪器设备，使用 list_instruments 列出设备（已命名的设备会显示自定义名称），query_instrument/write_instrument/read_instrument 的 address 参数可以传设备地址或自定义名称，get_waveform_state 读取波形发生器通道状态。回复用户时使用设备的自定义名称，让用户知道你在控制哪台设备"""

def create_lab_agent(model_name: str = "deepseek-chat"):
    """创建实验室 Agent。
    通过环境变量 LLM_PROVIDER 切换后端：
    - deepseek（默认）: ChatDeepSeek, 需 DEEPSEEK_API_KEY
    - longcat: ChatOpenAI 兼容, 需 LONGCAT_API_KEY + LONGCAT_BASE_URL
    """
    provider = os.getenv("LLM_PROVIDER", "deepseek")
    if provider == "longcat":
        api_key = os.getenv("LONGCAT_API_KEY", "not-needed")
        llm = ChatAnthropic(
            model=os.getenv("LONGCAT_MODEL", "LongCat-2.0"),
            base_url=os.getenv("LONGCAT_BASE_URL", "https://api.longcat.chat/anthropic"),
            api_key=api_key,
            default_headers={"Authorization": f"Bearer {api_key}"},
            temperature=0,
        )
    else:
        llm = ChatDeepSeek(model=model_name, temperature=0)
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Memory", "conversations.db")
    conn = sqlite3.connect(db_path, check_same_thread=False)
    checkpointer = SqliteSaver(conn)
    agent = create_agent(
        model=llm,
        tools=[set_theme, get_current_weather, get_current_time, file_op, _search_documents, _update_knowledge_base, list_instruments, query_instrument, write_instrument, read_instrument, get_waveform_state],
        checkpointer=checkpointer,
        system_prompt=_SYSTEM_PROMPT,
    )
    return agent
