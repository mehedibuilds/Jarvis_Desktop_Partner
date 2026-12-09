import type { Conn, Ev } from "./types";

export interface Link {
  send(msg: Record<string, unknown>): void;
  close(): void;
}

interface Opts {
  url: string;
  token: string;
  getLastId: () => number;
  onEvent: (e: Ev) => void;
  onConn: (c: Conn) => void;
}

/** WebSocket to the brain with auth-first-message, reconnect and event resume. */
export function connectBrain(o: Opts): Link {
  let ws: WebSocket | null = null;
  let closed = false;
  let attempt = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let beat: ReturnType<typeof setInterval> | undefined;

  const open = () => {
    if (closed) return;
    o.onConn("connecting");
    const sock = new WebSocket(o.url);
    ws = sock;
    sock.onopen = () => {
      const last = o.getLastId();
      sock.send(JSON.stringify({ type: "auth", token: o.token, ...(last > 0 ? { last_id: last } : {}) }));
    };
    sock.onmessage = (m) => {
      let ev: Ev;
      try {
        ev = JSON.parse(String(m.data));
      } catch {
        return;
      }
      if ((ev as unknown as { type: string }).type === "pong") return;
      if (ev.type === "hello") {
        attempt = 0;
        o.onConn("online");
      }
      o.onEvent(ev);
    };
    sock.onclose = (c) => {
      clearInterval(beat);
      if (closed) return;
      if (c.code === 4401) return o.onConn("auth-failed");
      if (c.code === 4403) return o.onConn("forbidden");
      o.onConn("offline");
      const wait = Math.min(8000, 500 * 2 ** attempt++);
      timer = setTimeout(open, wait);
    };
    sock.onerror = () => sock.close();
    beat = setInterval(() => sock.readyState === 1 && sock.send(JSON.stringify({ type: "ping" })), 20000);
  };
  open();

  return {
    send(msg) {
      if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg));
    },
    close() {
      closed = true;
      clearTimeout(timer);
      clearInterval(beat);
      ws?.close();
    },
  };
}

/** In the app window the brain serves this page itself, so the socket is on the same host. */
export const BRAIN_URL =
  typeof location !== "undefined" && location.protocol === "http:" && location.port === "8765"
    ? `ws://${location.host}/ws`
    : "ws://127.0.0.1:8765/ws";

/** Token comes from the Tauri shell (reads ~/.jarvis/token); in a plain browser it is pasted once. */
export async function loadToken(): Promise<string | null> {
  try {
    if ("__TAURI_INTERNALS__" in window) {
      const { invoke } = await import("@tauri-apps/api/core");
      return await invoke<string>("read_token");
    }
  } catch {
    /* fall through to the pasted token */
  }
  try {
    // the launcher opens the window as  http://127.0.0.1:8765/#t=TOKEN  (a fragment is never sent to any server)
    const m = /^#t=([A-Za-z0-9_-]{16,})$/.exec(location.hash);
    if (m) {
      saveToken(m[1]);
      history.replaceState(null, "", location.pathname + location.search);
      return m[1];
    }
  } catch {
    /* no location (tests) */
  }
  try {
    return localStorage.getItem("jarvis.token");
  } catch {
    return null;
  }
}

export function saveToken(t: string): void {
  try {
    localStorage.setItem("jarvis.token", t.trim());
  } catch {
    /* private mode: token works until reload */
  }
}
