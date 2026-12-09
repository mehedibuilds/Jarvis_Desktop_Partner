import { useEffect, useRef, useState } from "react";
import type { Approval, Call, State, Turn } from "../types";

const TIER: Record<number, { name: string; hint: string }> = {
  [-1]: { name: "Invalid", hint: "arguments were not valid" },
  0: { name: "T0", hint: "read only" },
  1: { name: "T1", hint: "reversible" },
  2: { name: "T2", hint: "needs a tap" },
  3: { name: "T3", hint: "high risk" },
  4: { name: "T4", hint: "forbidden" },
};

const STATUS: Record<Call["status"], string> = {
  pending: "running", waiting: "waiting for you", ok: "done", failed: "failed", blocked: "blocked", declined: "declined",
};

const MODE_NAME: Record<string, string> = { reflex: "Reflex", fast: "Planned", careful: "Careful", deep: "Deep" };
const MODE_HINT: Record<string, string> = {
  reflex: "no AI call", fast: "1-2 AI calls", careful: "stronger model", deep: "deep",
};

function argText(a: Record<string, unknown>) {
  const t = Object.entries(a).map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`).join("  ");
  return t || "no arguments";
}

function CallRow({ c }: { c: Call }) {
  const tier = TIER[c.tier] ?? TIER[-1];
  return (
    <li className={`call t${c.tier} ${c.status}`} title={c.reason}>
      <span className="notch" aria-hidden />
      <div className="body">
        <div className="line1">
          <strong>{c.tool}</strong>
          <span className="tier">{tier.name}: {tier.hint}</span>
        </div>
        <div className="args">{argText(c.args)}</div>
        {c.message && c.status !== "ok" && <div className="why">{c.message}</div>}
      </div>
      <div className="out">
        <span className="status">{STATUS[c.status]}</span>
        {c.ms !== undefined && c.status !== "waiting" && <span className="ms">{c.ms} ms</span>}
      </div>
    </li>
  );
}

function TurnBlock({ t, calls, model }: { t: Turn; calls: Call[]; model?: string }) {
  return (
    <li className={`turn ${t.done ? "done" : "live"}`}>
      <p className="said">{t.text}</p>
      <div className="via">
        {t.mode && <span className={`mode ${t.mode}`}>{MODE_NAME[t.mode]}</span>}
        {t.mode && <span>{MODE_HINT[t.mode]}</span>}
        {model && t.mode !== "reflex" && <span>{model}</span>}
      </div>
      {calls.length > 0 && <ul className="calls" aria-label="Tool calls">{calls.map((c) => <CallRow key={c.id} c={c} />)}</ul>}
      {t.reply ? <p className="jv">{t.reply}</p>
        : !t.done ? <p className="jv working" aria-label="working"><i /><i /><i /></p> : null}
    </li>
  );
}

/** Everything JARVIS did for each request, on one spine. Kept out of the way until you open it. */
export function Ledger({ s }: { s: State }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });   // braces: newer Chromium returns a Promise, which React rejects as a cleanup
  }, [s.turns, s.calls.length, s.notices.length, s.busy]);
  const notices = s.notices;
  return (
    <section className="ledger" aria-label="Activity">
      <h2>Activity</h2>
      {!s.turns.length && !notices.length ? (
        <p className="empty">Nothing yet. Each request will appear here with the tools it used.</p>
      ) : (
        <ol className="turns" aria-live="polite">
          {s.turns.map((t) => (
            <TurnBlock key={t.n} t={t} calls={s.calls.filter((c) => c.turn === t.n)}
                       model={t.n === s.turns[s.turns.length - 1].n ? s.llm?.model?.split("/").pop() : undefined} />
          ))}
        </ol>
      )}
      {notices.slice(-3).map((n, i) => <p key={i} className="notice">{n.text}</p>)}
      <div ref={end} />
    </section>
  );
}

export function ApprovalCard({ a, onAnswer, offline = false }: { a: Approval; onAnswer: (ok: boolean, confirm?: string) => void; offline?: boolean }) {
  const deny = useRef<HTMLButtonElement>(null);
  useEffect(() => { deny.current?.focus(); }, []);          // the safe answer has focus, so Enter never allows by accident
  const [left, setLeft] = useState(() => Math.max(0, a.expiresAt - Date.now() / 1000));
  const [typed, setTyped] = useState("");
  const total = useRef(Math.max(1, a.expiresAt - Date.now() / 1000));
  useEffect(() => {
    const t = setInterval(() => setLeft(Math.max(0, a.expiresAt - Date.now() / 1000)), 250);
    return () => clearInterval(t);
  }, [a.expiresAt]);
  const high = a.items.some((i) => i.needs === "fingerprint");
  const ready = !high || typed.trim().toLowerCase() === "yes";

  return (
    <section className="approval" role="alertdialog" aria-labelledby="ap-title">
      <div className="ap-head">
        <h2 id="ap-title">{high ? "High-risk action. Please confirm" : "JARVIS needs your OK before doing this"}</h2>
        <span className="count">{Math.ceil(left)}s</span>
      </div>
      <ul>
        {a.items.map((i) => (
          <li key={i.index}>
            <strong>{i.tool}</strong> <span className="args">{argText(i.args)}</span>
            <div className="why">{i.reason}</div>
          </li>
        ))}
      </ul>
      {high && (
        <label className="typed">
          <span>Type <b>yes</b> to allow</span>
          <input value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} />
        </label>
      )}
      {offline && <p className="why">Reconnecting to the brain. You can answer once it is back.</p>}
      <div className="ap-actions">
        <button className="deny" ref={deny} disabled={offline} onClick={() => onAnswer(false)}>Deny</button>
        <button className="allow" disabled={!ready || offline} onClick={() => onAnswer(true, high ? typed : undefined)}>Allow</button>
      </div>
      <div className="bar" aria-hidden><i style={{ width: `${(left / total.current) * 100}%` }} /></div>
    </section>
  );
}

export function Composer({ disabled, busy, onSend }: { disabled: boolean; busy: boolean; onSend: (t: string) => void }) {
  const [v, setV] = useState("");
  const submit = () => {
    const t = v.trim();
    if (!t || disabled || busy) return;
    onSend(t);
    setV("");
  };
  return (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <textarea
        value={v} rows={1} aria-label="Message JARVIS" disabled={disabled}
        placeholder={disabled ? "Not connected to the brain" : busy ? "JARVIS is working…" : "Message JARVIS"}
        onChange={(e) => setV(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
      />
      <button type="submit" disabled={disabled || busy || !v.trim()}>Send</button>
    </form>
  );
}

function Meter({ label, value, detail }: { label: string; value: number; detail: string }) {
  return (
    <div className="meter">
      <div className="mrow"><span>{label}</span><span className="num">{detail}</span></div>
      <div className="mbar"><i style={{ width: `${Math.min(100, value)}%` }} className={value > 85 ? "hot" : ""} /></div>
    </div>
  );
}

export function Vitals({ s }: { s: State }) {
  return (
    <div className="vitals">
      {s.stats ? (
        <>
          <Meter label="CPU" value={s.stats.cpu} detail={`${Math.round(s.stats.cpu)}%`} />
          <Meter label="Memory" value={s.stats.ram} detail={`${s.stats.ram_used_gb} of ${s.stats.ram_total_gb} GB`} />
        </>
      ) : (
        <p className="empty">PC stats appear here once connected.</p>
      )}
    </div>
  );
}
