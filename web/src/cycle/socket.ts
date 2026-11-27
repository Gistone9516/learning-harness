// WebSocket 연결(server.md 4절). 연결이 붙으면 첫 메시지로 auth를 보낸다(SV-1, 토큰은 URL에 넣지 않는다).
// 끊기면 간격을 늘려 가며 다시 붙는다. 연결이 붙을 때마다 onOpen을 불러 순서 기준(rev)을 비운다.

import type { ClientMessage, Mode, ServerMessage } from "./types";
import type { Timers } from "./timers";

export const RECONNECT_BASE_MS = 1000;
export const RECONNECT_MAX_MS = 10000;

/** n번째 재시도 전의 대기. 1초에서 시작해 두 배씩 늘고 10초에서 멈춘다 */
export function backoffMs(attempt: number): number {
  return Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * 2 ** Math.max(0, attempt));
}

/** 현재 페이지와 같은 출처의 WebSocket 주소(SV-3) */
export function wsUrl(loc: { protocol: string; host: string }, subject: string): string {
  const scheme = loc.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${loc.host}/api/s/${encodeURIComponent(subject)}/ws`;
}

export interface SocketHandlers {
  onOpen(): void;
  onMessage(m: ServerMessage): void;
  /** 끊겼고 다시 붙는 중 */
  onDown(): void;
}

export interface Socket {
  send(m: ClientMessage): void;
  close(): void;
}

export interface SocketConfig {
  url: string;
  getToken: () => string | null;
  /** IF-28 인증 메시지에 실어 보낸다. 없으면 싣지 않는다(서버는 practice로 봄) */
  mode?: Mode;
  handlers: SocketHandlers;
  timers: Timers;
  /** 테스트에서 가짜를 넣는다 */
  create?: (url: string) => WebSocket;
}

export function createSocket(cfg: SocketConfig): Socket {
  const make = cfg.create ?? ((u: string) => new WebSocket(u));
  let ws: WebSocket | null = null;
  let attempt = 0;
  let closed = false;
  let retryHandle: unknown = null;

  function connect(): void {
    if (closed) return;
    const sock = make(cfg.url);
    ws = sock;
    sock.onopen = () => {
      attempt = 0;
      const auth: ClientMessage = { t: "auth", token: cfg.getToken() ?? "", ...(cfg.mode ? { mode: cfg.mode } : {}) };
      sock.send(JSON.stringify(auth));
      cfg.handlers.onOpen();
    };
    sock.onmessage = (ev: MessageEvent) => {
      try {
        cfg.handlers.onMessage(JSON.parse(String(ev.data)) as ServerMessage);
      } catch {
        // 해석할 수 없는 프레임은 버린다
      }
    };
    sock.onclose = () => {
      if (ws === sock) ws = null;
      if (closed) return;
      cfg.handlers.onDown();
      retryHandle = cfg.timers.set(connect, backoffMs(attempt++));
    };
  }

  connect();

  return {
    send(m) {
      if (ws && ws.readyState === 1) ws.send(JSON.stringify(m));
    },
    close() {
      closed = true;
      if (retryHandle !== null) cfg.timers.clear(retryHandle);
      ws?.close();
    },
  };
}
