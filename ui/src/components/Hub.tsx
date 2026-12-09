import type { State } from "../types";
import { avgToolMs, gauges, missionSummary, safetySummary } from "../dashboard";
import type { HubId, HubLight } from "../dashboard";
import { Icon } from "./icons";
import type { IconName } from "./icons";

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

/** The last dozen requests as dots: done, still running, or with a failed step. */
function MissionViz({ s }: { s: State }) {
  const failed = new Set(s.calls.filter((c) => c.status === "failed").map((c) => c.turn));
  const last = s.turns.slice(-12);
  if (!last.length) return <div className="viz dots empty" aria-hidden>{Array.from({ length: 12 }, (_, i) => <i key={i} />)}</div>;
  return (
    <div className="viz dots" aria-hidden>
      {last.map((t) => <i key={t.n} className={!t.done ? "run" : failed.has(t.n) ? "bad" : "ok"} />)}
    </div>
  );
}

/** A trace that crawls faster while JARVIS is working and flattens when it waits. */
function ActivityViz({ busy }: { busy: boolean }) {
  return (
    <svg className={`viz wave${busy ? " busy" : ""}`} viewBox="0 0 200 30" preserveAspectRatio="none" aria-hidden>
      <g><path d="M0 15h20l6-10 8 22 8-18 6 6h20l6-10 8 22 8-18 6 6h20l6-10 8 22 8-18 6 6h20l6-10 8 22 8-18 6 6h20l6-10 8 22 8-18 6 6h20l6-10 8 22 8-18 6 6h20l6-10 8 22 8-18 6 6h20l6-10 8 22 8-18 6 6h20l6-10 8 22 8-18 6 6" /></g>
    </svg>
  );
}

function SafetyViz({ pending, approved, blocked }: { pending: number; approved: number; blocked: number }) {
  return (
    <div className="viz shield" aria-hidden>
      <span className={`ring${pending ? " alert" : ""}`}><Icon name="shield" size={20} /></span>
      <span><b>{pending}</b>waiting</span><span><b>{approved}</b>approved</span><span><b>{blocked}</b>blocked</span>
    </div>
  );
}

function SystemViz({ s }: { s: State }) {
  return (
    <div className="viz minibars" aria-hidden>
      {gauges(s.stats).map((g) => (
        <span key={g.key} title={g.label}><i style={{ height: `${Math.max(6, g.value ?? 0)}%` }} className={g.value === null ? "none" : ""} /><em>{g.label}</em></span>
      ))}
    </div>
  );
}

interface Card { id: HubId; icon: IconName; title: string; sub: string; line: (s: State) => string }

export const CARDS: Card[] = [
  { id: "mission", icon: "target", title: "Mission Control", sub: "Tasks and progress across your agents",
    line: (s) => { const m = missionSummary(s.turns, s.calls, s.turnCount); return `${plural(m.total, "request")} · ${m.running} running`; } },
  { id: "activity", icon: "pulse", title: "Live Activity", sub: "Actions and tool runs as they happen",
    line: (s) => { const c = s.calls[s.calls.length - 1]; return c ? `Last: ${c.tool}` : "Nothing yet"; } },
  { id: "safety", icon: "shield", title: "Safety & Approvals", sub: "Risky actions: approved, blocked or waiting",
    line: (s) => { const x = safetySummary(s.calls); return s.approval || x.pending ? "Needs your answer" : x.approved + x.blocked + x.denied ? `${x.approved + x.blocked + x.denied} decided so far` : "Nothing waiting"; } },
  { id: "system", icon: "monitor", title: "System Health & AI Providers", sub: "PC load, providers, speed and errors",
    line: (s) => {
      const n = s.hello?.active?.length ?? 0, ms = avgToolMs(s.calls);
      return `${plural(n, "provider")} ready${ms !== null ? ` · ${ms} ms avg tool` : ""}`;
    } },
];

export function Hub({ s, onOpen, lights }: { s: State; onOpen: (id: HubId) => void; lights: Record<HubId, HubLight> }) {
  const x = safetySummary(s.calls);
  const viz = (id: HubId) =>
    id === "mission" ? <MissionViz s={s} />
    : id === "activity" ? <ActivityViz busy={lights.activity === "active"} />
    : id === "safety" ? <SafetyViz pending={x.pending} approved={x.approved} blocked={x.blocked} />
    : <SystemViz s={s} />;
  return (
    <section className="hub" aria-labelledby="hub-t">
      <header className="panelhead">
        <span className="badge"><Icon name="spark" size={22} /></span>
        <div>
          <h2 id="hub-t">Intelligence Hub</h2>
          <p>Monitor · Coordinate · Execute</p>
        </div>
        <span className={`ok-chip ${s.conn === "online" ? "" : "bad"}`}><i />{s.conn === "online" ? "Brain connected" : "Brain offline"}</span>
      </header>
      <div className="cards" data-node="hubcards">
        {CARDS.map((c) => (
          <button key={c.id} className={`hcard ${c.id} lit-${lights[c.id]}`} data-node={`hub:${c.id}`} onClick={() => onOpen(c.id)} aria-label={`${c.title}. Open`}>
            <span className="hicon"><Icon name={c.icon} size={24} /></span>
            <h3>{c.title}</h3>
            <p className="sub">{c.sub}</p>
            {viz(c.id)}
            <p className="live">{c.line(s)}</p>
            <span className="go"><Icon name="arrow" size={16} /></span>
          </button>
        ))}
      </div>
    </section>
  );
}
