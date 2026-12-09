import type { NodeId, State } from "../types";

type Id = "you" | NodeId | "tools";
const PIPE: Id[] = ["you", "reflex", "plan", "gate", "approve", "execute", "tools"];
const X: Record<Id, number> = { you: 44, reflex: 150, plan: 270, gate: 390, approve: 510, execute: 630, tools: 750 };
const Y = 150;

const NAME: Record<Id, string> = {
  you: "You", reflex: "Reflex", plan: "Planner", gate: "Policy gate", approve: "Approval", execute: "Executor", tools: "PC tools",
};
const SUB: Record<Id, string> = {
  you: "voice or text", reflex: "no AI call", plan: "picks tools", gate: "plain code",
  approve: "you decide", execute: "runs & checks", tools: "",
};
const DOING: Partial<Record<Id, string>> = {
  reflex: "matching", plan: "thinking", gate: "checking tier", approve: "waiting for you",
};

const PROVIDERS: [string, string][] = [
  ["groq", "Groq"], ["cerebras", "Cerebras"], ["nvidia_nim", "NVIDIA"], ["gemini", "Gemini"],
  ["openrouter", "OpenRouter"], ["ollama", "Ollama"],
];
const chipX = (i: number) => X.plan + (i - 2.5) * 74;

const WORKERS: { id: string; x: number; name: string; note: string }[] = [
  { id: "research", x: 215, name: "Research", note: "Planned" },
  { id: "developer", x: 325, name: "Developer", note: "Codex, agy: planned" },
];

function edgePath(a: Id, b: Id): string {
  // always a straight run along the rail: a skipped station simply stays unlit
  return `M${X[a]} ${Y} L${X[b]} ${Y}`;
}

function shortModel(m?: string) {
  const t = (m ?? "").split("/").pop() ?? "";
  return t.length > 22 ? t.slice(0, 21) + "…" : t;
}

