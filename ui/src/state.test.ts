import { describe, expect, it } from "vitest";
import { initialState, reduce } from "./state";
import type { Ev, State } from "./types";

let n = 0;
const ev = (type: string, data: object = {}, id = ++n): Ev => ({ id, ts: 1, type, data });
const run = (events: Ev[], s: State = initialState) => events.reduce((acc, e) => reduce(acc, { kind: "event", ev: e }), s);

describe("reducer", () => {
  it("walks a reflex turn through the route and fills the tool strip", () => {
    n = 0;
    const s = run([
      ev("turn.start", { turn: 1, text: "volume 30 koro" }),
      ev("node", { turn: 1, node: "reflex" }),
      ev("mode", { turn: 1, mode: "reflex" }),
      ev("node", { turn: 1, node: "gate" }),
      ev("tool.call", { turn: 1, call_id: "a", tool: "set_volume", args: { level: 30 }, tier: 1, needs: "none", allow: true, reason: "ok" }),
      ev("node", { turn: 1, node: "execute" }),
      ev("tool.result", { turn: 1, call_id: "a", tool: "set_volume", ok: true, message: "", ms: 12 }),
      ev("reply", { turn: 1, text: "Volume set to 30%." }),
      ev("turn.end", { turn: 1 }),
    ]);
    expect(s.visited).toEqual(["reflex", "gate", "execute"]);
    expect(s.turns[0]).toMatchObject({ mode: "reflex", reply: "Volume set to 30%.", done: true });
    expect(s.calls[0]).toMatchObject({ status: "ok", ms: 12 });
    expect(s.busy).toBe(false);
    expect(s.active).toBeUndefined();
  });

  it("marks a call waiting, then declined, and clears the approval", () => {
    n = 0;
    let s = run([
      ev("turn.start", { turn: 1, text: "x" }),
      ev("tool.call", { turn: 1, call_id: "c", tool: "shutdown_pc", args: {}, tier: 2, needs: "tap", allow: true, reason: "" }),
      ev("approval.request", { approval_id: "ap", turn: 1, items: [{ index: 0, tool: "shutdown_pc", args: {}, needs: "tap", reason: "" }], expires_at: 99 }),
    ]);
    expect(s.calls[0].status).toBe("waiting");
    expect(s.approval?.id).toBe("ap");
    s = run([
      ev("approval.resolved", { approval_id: "ap", outcome: "denied" }),
      ev("tool.result", { turn: 1, call_id: "c", tool: "shutdown_pc", ok: false, message: "user declined", ms: 0 }),
    ], s);
    expect(s.approval).toBeUndefined();
    expect(s.calls[0].status).toBe("declined");
  });

  it("shows policy blocks as blocked, not failed", () => {
    n = 0;
    const s = run([
      ev("turn.start", { turn: 1, text: "x" }),
      ev("tool.call", { turn: 1, call_id: "z", tool: "export_secrets", args: {}, tier: 4, needs: "none", allow: false, reason: "forbidden" }),
      ev("tool.result", { turn: 1, call_id: "z", tool: "export_secrets", ok: false, message: "blocked by policy: forbidden", ms: 0 }),
    ]);
    expect(s.calls[0].status).toBe("blocked");
  });

  it("ignores events it has already seen (replay after reconnect)", () => {
    n = 0;
    const first = [ev("turn.start", { turn: 1, text: "hi" }), ev("reply", { turn: 1, text: "hello" })];
    const s = run(first);
    const again = run(first, s);
    expect(again.turns).toHaveLength(1);
    expect(again.lastId).toBe(2);
  });

  it("drops the busy state when the link goes away", () => {
    n = 0;
    let s = run([ev("turn.start", { turn: 1, text: "hi" }), ev("node", { turn: 1, node: "plan" })]);
    expect(s.busy).toBe(true);
    s = reduce(s, { kind: "conn", conn: "offline" });
    expect(s.busy).toBe(false);
    expect(s.active).toBeUndefined();
  });

  it("stats do not advance the replay cursor", () => {
    n = 0;
    const s = run([ev("turn.start", { turn: 1, text: "hi" }), { id: 0, ts: 1, type: "stats", data: { cpu: 5, ram: 5, ram_used_gb: 1, ram_total_gb: 24 } }]);
    expect(s.lastId).toBe(1);
    expect(s.stats?.cpu).toBe(5);
  });
});

