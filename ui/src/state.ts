import type { Action, Call, Ev, State } from "./types";

export const initialState: State = {
  conn: "connecting",
  turns: [],
  calls: [],
  notices: [],
  visited: [],
  llmUsed: {},
  llmSeq: 0,
  llmCount: {},
  tests: {},
  modelLists: {},
  voice: { enabled: false, state: "off", available: false },
  agents: {},
  turnCount: 0,
  busy: false,
  lastId: 0,
};

const MAX_CALLS = 80;
const MAX_TURNS = 200;

function patchCall(calls: Call[], id: string, patch: Partial<Call>): Call[] {
  return calls.map((c) => (c.id === id ? { ...c, ...patch } : c));
}

function resultStatus(ok: boolean, message: string): Call["status"] {
  if (ok) return "ok";
  if (message === "user declined") return "declined";
  if (message.startsWith("blocked by policy")) return "blocked";
  return "failed";
}

export function reduce(s: State, a: Action): State {
  if (a.kind === "reset") return { ...initialState, conn: s.conn };
  if (a.kind === "conn") {
    // a dropped link must not leave a stale "working" screen behind
    return a.conn === "online" ? { ...s, conn: a.conn } : { ...s, conn: a.conn, active: undefined, busy: false, agents: {}, approval: undefined };
  }

  const { ev } = a;
  if (ev.id > 0 && ev.id <= s.lastId && ev.type !== "stats") return s; // already seen (replay overlap)
  const d = ev.data ?? {};
  const base: State = ev.id > 0 && ev.type !== "stats" ? { ...s, lastId: ev.id } : s;

  switch (ev.type) {
    case "hello": {
      // a different session means the brain restarted: its event numbers start again, so forget the old ones
      const restarted = !!base.hello && base.hello.session_id !== d.session_id;
      const keep = restarted ? { ...initialState, conn: base.conn } : base;
      const agents: State["agents"] = {};
      for (const [id, v] of Object.entries((d.agents ?? {}) as Record<string, { task?: string }>))
        agents[id] = { state: "working", task: typeof v?.task === "string" ? v.task : undefined, at: ev.ts };
      return { ...keep, hello: d, voice: d.voice ?? keep.voice, busy: !!d.busy, agents };
    }
    case "turn.start":
      return {
        ...base,
        busy: true,
        turnCount: base.turnCount + 1,
        visited: [],
        active: undefined,
        turns: [...base.turns, { n: d.turn, text: d.text, done: false, at: ev.ts }].slice(-MAX_TURNS),
      };
    case "mode":
      return { ...base, turns: base.turns.map((t) => (t.n === d.turn ? { ...t, mode: d.mode } : t)) };
    case "node":
      return {
        ...base,
        active: d.node,
        visited: base.visited[base.visited.length - 1] === d.node ? base.visited : [...base.visited, d.node],
      };
    case "llm":
      return {
        ...base,
        llm: { role: d.role, model: d.model, provider: d.provider ?? "" },
        llmSeq: base.llmSeq + 1,
        llmUsed: { ...base.llmUsed, [d.role]: d.model },
        llmCount: { ...base.llmCount, [d.provider ?? ""]: (base.llmCount[d.provider ?? ""] ?? 0) + 1 },
      };
    case "tool.call": {
      const status: Call["status"] = !d.allow ? "blocked" : d.needs !== "none" ? "waiting" : "pending";
      const call: Call = {
        id: d.call_id, turn: d.turn, tool: d.tool, args: d.args ?? {}, tier: d.tier, needs: d.needs,
        reason: d.reason ?? "", status, message: !d.allow ? d.reason : undefined, at: ev.ts,
      };
      return { ...base, calls: [...base.calls, call].slice(-MAX_CALLS) };
    }
    case "approval.request":
      return {
        ...base,
        approval: { id: d.approval_id, turn: d.turn, items: d.items, expiresAt: d.expires_at },
      };
    case "approval.resolved":
      return { ...base, approval: base.approval?.id === d.approval_id ? undefined : base.approval };
    case "tool.result":
      return {
        ...base,
        calls: patchCall(base.calls, d.call_id, {
          status: resultStatus(!!d.ok, String(d.message ?? "")),
          message: d.message, ms: d.ms,
        }),
      };
    case "reply":
      return { ...base, turns: base.turns.map((t) => (t.n === d.turn ? { ...t, reply: d.text } : t)) };
    case "turn.end":
      return {
        ...base,
        busy: false,
        active: undefined,
        approval: undefined,
        turns: base.turns.map((t) => (t.n === d.turn ? { ...t, done: true } : t)),
      };
    case "providers":
      return base.hello ? { ...base, hello: { ...base.hello, roles: d.roles ?? [], active: d.active ?? [] } } : base;
    case "settings.state":
      // a background refresh must not wipe an error the person has not had time to read
      return { ...base, settings: d, settingsMsg: base.settingsMsg && ev.ts - base.settingsMsg.at < 8 ? base.settingsMsg : undefined };
    case "memory.state":
      return { ...base, memory: { items: d.items ?? [], count: Number(d.count ?? 0), search: String(d.search ?? "") } };
    case "settings.test_result":
      return { ...base, tests: { ...base.tests, [`${d.provider}:${d.key_id}`]: { ok: !!d.ok, message: String(d.message) } } };
    case "settings.models":
      return { ...base, modelLists: { ...base.modelLists, [d.provider]: { ok: !!d.ok, models: d.models ?? [], message: String(d.message ?? "") } } };
    case "account.status":
      return { ...base, accounts: d.accounts };
    case "settings.error":
      return { ...base, settingsMsg: { kind: "error", text: String(d.message), at: ev.ts } };
    case "settings.notice":
      return { ...base, settingsMsg: { kind: "notice", text: String(d.message), at: ev.ts } };
    case "voice.state":
      return { ...base, voice: { enabled: !!d.enabled, state: d.state, available: d.available ?? base.voice.available } };
    case "voice.heard":
      return { ...base, heard: { text: String(d.text ?? ""), noise: !!d.noise, ignored: !!d.ignored, at: ev.ts } };
    case "voice.error":
      return { ...base, notices: [...base.notices, { at: ev.ts, text: String(d.message ?? "voice error") }].slice(-20) };
    case "settings.voice_test":
      return { ...base, voiceTest: { ok: !!d.ok, message: String(d.message ?? ""), pcm: d.pcm, rate: d.rate } };
    case "stats":
      return { ...base, stats: d };
    case "agent.state": {
      // a specialist agent started or finished work; unknown ids are kept so a new agent needs no UI change
      const id = String(d.id ?? "");
      if (!id) return base;
      const next = { ...base.agents };
      if (d.state === "working") next[id] = { state: "working", task: typeof d.task === "string" ? d.task : undefined, at: ev.ts };
      else delete next[id];
      return { ...base, agents: next };
    }
    case "error":
      return { ...base, notices: [...base.notices, { at: ev.ts, text: String(d.message ?? "error") }].slice(-20) };
    default:
      return base;
  }
}

export type { Ev };
