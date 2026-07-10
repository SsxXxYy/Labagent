import { useEffect, useRef, useState, useCallback } from "react";

export type WSStatus = "connecting" | "open" | "closed";

export interface WSMessage {
  type: string;
  content: string;
  done?: boolean;
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
}

export interface ChannelData {
  ch: number;
  func: string;
  freq: string;
  amp: string;
  offs: string;
  output: string;
  arbName?: string;
}

export interface InstrumentDevice {
  address: string;
  idn: string;
  serial?: string;
  displayName?: string;
  model?: string;
  channels?: ChannelData[];
}

export function useWebSocket(
  url: string,
  onMessage: (msg: WSMessage) => void,
  onBackground?: (weather: string) => void,
  onUsage?: (input: number, output: number, total: number) => void,
  onInstrumentState?: (devices: InstrumentDevice[]) => void,
) {
  const [status, setStatus] = useState<WSStatus>("connecting");
  const wsRef = useRef<WebSocket | null>(null);
  const retriesRef = useRef(0);
  const maxRetries = 10;
  const onMessageRef = useRef(onMessage);
  onMessageRef.current = onMessage; // always use latest callback
  const onBackgroundRef = useRef(onBackground);
  onBackgroundRef.current = onBackground;
  const onInstrumentStateRef = useRef(onInstrumentState);
  onInstrumentStateRef.current = onInstrumentState;

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    setStatus("connecting");
    const ws = new WebSocket(url);

    ws.onopen = () => {
      setStatus("open");
      retriesRef.current = 0;
    };

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data.type === "background" && onBackgroundRef.current) {
          onBackgroundRef.current(data.weather);
          return;
        }
        if (data.type === "usage" && onUsage) {
          onUsage(data.input_tokens || 0, data.output_tokens || 0, data.total_tokens || 0);
          return;
        }
        if (data.type === "instrument_state" && onInstrumentStateRef.current) {
          onInstrumentStateRef.current(data.devices || []);
          return;
        }
        onMessageRef.current(data as WSMessage);
      } catch {
        // ignore malformed messages
      }
    };

    ws.onclose = () => {
      if (retriesRef.current < maxRetries) {
        retriesRef.current += 1;
        const delay = Math.min(1000 * Math.pow(2, retriesRef.current - 1), 4000);
        setTimeout(connect, delay);
      } else {
        setStatus("closed");
      }
    };

    ws.onerror = () => {
      ws.close();
    };

    wsRef.current = ws;
  }, [url]);

  useEffect(() => {
    connect();
    return () => {
      wsRef.current?.close();
    };
  }, [connect]);

  const send = useCallback((data: object) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(data));
    }
  }, []);

  return { send, status };
}