describe("settings and providers", () => {
  it("keeps only what the brain sends and never invents a secret field", () => {
    n = 0;
    const state = { providers: { groq: { label: "Groq", needs_key: true, configured: true, keys: [{ id: "a", label: "main", last4: "a3f9", added: 1 }] } },
      slots: [], secure_store: true, store_kind: "KeyringStore", dry_run: false, roles: ["fast"], active: ["groq"] };
    const s = run([ev("settings.state", state, 0)]);
    expect(s.settings?.providers.groq.keys[0].last4).toBe("a3f9");
    expect(JSON.stringify(s)).not.toMatch(/"key":/);
    expect(s.lastId).toBe(0);                      // direct replies never move the replay cursor
  });

  it("updates which providers are active and tracks which one answered", () => {
    n = 0;
    let s = run([ev("hello", { version: "x", session_id: "s", roles: [], active: [], tools: [], dry_run: false })]);
    s = run([ev("providers", { roles: ["fast"], active: ["groq"] })], s);
    expect(s.hello?.active).toEqual(["groq"]);
    s = run([ev("llm", { turn: 1, role: "fast", model: "llama", provider: "groq" })], s);
    expect(s.llm?.provider).toBe("groq");
    expect(s.llmSeq).toBe(1);
  });

  it("stores key test results per key and shows errors from settings", () => {
    n = 0;
    let s = run([ev("settings.test_result", { provider: "groq", key_id: "a", ok: false, message: "groq said HTTP 401" }, 0)]);
    expect(s.tests["groq:a"]).toEqual({ ok: false, message: "groq said HTTP 401" });
    s = run([ev("settings.error", { message: "Settings can only be changed from the app on this PC." }, 0)], s);
    expect(s.settingsMsg?.kind).toBe("error");
    const snap = { providers: {}, slots: [], secure_store: true, store_kind: "", dry_run: false, roles: [], active: [] };
    s = run([ev("settings.state", snap, 0)], s);
    expect(s.settingsMsg?.kind).toBe("error");     // a refresh right after must not hide it before it is read
    s = run([{ id: 0, ts: 30, type: "settings.state", data: snap }], s);
    expect(s.settingsMsg).toBeUndefined();         // a later snapshot clears the old message
  });
});

describe("voice events", () => {
  it("keeps what was heard, ignores audio payloads, and shows speaking state", () => {
    n = 0;
    const s = run([
      ev("voice.state", { enabled: true, state: "transcribing", available: true }),
      ev("voice.heard", { text: "ভলিউম ত্রিশ করো" }),
      ev("voice.state", { enabled: true, state: "speaking", available: true }),
    ]);
    expect(s.heard?.text).toBe("ভলিউম ত্রিশ করো");
    expect(s.voice.state).toBe("speaking");
    const after = reduce(s, { kind: "event", ev: ev("voice.audio", { pcm: "AAAA", rate: 24000, seq: 1, last: false }, 0) });
    expect(after.voice).toEqual(s.voice);
  });
  it("turns voice errors into a visible notice and keeps the voice test result", () => {
    n = 0;
    const s = run([ev("voice.error", { message: "Groq speech-to-text: rate limit reached (HTTP 429)" }),
                   ev("settings.voice_test", { ok: false, message: "no text-to-speech key" }, 0)]);
    expect(s.notices[0].text).toContain("429");
    expect(s.voiceTest).toMatchObject({ ok: false });
  });
});

describe("brain restart", () => {
  it("accepts events again after the brain restarts and numbers them from 1", () => {
    n = 0;
    let s = run([ev("hello", { session_id: "A", roles: [], tools: [] }, 0), ev("turn.start", { turn: 1, text: "hi" }, 300)]);
    expect(s.lastId).toBe(300);
    s = run([ev("hello", { session_id: "B", roles: [], tools: [] }, 0), ev("turn.start", { turn: 1, text: "after restart" }, 1)], s);
    expect(s.turns.map((t) => t.text)).toEqual(["after restart"]);
    expect(s.lastId).toBe(1);
  });
  it("keeps the history when the same brain session reconnects", () => {
    n = 0;
    let s = run([ev("hello", { session_id: "A", roles: [], tools: [] }, 0), ev("turn.start", { turn: 1, text: "hi" }, 5)]);
    s = run([ev("hello", { session_id: "A", roles: [], tools: [] }, 0)], s);
    expect(s.turns).toHaveLength(1);
  });

  it("tracks which specialist agent is working and clears it when done or disconnected", () => {
    n = 0;
    let s = run([ev("agent.state", { id: "sara", state: "working", task: "reply to Telegram" })]);
    expect(s.agents.sara).toMatchObject({ state: "working", task: "reply to Telegram" });
    s = run([ev("agent.state", { id: "seo", state: "working" })], s);
    expect(Object.keys(s.agents).sort()).toEqual(["sara", "seo"]);
    s = run([ev("agent.state", { id: "sara", state: "idle" })], s);
    expect(Object.keys(s.agents)).toEqual(["seo"]);
    expect(reduce(s, { kind: "conn", conn: "offline" }).agents).toEqual({});
    expect(run([ev("agent.state", { state: "working" })]).agents).toEqual({});   // no id: ignored
  });

  it("a dropped connection clears a pending approval so no dead buttons stay on screen", () => {
    n = 0;
    let s = run([ev("approval.request", { approval_id: "a1", turn: 1, items: [], expires_at: 9e9 })]);
    expect(s.approval?.id).toBe("a1");
    s = reduce(s, { kind: "conn", conn: "offline" });
    expect(s.approval).toBeUndefined();
  });
  it("counts every request even after the visible list is trimmed", () => {
    n = 0;
    const s = run(Array.from({ length: 230 }, (_, i) => ev("turn.start", { turn: i + 1, text: "x" })));
    expect(s.turns.length).toBe(200);
    expect(s.turnCount).toBe(230);
  });
  it("a hello can carry the agents that are already working", () => {
    n = 0;
    const s = run([ev("hello", { session_id: "s1", agents: { sara: { task: "Telegram" } } }, 0)]);
    expect(s.agents.sara).toMatchObject({ state: "working", task: "Telegram" });
  });
});
