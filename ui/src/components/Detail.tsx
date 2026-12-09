import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import type { State } from "../types";
import { avgToolMs, gauges, missionSummary, safetySummary, tone, ROOMS, STATUS_TEXT } from "../dashboard";
import type { HubId, Room } from "../dashboard";
import { AgentMap } from "./AgentMap";
import { Ledger } from "./Panels";
import { Icon } from "./icons";

export type Open = { kind: "room"; room: Room } | { kind: "hub"; id: HubId };

const PROVIDERS: [string, string][] = [
  ["groq", "Groq"], ["cerebras", "Cerebras"], ["gemini", "Gemini"], ["nvidia_nim", "NVIDIA NIM"],
  ["openrouter", "OpenRouter"], ["ollama", "Ollama (local)"],
];

const TITLE: Record<HubId, string> = {
  mission: "Mission Control", activity: "Live Activity", safety: "Safety & Approvals", system: "System Health & AI Providers",
};

function RoomView({ room }: { room: Room }) {
  return (
    <>
      <p className={`pill ${room.status} big`}><i />{STATUS_TEXT[room.status]}</p>
      <p className="lead">{room.summary}</p>
      <h3>What this agent will do</h3>
      <ul className="bullets">{room.does.map((d) => <li key={d}>{d}</li>)}</ul>
      <p className="callout">{room.note}</p>
      {ROOMS.length > 0 && <p className="muted">Until it is built, nothing here runs and no numbers are shown for it.</p>}
    </>
  );
}

function Mission({ s }: { s: State }) {
  const m = missionSummary(s.turns, s.calls, s.turnCount);
  const recent = s.turns.slice(-8).reverse();
  return (
    <>
      <div className="facts">
        <div><b>{m.total}</b><span>requests</span></div>
        <div><b>{m.running}</b><span>running</span></div>
        <div><b>{m.failed}</b><span>had a failed step</span></div>
      </div>
      <h3>Recent requests</h3>
      {recent.length === 0 ? <p className="muted">Nothing yet. Talk to JARVIS and each request shows up here.</p> : (
        <ul className="rows">
          {recent.map((t) => (
            <li key={t.n}>
              <span className={`dot ${t.done ? "ok" : "run"}`} aria-hidden />
              <span className="txt">{t.text}</span>
              <span className="tag">{t.done ? "done" : "working"}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="muted">JARVIS handles every request itself today. When the specialist agents are built, assigning and priorities appear here.</p>
    </>
  );
}

function Safety({ s }: { s: State }) {
  const x = safetySummary(s.calls);
  const gated = s.calls.filter((c) => c.needs !== "none" || c.status === "blocked").slice(-8).reverse();
  return (
    <>
      <div className="facts">
        <div><b>{x.pending}</b><span>waiting</span></div>
        <div><b>{x.approved}</b><span>approved</span></div>
        <div><b>{x.denied}</b><span>denied</span></div>
        <div><b>{x.blocked}</b><span>blocked</span></div>
      </div>
      {s.hello && <p className={`callout ${s.hello.dry_run ? "safe" : ""}`}>{s.hello.dry_run ? "Dry run is on: actions are described, not done." : "Live mode: approved actions really run on this PC."}</p>}
      <h3>Actions that needed a decision</h3>
      {gated.length === 0 ? <p className="muted">None yet.</p> : (
        <ul className="rows">
          {gated.map((c) => (
            <li key={c.id}>
              <span className={`dot ${c.status === "blocked" || c.status === "declined" ? "bad" : c.status === "waiting" ? "run" : "ok"}`} aria-hidden />
              <span className="txt">{c.tool}</span>
              <span className="tag">{c.status === "waiting" ? "waiting" : c.status === "declined" ? "denied" : c.status === "blocked" ? "blocked" : "approved"}</span>
            </li>
          ))}
        </ul>
      )}
      <h3>How risk is handled</h3>
      <ul className="tiers">
        <li className="t0"><i /><b>T0</b><span>Reads only. Runs freely.</span></li>
        <li className="t1"><i /><b>T1</b><span>Reversible. Runs freely.</span></li>
        <li className="t2"><i /><b>T2</b><span>Needs your tap.</span></li>
        <li className="t3"><i /><b>T3</b><span>Needs a tap and typing yes.</span></li>
      </ul>
    </>
  );
}

function System({ s, openSettings }: { s: State; openSettings?: () => void }) {
  const active = new Set(s.hello?.active ?? []);
  const ms = avgToolMs(s.calls);
  const errors = s.calls.filter((c) => c.status === "failed").length;
  return (
    <>
      <div className="gauges big">
        {gauges(s.stats).map((g) => (
          <div key={g.key} className={`gauge ${tone(g.value)}`}>
            <span>{g.label}</span><b>{g.value === null ? "No data" : `${g.value}%`}</b>
            <small>{g.detail}</small>
          </div>
        ))}
      </div>
      <div className="facts">
        <div><b>{ms === null ? "–" : `${ms} ms`}</b><span>average tool time</span></div>
        <div><b>{errors}</b><span>failed tool calls</span></div>
      </div>
      <h3>AI providers</h3>
      <ul className="rows">
        {PROVIDERS.map(([id, label]) => {
          const ready = active.has(id);
          const uses = s.llmCount[id] ?? 0;
          return (
            <li key={id}>
              <span className={`dot ${ready ? "ok" : "off"}`} aria-hidden />
              <span className="txt">{label}</span>
              <span className="tag">{uses ? `${uses} ${uses === 1 ? "call" : "calls"}` : ready ? "ready" : "no key"}</span>
            </li>
          );
        })}
      </ul>
      {s.hello && active.size === 0 && <p className="callout">No AI model yet. Reflex commands still work. Add a key to unlock the rest.</p>}
      {openSettings && <button className="linkbtn" onClick={openSettings}>Manage keys and models</button>}
    </>
  );
}

export function Detail({ open, s, onClose, openSettings }: { open: Open; s: State; onClose: () => void; openSettings?: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  // onClose is a new function on every App render: keep the latest in a ref so this runs once
  // (before, every stats update pulled focus back to the drawer)
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") closeRef.current(); };
    window.addEventListener("keydown", k);
    return () => { window.removeEventListener("keydown", k); opener?.focus?.(); };
  }, []);
  const title = open.kind === "room" ? open.room.name : TITLE[open.id];
  let body: ReactNode;
  if (open.kind === "room") body = <RoomView room={open.room} />;
  else if (open.id === "mission") body = <Mission s={s} />;
  else if (open.id === "safety") body = <Safety s={s} />;
  else if (open.id === "system") body = <System s={s} openSettings={openSettings} />;
  else body = <><AgentMap s={s} /><Ledger s={s} /></>;
  return (
    <div className="drawer-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className="drawer detail" role="dialog" aria-label={title} tabIndex={-1} ref={ref}>
        <header><h2>{title}</h2><button className="ghost" onClick={onClose} aria-label="Close"><Icon name="close" size={18} /></button></header>
        {body}
      </aside>
    </div>
  );
}
