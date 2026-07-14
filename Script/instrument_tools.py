"""Instrument 仪器控制工具。ponytail: pyvisa + pyvisa-py 后端，纯 Python 无 NI-VISA 依赖。"""
import json as _json
import os
from pathlib import Path as _Path

import pyvisa

from langchain.tools import tool

# ── 路径 ──
_BASE = _Path(__file__).parent

# ── 资源管理器（单例）──
_rm = None


def _get_rm():
    """懒加载 VISA 资源管理器。优先 pyvisa-py 后端，回退 NIVISA。"""
    global _rm
    if _rm is None:
        backend = "@py" if os.getenv("VISA_BACKEND", "py") == "py" else ""
        _rm = pyvisa.ResourceManager(backend)
    return _rm


def _get_resource(address: str):
    """打开指定地址的设备连接。"""
    rm = _get_rm()
    return rm.open_resource(address)


# ── 设备寻址 ──
# ponytail: 命名/地址全部走 devices_inventory.json，instrument_names.json 已废弃

def _resolve_device(identifier: str) -> str:
    """根据设备名/型号前缀/序列号/地址查找真实 VISA 地址。未匹配则原样返回（假定已是地址）。"""
    if not identifier:
        return identifier
    inv = _load_inventory()
    # 精确匹配：serial → 直接返回 address
    dev = inv.get(identifier)
    if dev:
        return dev.get("address") or identifier
    # 遍历匹配 name / address / model 前缀
    candidates: list[tuple[int, str]] = []
    for serial, d in inv.items():
        addr = d.get("address", "")
        if d.get("name") == identifier:
            return addr or identifier
        if addr and identifier in addr:
            candidates.append((2, addr))
        if d.get("model", "").upper().startswith(identifier.upper()):
            candidates.append((1, addr))
    if candidates:
        candidates.sort(key=lambda x: -x[0])
        return candidates[0][1] or identifier
    return identifier


def _set_device_name(serial: str, name: str):
    """更新设备重命名。name 为空则置空串（保留 key）。写回 inventory 文件。"""
    inv = _load_inventory()
    dev = inv.get(serial)
    if dev:
        dev["name"] = name
        _save_inventory(inv)



# ── 设备清单持久化 ──
_DEVICES_DIR = _BASE / "devices"
_INVENTORY_FILE = _DEVICES_DIR / "devices_inventory.json"


# ── 单台设备状态文件（<serial>.json）──
# ponytail: 扫到就建、已存在则跳过；初始 {}，专属工具后续往里填数据

def _init_device_state(serial: str):
    """确保 <serial>.json 存在。已存在跳过，否则写 {}。"""
    f = _DEVICES_DIR / f"{serial}.json"
    if f.exists():
        return
    try:
        f.write_text("{}", encoding="utf-8")
    except Exception:
        pass


def _load_inventory() -> dict:
    """读 devices_inventory.json。失败则返回空 dict。"""
    try:
        with open(_INVENTORY_FILE, "r", encoding="utf-8") as f:
            return _json.load(f)
    except Exception:
        return {}


def _save_inventory(data: dict):
    """写 devices_inventory.json。"""
    with open(_INVENTORY_FILE, "w", encoding="utf-8") as f:
        _json.dump(data, f, ensure_ascii=False, indent=2)


# ── 设备枚举 ──


def _scan_devices() -> list[dict]:
    """原始 VISA 总线扫描。对每个地址发 *IDN?，返回 [{address, idn, model, serial}]。

    仅做硬件 I/O，不读旧 inventory、不合并、不写盘。
    每个地址族（前 4 段）只保留最短地址。无 serial 的设备跳过。
    """
    resources = _get_rm().list_resources()
    seen: dict[str, str] = {}
    for addr in resources:
        key = "::".join(addr.split("::")[:4])
        if key not in seen or len(addr) < len(seen[key]):
            seen[key] = addr

    result: list[dict] = []
    for addr in sorted(seen.values()):
        try:
            idn = _get_resource(addr).query("*IDN?").strip()
            parts = [p.strip() for p in idn.split(",")]
        except Exception:
            idn, parts = "", []
        model = parts[1] if len(parts) >= 2 else idn
        serial = parts[2] if len(parts) >= 3 else ""
        if not serial:
            continue
        result.append({
            "address": addr,
            "idn": idn,
            "model": model,
            "serial": serial,
        })
    return result


