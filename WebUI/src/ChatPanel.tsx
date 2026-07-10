import { useState, useEffect, useRef, useCallback } from "react";
import { useWebSocket, WSMessage, InstrumentDevice } from "./useWebSocket";
import MessageBubble from "./MessageBubble";
import { bgGradient, defaultWeather } from "./weatherTheme";
import InstrumentPanel from "./InstrumentPanel";

interface Message {
  id: string;
  role: "user" | "agent";
  content: string;
  streaming: boolean;
  usage?: {input:number;output:number;total:number};
}

let nextId = 0;
function genId(): string {
  return String(++nextId);
}

const MAX_BLUR = 8;
const BLUR_PX = 50; // px above center to reach max blur

export default function ChatPanel({ onWeather, onScrolling, weather, instrumentDevices, onInstrumentState }: {
  onWeather?: (w: string) => void;
  onScrolling?: (active: boolean) => void;
  weather?: string | null;
  instrumentDevices: InstrumentDevice[];
  onInstrumentState: (devices: InstrumentDevice[]) => void;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [blurs, setBlurs] = useState<Record<string, number>>({});
  const [clearing, setClearing] = useState(false);
  const [cumulativeUsage, setCumulativeUsage] = useState<{input:number;output:number;total:number}>({input:0,output:0,total:0});
  const messagesRef = useRef<Message[]>([]);
  const msgContainerRef = useRef<HTMLDivElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // blur = how far above viewport center the message is; center=0, top=max
  const computeBlurs = useCallback(() => {
    const container = msgContainerRef.current;
    if (!container) return;
    const containerRect = container.getBoundingClientRect();
    const viewCenter = (containerRect.top + containerRect.bottom) / 2;

    const next: Record<string, number> = {};
    const els = container.querySelectorAll<HTMLElement>("[data-message-id]");
    els.forEach((el) => {
      const id = el.dataset.messageId;
      if (!id) return;
      const rect = el.getBoundingClientRect();
      const elBottom = rect.bottom;
      const distAboveCenter = viewCenter - elBottom; // + when bottom is above center
      next[id] = distAboveCenter > 0
        ? Math.min(distAboveCenter / BLUR_PX, MAX_BLUR)
        : 0;
    });

    setBlurs((prev) => {
      const keys = new Set([...Object.keys(prev), ...Object.keys(next)]);
      for (const k of keys) {
        if (Math.abs((prev[k] ?? 0) - (next[k] ?? 0)) > 0.01) return next;
      }
      return prev;
    });
  }, []);

  // Track active scrolling: true on scroll, false after 300ms idle
  const scrollTimerRef = useRef(0);
  const onScrollActive = useCallback(() => {
    onScrolling?.(true);
    clearTimeout(scrollTimerRef.current);
    scrollTimerRef.current = window.setTimeout(() => onScrolling?.(false), 300);
  }, [onScrolling]);

  const handleMessage = useCallback((msg: WSMessage) => {
    setMessages((prev) => {
      const next = [...prev];
      const last = next[next.length - 1];

      if (msg.type === "chat_token") {
        if (msg.done) {
          if (last && last.role === "agent") {
            next[next.length - 1] = { ...last, streaming: false };
          }
        } else if (last && last.role === "agent" && last.streaming) {
          next[next.length - 1] = { ...last, content: last.content + msg.content };
        } else {
          next.push({ id: genId(), role: "agent", content: msg.content, streaming: true });
        }
      } else if (msg.type === "error") {
        next.push({ id: genId(), role: "agent", content: `⚠️ ${msg.content}`, streaming: false });
      }

      messagesRef.current = next;
      return next;
    });
  }, []);

  const { send, status } = useWebSocket("ws://localhost:8000/ws", handleMessage, onWeather,
    (input, output, total) => {
      // 累计
      setCumulativeUsage(prev => ({
        input: prev.input + input,
        output: prev.output + output,
        total: prev.total + total,
      }));
      // 附加到最后一轮 agent 消息
      setMessages(prev => {
        // 找最后一个非 streaming 的 agent 消息
        for (let i = prev.length - 1; i >= 0; i--) {
          if (prev[i].role === "agent") {
            const updated = [...prev];
            updated[i] = { ...updated[i], usage: { input, output, total } };
            messagesRef.current = updated;
            return updated;
          }
        }
        return prev;
      });
    },
    onInstrumentState
  );

  // Auto-scroll to bottom on new messages, then recompute blurs
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
    const t = setTimeout(computeBlurs, 200);
    return () => clearTimeout(t);
  }, [messages, computeBlurs]);

  // Recompute blurs on scroll & resize (rAF throttled)
  useEffect(() => {
    const el = msgContainerRef.current;
    if (!el) return;
    let rafId = 0;
    const onScroll = () => {
      onScrollActive();
      if (!rafId) rafId = requestAnimationFrame(() => { rafId = 0; computeBlurs(); });
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      el.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [computeBlurs, onScrollActive]);

  // Initial blur compute once DOM is painted
  useEffect(() => {
    computeBlurs();
  }, [computeBlurs]);

  const handleSend = useCallback(() => {
    const text = input.trim();
    if (!text || status !== "open") return;

    // clear conversation — supports multiple keywords
    const clearKeywords = new Set(["clear", "清空", "清屏", "新对话", "new"]);
    if (clearKeywords.has(text)) {
      setInput("");
      send({ type: "clear" });
      setCumulativeUsage({input:0,output:0,total:0});
      setClearing(true);
      setTimeout(() => {
        setMessages([]);
        setClearing(false);
        inputRef.current?.focus();
      }, 800);
      return;
    }

    setMessages((prev) => [
      ...prev,
      { id: genId(), role: "user", content: text, streaming: false },
    ]);
    send({ type: "chat", content: text });
    setInput("");
    inputRef.current?.focus();
  }, [input, status, send]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const isStreaming = messages.some((m) => m.streaming);

  // Re-focus input when streaming ends (input was disabled during streaming)
  useEffect(() => {
    if (!isStreaming) {
      inputRef.current?.focus();
    }
  }, [isStreaming]);

  const gradient = bgGradient[weather ?? ""] ?? defaultWeather;
  const prevGradientRef = useRef<string | null>(null);
  const [fadeOutGradient, setFadeOutGradient] = useState<string | null>(null);
  const [fadeOpacity, setFadeOpacity] = useState(1);

  // Crossfade: when weather changes, overlay old gradient and fade it out
  useEffect(() => {
    const prev = prevGradientRef.current;
    prevGradientRef.current = gradient;
    if (!prev || prev === gradient) return;
    setFadeOutGradient(prev);
    setFadeOpacity(1);
    const raf = requestAnimationFrame(() => setFadeOpacity(0));
    const timer = setTimeout(() => setFadeOutGradient(null), 1200);
    return () => { cancelAnimationFrame(raf); clearTimeout(timer); };
  }, [gradient]);

  return (
    <div className="relative flex h-screen">
      {/* Bottom: target gradient */}
      <div className="absolute inset-0" style={{ background: gradient }} />
      {/* Top: old gradient crossfading out */}
      {fadeOutGradient && (
        <div
          className="absolute inset-0 transition-opacity duration-1000 ease-in-out pointer-events-none"
          style={{ background: fadeOutGradient, opacity: fadeOpacity }}
        />
      )}
      {/* Left: Chat */}
      <div className="relative z-10 flex flex-col w-[40%] min-w-0 border-r border-white/5 shrink-0"
        onClick={() => inputRef.current?.focus()}>
        {/* Status bar */}
        <div className="flex items-center gap-2 px-5 py-3 border-b border-white/5 shrink-0">
          <span
            className={`w-2 h-2 rounded-full ${
              status === "open"
                ? "bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.5)]"
                : status === "connecting"
                ? "bg-amber-400 animate-pulse"
                : "bg-red-400"
            }`}
          />
          <span className="text-xs text-white/40 tracking-wide">
            {status === "open"
              ? "LAB AGENT ONLINE"
              : status === "connecting"
              ? "CONNECTING…"
              : "DISCONNECTED"}
          </span>
          {(cumulativeUsage.total > 0) && (
            <span className="text-xs text-white/35 ml-auto tabular-nums flex items-center gap-3">
              <span title="累计输入 token">{cumulativeUsage.input.toLocaleString()} ↑</span>
              <span title="累计输出 token">{cumulativeUsage.output.toLocaleString()} ↓</span>
              <span title="累计总计 token" className="text-white/50">{cumulativeUsage.total.toLocaleString()}</span>
            </span>
          )}
        </div>

        {/* Messages */}
        <div
          ref={msgContainerRef}
          className="flex-1 overflow-y-auto px-1"
        >
          {messages.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-white/20">
              <p className="text-4xl font-light tracking-widest mb-2">LAB AGENT</p>
              <p className="text-sm">输入消息开始对话</p>
            </div>
          ) : (
            <div className="flex flex-col pt-[45vh] pb-8">
              {messages.map((msg) => (
                <div key={msg.id} className="flex items-center">
                  <div className="shrink-0 text-right px-3 text-xs text-white/25 tabular-nums leading-loose w-[72px]">
                    {msg.usage ? (
                      <>
                        <div>{msg.usage.input.toLocaleString()}↑</div>
                        <div>{msg.usage.output.toLocaleString()}↓</div>
                        <div className="text-white/15">{msg.usage.total.toLocaleString()}</div>
                      </>
                    ) : (
                      <>&nbsp;</>
                    )}
                  </div>
                  <div className="flex-1 min-w-0">
                    <MessageBubble
                      messageId={msg.id}
                      role={msg.role}
                      content={msg.content}
                      isStreaming={msg.streaming}
                      blurAmount={blurs[msg.id] ?? 0}
                      clearing={clearing}
                    />
                  </div>
                </div>
              ))}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        {/* Input */}
        <div className="border-t border-white/5 px-4 py-4 shrink-0">
          <div className="flex gap-3">
            <textarea
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="输入消息… (Enter 发送, Shift+Enter 换行)"
              rows={1}
              disabled={status !== "open" || isStreaming}
              className="flex-1 bg-white/5 text-white/80 rounded-xl px-4 py-3 resize-none
                         focus:outline-none focus:ring-2 focus:ring-indigo-500/50 focus:bg-white/8
                         disabled:opacity-30 disabled:cursor-not-allowed
                         placeholder-white/20 text-sm transition-all"
            />
            <button
              onClick={handleSend}
              disabled={status !== "open" || !input.trim() || isStreaming}
              className="px-6 py-3 bg-indigo-500/30 hover:bg-indigo-500/50 disabled:bg-white/5
                         disabled:cursor-not-allowed rounded-xl text-sm font-medium
                         transition-all text-white/80 border border-white/5"
            >
              ↑
            </button>
          </div>
        </div>
      </div>

      {/* Right: Device Panels */}
      <div className="relative z-10 flex-1 hidden lg:block overflow-hidden">
        <InstrumentPanel devices={instrumentDevices} send={send} />
      </div>
    </div>
  );
}