/** The whole team on one map: who exists, who is working, and which provider answered. */
export function AgentMap({ s }: { s: State }) {
  const turn = s.turns[s.turns.length - 1];
  const seq: Id[] = s.visited.length ? ["you", ...s.visited] : [];
  const pairs: [Id, Id][] = [];
  for (let i = 1; i < seq.length; i++) pairs.push([seq[i - 1], seq[i]]);
  const turnCalls = turn ? s.calls.filter((c) => c.turn === turn.n) : [];
  const finished = turnCalls.filter((c) => c.status === "ok" || c.status === "failed" || c.status === "declined" || c.status === "blocked");
  const toolsUsed = finished.length > 0;
  const lastPair = pairs[pairs.length - 1];
  const doingExec = s.active === "execute" ? turnCalls.find((c) => c.status === "pending")?.tool : undefined;
  const active = new Set(s.hello?.active ?? []);

  return (
    <svg viewBox="0 0 800 292" className="map" role="img" aria-label="JARVIS agents and what they are doing">
      {/* resting rails */}
      <line x1={X.you} y1={Y} x2={X.tools} y2={Y} className="rail" />
      {WORKERS.map((w) => (
        <path key={w.id} d={`M${X.plan} ${Y + 52} L${X.plan} ${Y + 72} L${w.x} ${Y + 92}`} className="rail dashed" />
      ))}
      {PROVIDERS.map(([id], i) => (
        <path key={id} d={`M${chipX(i)} 48 C${chipX(i)} 96 ${X.plan} 92 ${X.plan} ${Y - 20}`} className="rail dashed fine" />
      ))}

      {/* lit path of this turn */}
      {pairs.map(([a, b], i) => (
        <path key={`${a}${b}${i}`} d={edgePath(a, b)} className={`lit${s.busy ? " flow" : ""}`} />
      ))}
      {toolsUsed && <path d={edgePath("execute", "tools")} className={`lit${s.busy ? " flow" : ""}`} />}

      {/* provider chips */}
      {PROVIDERS.map(([id, label], i) => {
        const on = s.busy && s.llm?.provider === id;
        const last = !s.busy && s.llm?.provider === id;
        const ready = active.has(id);
        return (
          <g key={id} transform={`translate(${chipX(i)} 34)`} className={`chip${ready ? " ready" : ""}${on ? " on" : ""}${last ? " last" : ""}`}>
            <title>{ready ? `${label}: ready` : `${label}: no key or model yet (Settings)`}</title>
            <rect x="-33" y="-12" width="66" height="24" rx="12" />
            <text textAnchor="middle" y="4.5">{label}</text>
          </g>
        );
      })}
      {s.llm && s.visited.includes("plan") && (
        <text x={X.plan} y={Y - 46} textAnchor="middle" className="model">{shortModel(s.llm.model)}</text>
      )}

      {/* pipeline stations */}
      {PIPE.map((id, i) => {
        const on = s.active === id;
        const seen = id === "you" ? seq.length > 0 : id === "tools" ? toolsUsed : s.visited.includes(id as NodeId);
        const doing = id === "execute" ? (doingExec ? `running ${doingExec}` : "running") : DOING[id];
        const sub = id === "tools" ? `${s.hello?.tools.length ?? 0} tools` : on && doing ? doing : SUB[id];
        return (
          <g key={id} transform={`translate(${X[id]} ${Y})`} className={`stn${seen ? " seen" : ""}${on ? " on" : ""}`}
             style={{ animationDelay: `${i * 70}ms` }}>
            {on && <circle r="19" className="halo" />}
            <circle r="10" className="dot" />
            <text y="-24" textAnchor="middle" className="name">{NAME[id]}</text>
            <text y="34" textAnchor="middle" className={`sub${on && doing ? " doing" : ""}`}>{sub}</text>
          </g>
        );
      })}

      {/* workers and services that are not built yet: shown so the plan is visible */}
      {WORKERS.map((w, i) => (
        <g key={w.id} transform={`translate(${w.x} ${Y + 100})`} className="stn off" style={{ animationDelay: `${(i + 7) * 70}ms` }}>
          <circle r="8" className="dot" />
          <text y="24" textAnchor="middle" className="name small">{w.name}</text>
          <text y="40" textAnchor="middle" className="sub">{w.note}</text>
        </g>
      ))}
      <g transform={`translate(${X.approve + 20} ${Y + 100})`} className="stn seen on" style={{ animationDelay: "560ms" }}>
        <circle r="8" className="dot" />
        <text y="24" textAnchor="middle" className="name small">Memory</text>
        <text y="40" textAnchor="middle" className="sub">Remembers you</text>
      </g>
      <g transform={`translate(${X.you + 22} ${Y + 100})`}
         className={`stn${s.voice.enabled ? " seen on voice" : " off"}`} style={{ animationDelay: "490ms" }}>
        {s.voice.enabled && <circle r="15" className="halo" />}
        <circle r="8" className="dot" />
        <text y="24" textAnchor="middle" className="name small">Voice</text>
        <text y="40" textAnchor="middle" className="sub">{s.voice.enabled ? "listening" : "off"}</text>
      </g>
      <path d={`M${X.you + 22} ${Y + 92} L${X.you} ${Y + 12}`} className={`rail dashed${s.voice.enabled ? " on" : ""}`} />

      {/* packets: one small light per step, so you can see the hand-over */}
      {lastPair && (
        <circle key={`p-${s.visited.length}-${turn?.n}`} r="5" className="packet">
          <animateMotion dur="0.7s" path={edgePath(lastPair[0], lastPair[1])} fill="freeze" />
          <animate attributeName="opacity" values="1;1;0" keyTimes="0;0.8;1" dur="0.9s" fill="freeze" />
        </circle>
      )}
      {s.llm && s.busy && s.llm.provider && PROVIDERS.some(([id]) => id === s.llm!.provider) && (() => {
        const i = PROVIDERS.findIndex(([id]) => id === s.llm!.provider);
        return (
          <circle key={`llm-${s.llmSeq}`} r="4.5" className="packet ai">
            <animateMotion dur="0.8s" path={`M${chipX(i)} 48 C${chipX(i)} 96 ${X.plan} 92 ${X.plan} ${Y - 20}`} fill="freeze" />
            <animate attributeName="opacity" values="1;1;0" keyTimes="0;0.8;1" dur="1s" fill="freeze" />
          </circle>
        );
      })()}
      {toolsUsed && (
        <circle key={`t-${finished.length}-${turn?.n}`} r="4.5" className="packet tool">
          <animateMotion dur="0.6s" path={edgePath("execute", "tools")} fill="freeze" />
          <animate attributeName="opacity" values="1;1;0" keyTimes="0;0.8;1" dur="0.8s" fill="freeze" />
        </circle>
      )}
    </svg>
  );
}