def _build_inventory(scanned: list[dict]) -> dict[str, dict]:
    """合并扫描结果与旧 inventory，返回 {serial: {model, address, idn, name}}。

    合并规则:
    - 在线设备: 使用扫描得到的连接信息，保留旧 name
    - 离线设备（旧 inventory 中有但本次未扫到）: 保留 model/name，address/idn 清 ""

    调用方拿到返回值后自行决定是否 _save_inventory(result) 写盘。
    """
    prev = _load_inventory()
    result: dict[str, dict] = {}

    # ── 在线设备 ──
    for dev in scanned:
        serial = dev["serial"]
        old = prev.get(serial, {})
        result[serial] = {
            "model": dev["model"],
            "address": dev["address"],
            "idn": dev["idn"],
            "name": old.get("name", ""),  # ponytail: 保留旧重命名
        }

    # ── 离线设备骨架 ──
    for serial, old in prev.items():
        if serial in result:
            continue
        result[serial] = {
            "model": old.get("model", ""),
            "address": "",
            "idn": "",
            "name": old.get("name", ""),
        }

    return result


# ── Tools ──


@tool
def list_instruments() -> str:
    """列出当前已连接的仪器设备。按类型分组返回。"""
    try:
        scanned = _scan_devices()
        _save_inventory(_build_inventory(scanned))
        for d in scanned:
            _init_device_state(d["serial"])
        if not scanned:
            return "未发现仪器设备。请检查连接。"
        lines = [f"发现 {len(scanned)} 个设备："]
        for i, d in enumerate(scanned, 1):
            lines.append(f"  {i}. {d['model']} @ {d['address']}")
        return "\n".join(lines)
    except Exception as e:
        return f"枚举设备失败：{e}"


@tool
def query_instrument(address: str, command: str) -> str:
    """向仪器设备发送查询指令。address: 设备地址或自定义名称（如"我的波形发生器"）。command: SCPI 指令（如 *IDN?）。返回设备响应。"""
    try:
        dev = _get_resource(_resolve_device(address))
        return dev.query(command).strip()
    except Exception as e:
        return f"查询失败：{e}"


@tool
def write_instrument(address: str, command: str) -> str:
    """向仪器设备发送控制指令（不等待响应）。address: 设备地址或自定义名称。command: SCPI 指令（如 *RST、OUTP ON）。返回确认信息。"""
    try:
        addr = _resolve_device(address)
        dev = _get_resource(addr)
        dev.write(command)
        return f"已发送至 {addr}：{command}"
    except Exception as e:
        return f"写入失败：{e}"


@tool
def get_waveform_state(address: str) -> str:
    """读取波形发生器所有通道的当前状态。address: 设备地址或自定义名称。返回各通道的波形类型、频率、幅度、偏移、输出状态。"""
    try:
        dev = _get_resource(_resolve_device(address))
        dev.timeout = 3000
        idn = dev.query("*IDN?").strip()
        channels = []
        for ch in (1, 2):
            ch_data = {"ch": ch, "func": "-", "freq": "-", "amp": "-", "offs": "-", "output": "-"}
            try: ch_data["func"] = dev.query(f":SOUR{ch}:FUNC?").strip()
            except Exception: pass
            if ch_data["func"].upper() in ("USER", "ARB"):
                try: ch_data["arbName"] = dev.query(f":SOUR{ch}:FUNC:ARB?").strip()
                except Exception: pass
            try: ch_data["freq"] = dev.query(f":SOUR{ch}:FREQ?").strip()
            except Exception: pass
            try: ch_data["amp"] = dev.query(f":SOUR{ch}:VOLT?").strip()
            except Exception: pass
            try: ch_data["offs"] = dev.query(f":SOUR{ch}:VOLT:OFFS?").strip()
            except Exception: pass
            try: ch_data["output"] = dev.query(f":OUTP{ch}?").strip()
            except Exception: pass
            if ch_data["func"] == "-" and ch > 1:
                break
            if ch_data["func"] != "-" or ch_data["freq"] != "-":
                channels.append(ch_data)
        # ponytail: 返回 JSON，方便 server 解析推送前端
        import json
        return json.dumps({"idn": idn, "channels": channels}, ensure_ascii=False)
    except Exception as e:
        return f"读取波形状态失败：{e}"


@tool
def read_instrument(address: str) -> str:
    """从 VISA 设备读取当前输出缓冲区的数据。address: 设备地址或自定义名称。返回读取到的数据。"""
    try:
        dev = _get_resource(_resolve_device(address))
        return dev.read().strip()
    except Exception as e:
        return f"读取失败：{e}"
