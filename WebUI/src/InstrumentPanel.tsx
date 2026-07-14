import { useState, useRef, useCallback, useEffect } from "react";
import type { InstrumentDevice } from "./useWebSocket";

interface Position {
  x: number;
  y: number;
}

// TODO: 设备类型专属显示（波形发生器/示波器/...）——按 idn/model 关键词分流渲染
// const FG_KEYWORDS = ["DG", "SDG", "AFG", "FY", "UTG", "335", "332", "331", "WFG", "FGEN", "ARB"];
// function isWaveformGen(d: InstrumentDevice): boolean {
//   const s = (d.idn + d.address).toUpperCase();
//   return FG_KEYWORDS.some((kw) => s.includes(kw));
// }

function DeviceCard({ device, send, index }: {
  device: InstrumentDevice;
  send: (data: object) => void;
  index: number;
}) {
  // ponytail: 离线设备 inventory 里 address/idn 都清空，以此为判定
  const connected = Boolean(device.address || device.idn);
  const [pos, setPos] = useState<Position>({ x: 16 + index * 24, y: 16 + index * 24 });
  const dragRef = useRef<{ startX: number; startY: number; startPos: Position } | null>(null);
  const cardRef = useRef<HTMLDivElement>(null);

  const onMouseDown = useCallback((e: React.MouseEvent<HTMLDivElement>) => {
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

  const serial = device.serial || "";

  // ponytail: 本地缓存显示名，改名立即生效，无需等下次 scan（清空 = 取消命名，回退型号）
  const [localName, setLocalName] = useState<string | null>(null);
  const displayLabel = localName !== null ? localName : (device.displayName || device.model || device.idn || "");

  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState("");
  const editInputRef = useRef<HTMLInputElement>(null);
  useEffect(() => { if (editing) editInputRef.current?.select(); }, [editing]);

  const startRename = () => { setEditName(displayLabel); setEditing(true); };
  const saveRename = () => {
    const name = editName.trim();
    // 型号不可作为重命名：与 model 相同视为取消命名
    const finalName = (name && name !== device.model) ? name : "";
    if (serial) send({ type: "instrument_rename", serial, name: finalName, address: device.address || "" });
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
        {editing ? (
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
        )}
      </div>

      {/* TODO: 按设备类型分流渲染专属内容（波形发生器 CH1/CH2、示波器 …） */}
      <div className="px-4 py-3 text-xs text-white/20 text-center">—</div>
    </div>
  );
}

export default function InstrumentPanel({ devices, send }: {
  devices: InstrumentDevice[];
  send: (data: object) => void;
}) {
  // ponytail: 一张卡 = 一条 serial，不过滤；设备类型专属内容后续按 idn/model 分流
  return (
    <>
      {devices.map((d, i) => (
        <DeviceCard key={d.serial || i} device={d} send={send} index={i} />
      ))}
    </>
  );
}
