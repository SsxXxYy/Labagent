import { useState, useRef, useCallback, useEffect } from "react";
import type { InstrumentDevice } from "./useWebSocket";

interface Position {
  x: number;
  y: number;
}

// ponytail: 从 *IDN? 判断是否为函数/波形发生器
const FG_KEYWORDS = ["DG", "SDG", "AFG", "FY", "UTG", "335", "332", "331", "WFG", "FGEN", "ARB"];

function isWaveformGen(d: InstrumentDevice): boolean {
  const s = (d.idn + d.address).toUpperCase();
  return FG_KEYWORDS.some((kw) => s.includes(kw));
}

const FUNC_LABELS: Record<string, string> = {
  SIN: "正弦", SQU: "方波", TRI: "三角", RAMP: "锯齿",
  PULS: "脉冲", NOIS: "噪声", DC: "直流", USER: "任意波",
};

function funcLabel(s: string, arbName?: string): string {
  if (arbName && (s.toUpperCase() === "USER" || s.toUpperCase() === "ARB")) {
    return arbName;
  }
  return FUNC_LABELS[s.toUpperCase()] || s;
}

// ponytail: 单位换算
function fmtFreq(hz: string): string {
  const v = parseFloat(hz);
  if (isNaN(v)) return hz + " Hz";
  if (v >= 1e6) return (v / 1e6).toFixed(v % 1e6 === 0 ? 0 : 2) + " MHz";
  if (v >= 1e3) return (v / 1e3).toFixed(v % 1e3 === 0 ? 0 : 2) + " kHz";
  return v.toFixed(v % 1 === 0 ? 0 : 2) + " Hz";
}

function fmtVolt(vStr: string): string {
  const v = parseFloat(vStr);
  if (isNaN(v)) return vStr + " V";
  const abs = Math.abs(v);
  if (abs < 1 && abs > 0) return (v * 1000).toFixed(0) + " mV";
  return v.toFixed(abs < 10 ? 2 : 1) + " V";
}

export default function InstrumentPanel({ devices, send }: {
  devices: InstrumentDevice[];
  send: (data: object) => void;
}) {
  const fgDevices = devices.filter(isWaveformGen);
  const connected = fgDevices.length > 0;
  const [pos, setPos] = useState<Position>({ x: 16, y: 16 });
  const dragRef = useRef<{ startX: number; startY: number; startPos: Position } | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const onMouseDown = useCallback((e: React.MouseEvent) => {
    dragRef.current = { startX: e.clientX, startY: e.clientY, startPos: pos };
    const onMove = (ev: MouseEvent) => {
      if (!dragRef.current) return;
      const card = cardRef.current;
      const parent = card?.offsetParent as HTMLElement | null;
      const maxX = (parent?.clientWidth || 0) - (card?.offsetWidth || 320);
      const maxY = (parent?.clientHeight || 0) - (card?.offsetHeight || 80);
      setPos({
        x: Math.max(0, Math.min(maxX, dragRef.current.startPos.x + ev.clientX - dragRef.current.startX)),
        y: Math.max(0, Math.min(maxY, dragRef.current.startPos.y + ev.clientY - dragRef.current.startY)),
      });
    };
    const onUp = () => {
      dragRef.current = null;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [pos]);

  const liveChannels = fgDevices.flatMap((d) => d.channels || []);
  // ponytail: 始终显示 CH1/CH2，无数据时占位
  const channels: {ch:number;func:string;freq:string;amp:string;offs:string;output:string;arbName?:string}[] = [];
  for (let c = 1; c <= 2; c++) {
    const live = liveChannels.find((l) => l.ch === c);
    channels.push(live || { ch: c, func: "-", freq: "-", amp: "-", offs: "-", output: "0" });
  }

  const device = fgDevices[0];
  const serial = device?.serial || "";

  // ponytail: 本地缓存显示名，改名立即生效，无需等下次 scan（清空 = 取消命名，回退型号）
  const [localName, setLocalName] = useState<string | null>(null);
  const displayLabel = localName !== null ? localName : (device?.displayName || device?.model || device?.idn || "");

  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState("");
  const editInputRef = useRef<HTMLInputElement>(null);
  useEffect(() => { if (editing) editInputRef.current?.select(); }, [editing]);

  const startRename = () => { setEditName(displayLabel); setEditing(true); };
  const saveRename = () => {
    const name = editName.trim();
    // 型号不可作为重命名：与 model 相同视为取消命名
    const finalName = (name && name !== device?.model) ? name : "";
    if (serial) send({ type: "instrument_rename", serial, name: finalName, address: device?.address || "" });
    setLocalName(finalName || null);
    setEditing(false);
  };

  return (
    <div
      ref={cardRef}
      className="absolute w-80 border border-white/5 rounded-lg bg-white/[0.02] overflow-hidden select-none shadow-lg shadow-black/20"
      style={{ left: pos.x, top: pos.y }}
    >
      {/* Header — drag handle */}
      <div
        className="flex items-center gap-2 px-4 py-2 border-b border-white/5 cursor-grab active:cursor-grabbing"
        onMouseDown={onMouseDown}
      >
        <span
          className={`w-2 h-2 rounded-full shrink-0 ${
            connected ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.6)]" : "bg-white/15"
          }`}
        />
        {device && (
          editing ? (
            <input
              ref={editInputRef}
              autoFocus
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              onBlur={saveRename}
              onKeyDown={(e) => { if (e.key === "Enter") saveRename(); if (e.key === "Escape") setEditing(false); }}
              className="ml-1 flex-1 text-sm bg-white/10 border border-white/10 rounded px-2 py-0.5 text-white/70
                         focus:outline-none focus:border-indigo-500/40 min-w-0"
              onMouseDown={(e) => e.stopPropagation()}
            />
          ) : (
            <span
              className="text-sm text-white/60 truncate cursor-pointer hover:text-white/80 transition-colors"
              onClick={(e) => { e.stopPropagation(); startRename(); }}
              title="点击重命名"
            >
              {displayLabel}
            </span>
          )
        )}
      </div>

      {/* Channel data — always CH1/CH2 */}
      <div className="px-4 py-2">
        <div className="grid grid-cols-5 gap-x-2 gap-y-1.5 text-xs text-center">
          {channels.map((ch) => {
            const on = ch.output === "1";
            const placeholder = ch.func === "-";
            const color = placeholder ? "text-white/20" : on ? "text-emerald-300" : "text-white/40";
            const dataColor = placeholder ? "text-white/15" : on ? "text-emerald-300/80" : "text-white/35";
            return (
              <>
                <span className={`font-medium ${color}`}>CH{ch.ch}</span>
                <span className={dataColor}>{placeholder ? "-" : funcLabel(ch.func, ch.arbName)}</span>
                <span className={dataColor}>{placeholder ? "-" : fmtFreq(ch.freq)}</span>
                <span className={dataColor}>{placeholder ? "-" : fmtVolt(ch.amp) + "pp"}</span>
                <span className={dataColor}>{placeholder ? "-" : fmtVolt(ch.offs)}</span>
              </>
            );
          })}
        </div>
      </div>
    </div>
  );
}
