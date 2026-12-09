import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { BRAIN_URL, connectBrain, loadToken, saveToken } from "./link";
import type { Link } from "./link";
import { startDemo } from "./demo";
import { initialState, reduce } from "./state";
import { useVoice } from "./voice";
import { Orb } from "./components/Orb";
import type { OrbMood } from "./components/Orb";
import { SettingsPanel } from "./components/SettingsPanel";
import { ApprovalCard } from "./components/Panels";
import { House } from "./components/House";
import { Hub } from "./components/Hub";
import { Detail } from "./components/Detail";
import type { Open } from "./components/Detail";
import { ConversationBar } from "./components/ConversationBar";
import { Icon } from "./components/icons";
import { Links } from "./components/Links";
import { activeLinks, clock, liveAgents, gauges, greetingFor, hubLights, missionSummary, tone } from "./dashboard";
import { MicButton } from "./components/MicButton";

const DEMO_ENABLED = import.meta.env.VITE_ENABLE_DEMO === "1";

function Offline({ conn }: { conn: string }) {
  if (conn === "online" || conn === "auth-failed") return null;
  return (
    <div className="offline" role="status">
      <strong>{conn === "connecting" ? "Connecting to the brain…" : "The brain is not running"}</strong>
      <p>Start JARVIS from the Desktop icon (or run <code>python -m brain.serve</code>). This window connects on its own.</p>
    </div>
  );
}

export default function App() {
  const [s, dispatch] = useReducer(reduce, initialState);
  const lastId = useRef(0);
  lastId.current = s.lastId;
  const link = useRef<Link | null>(null);
  // Demo mode is for screen recordings only: it exists only in a build made with VITE_ENABLE_DEMO=1.
  const demoFromUrl = DEMO_ENABLED && new URLSearchParams(location.search).has("demo");
  const [demo, setDemo] = useState(demoFromUrl);
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [paste, setPaste] = useState("");
  const [showSettings, setShowSettings] = useState(false);
  const [handsFree, setHandsFree] = useState(() => { try { return localStorage.getItem("jarvis.handsfree") !== "0"; } catch { return true; } });
  const rootRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState<Open | null>(null);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => { const i = setInterval(() => setNow(new Date()), 30_000); return () => clearInterval(i); }, []);
  const voiceEv = useRef<(ev: import("./types").Ev) => void>(() => undefined);
  const onEvent = useCallback((ev: import("./types").Ev) => { voiceEv.current(ev); dispatch({ kind: "event", ev }); }, []);

  useEffect(() => { void loadToken().then(setToken); }, []);

  // After an update the brain reports a newer version than this page was built for: load the new page once.
  const brainVersion = s.hello?.version;
  useEffect(() => {
    if (demo || !brainVersion || brainVersion === __APP_VERSION__) return;
    try {
      const last = Number(sessionStorage.getItem("jarvis.reloaded") ?? 0);
      if (Date.now() - last < 60_000) return;          // never loop
      sessionStorage.setItem("jarvis.reloaded", String(Date.now()));
    } catch { /* storage blocked: reload once anyway */ }
    location.reload();
  }, [brainVersion, demo]);

  useEffect(() => {
    if (demo) {
      dispatch({ kind: "reset" });
      dispatch({ kind: "conn", conn: "online" });
      const d = startDemo(onEvent);
      link.current = d;
      return () => { d.close(); link.current = null; };
    }
    if (!token) return;
    dispatch({ kind: "reset" });
    const l = connectBrain({
      url: BRAIN_URL, token, getLastId: () => lastId.current,
      onEvent,
      onConn: (conn) => dispatch({ kind: "conn", conn }),
    });
    link.current = l;
    return () => { l.close(); link.current = null; };
  }, [demo, token, onEvent]);

  const send = useCallback((m: Record<string, unknown>) => link.current?.send(m), []);
  const speakingNow = s.voice.state === "speaking";
  const io = useVoice({
    enabled: s.voice.enabled && s.conn === "online", handsFree,
    blocked: s.busy && !speakingNow, send,
  });
  voiceEv.current = io.onBrainEvent;
  const toggleHandsFree = (v: boolean) => { setHandsFree(v); try { localStorage.setItem("jarvis.handsfree", v ? "1" : "0"); } catch { /* storage unavailable */ } };

  const lastTurn = s.turns[s.turns.length - 1];
  const mood: OrbMood = useMemo(() => {
    if (s.conn !== "online") return "off";
    if (s.approval) return "waiting";
    if (s.voice.enabled && io.error) return "error";
    if (io.speaking || speakingNow) return "speaking";
    if (io.heardYou || io.pressing) return "listening";
    if (s.busy || s.voice.state === "transcribing" || s.voice.state === "thinking") return lastTurn?.mode === "reflex" ? "snap" : "thinking";
    if (s.voice.enabled) return "listening";
    return "idle";
  }, [s.conn, s.approval, s.busy, s.voice.enabled, s.voice.state, lastTurn?.mode, io.error, io.speaking, io.heardYou, io.pressing, speakingNow]);

  const stateWord: Record<OrbMood, string> = {
    off: "Offline", idle: "Voice off", listening: "Listening", thinking: "Thinking", speaking: "Speaking",
    waiting: "Waiting for you", error: "Mic problem", snap: "On it",
  };

  const online = s.conn === "online";
  const connText = demo ? "Demo mode"
    : s.conn === "online" ? "Brain connected"
    : s.conn === "connecting" ? "Connecting…"
    : s.conn === "auth-failed" ? "Token not accepted"
    : s.conn === "forbidden" ? "App not allowed"
    : "Brain offline";

  const modal = !!open || showSettings || !!s.approval;
  const inert = modal ? true : undefined;               // keyboard focus and screen readers stay in the open dialog
  const cl = clock(now);
  const agents = liveAgents(s.agents, now.getTime() / 1000);
  const working = Object.keys(agents);
  const lights = hubLights({
    online, busy: s.busy, hasStats: !!s.stats, approval: !!s.approval,
    running: missionSummary(s.turns, s.calls, s.turnCount).running, agentsWorking: working.length,
  });
  const links = activeLinks(working, lights);
  const who = s.hello?.user || "";
  return (
    <div className="app dash" ref={rootRef}>
      <header className="top" inert={inert}>
        <span className="avatar" aria-hidden><Icon name="user" size={22} /></span>
        <div className="hello">
          <b>{greetingFor(now)}{who ? `, ${who}` : ""}</b>
          <span>Ready when you are.</span>
        </div>
        <h1 className="brandword">JARVIS<small>Your Personal AI Operating System</small></h1>
        <div className="topright">
          <span className="clock"><Icon name="calendar" size={16} />{cl.date}<b>{cl.time}</b></span>
          <span className={`chip-s ${demo ? "demo" : s.conn}`}><i />{connText}</span>
          {online && s.hello && (
            <span className={`chip-s ${s.hello.dry_run ? "safe" : "live"}`} title={s.hello.dry_run ? "Actions are described, not done" : "Actions really run on this PC"}>
              {s.hello.dry_run ? "Dry run" : "Live"}
            </span>
          )}
          <button className="ghost" onClick={() => setOpen({ kind: "hub", id: "activity" })}>Activity</button>
          {s.hello?.scope !== "remote" && (
            <button className="ghost" disabled={!online} title={online ? "" : "Settings open once the brain is connected"}
                    onClick={() => setShowSettings(true)}>Settings</button>
          )}
          {DEMO_ENABLED && (
            <button className="ghost" onClick={() => setDemo((d) => !d)} aria-pressed={demo}>{demo ? "Leave demo" : "Demo mode"}</button>
          )}
        </div>
      </header>

      <Links root={rootRef} active={links} online={online} />
      <div className="house-col" inert={inert}><House online={online} agents={agents} onOpen={(room) => setOpen({ kind: "room", room })} /></div>

      <main className="core" inert={inert}>
        {!demo && <Offline conn={s.conn} />}
        <div className={`brain-node${online ? " on" : ""}`} title={online ? "Brain connected" : "Brain not connected"}>
          <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M9 4a3 3 0 0 0-3 3v.3A3.2 3.2 0 0 0 4 10.5c0 .9.4 1.7 1 2.3A3.4 3.4 0 0 0 5.5 17 3 3 0 0 0 9 20h.5V4zM15 4a3 3 0 0 1 3 3v.3a3.2 3.2 0 0 1 2 3.2c0 .9-.4 1.7-1 2.3a3.4 3.4 0 0 1-.5 4.2A3 3 0 0 1 15 20h-.5V4z" />
            <path d="M12 4v16M9.5 9H12M12 13h2.5" />
          </svg>
        </div>
        <div className="orbwrap" data-node="orb"><Orb mood={mood} level={io.level} power={online ? 1 : 0.2} /></div>
        <p className={`orbstate ${mood}`} aria-live="polite">{stateWord[mood]}</p>
        <MicButton
          enabled={s.voice.enabled} online={online} available={s.voice.available || demo}
          pressing={io.pressing} heardYou={io.heardYou} error={io.error}
          onToggle={(v) => send({ type: "voice", enabled: v })}
          onPress={io.setPressing}
          handsFree={handsFree} onHandsFree={toggleHandsFree}
          wake={s.settings?.voice?.wake ?? true}
        />
        <div className="gauges" aria-label="PC health">
          {gauges(s.stats).map((g) => (
            <button key={g.key} className={`gauge ${tone(g.value)}`} onClick={() => setOpen({ kind: "hub", id: "system" })}>
              <span>{g.label}</span>
              <b>{g.value === null ? "No data" : `${g.value}%`}</b>
              <i aria-hidden><u style={{ width: `${g.value ?? 0}%` }} /></i>
            </button>
          ))}
        </div>
      </main>

      <div className="hub-col" inert={inert}><Hub s={s} lights={lights} onOpen={(id) => setOpen({ kind: "hub", id })} /></div>

      <footer className="bottom" inert={inert}>
        <ConversationBar online={online} busy={s.busy} voiceOn={s.voice.enabled}
                         onSend={(text) => send({ type: "say", text })} onToggleVoice={(v) => send({ type: "voice", enabled: v })} />
      </footer>

      {s.approval && (
        <div className="approval-layer">
          <ApprovalCard
            key={s.approval.id} a={s.approval} offline={!online}
            onAnswer={(ok, confirm) =>
              send({ type: "approve", approval_id: s.approval!.id, confirm,
                     answers: Object.fromEntries(s.approval!.items.map((i) => [String(i.index), ok])) })}
          />
        </div>
      )}

      {open && <Detail open={open} s={s} onClose={() => setOpen(null)}
                       openSettings={s.hello?.scope !== "remote" && online ? () => { setOpen(null); setShowSettings(true); } : undefined} />}

      {showSettings && online && (
        <SettingsPanel s={s} send={send} demo={demo} playSample={io.playSample} onClose={() => setShowSettings(false)} />
      )}

      {!demo && (s.conn === "auth-failed" || token === null) && (
        <div className="gate" role="dialog" aria-label="Connect to brain">
          <form onSubmit={(e) => { e.preventDefault(); if (paste.trim()) { saveToken(paste); setToken(paste.trim()); } }}>
            <h2>Connect to the brain</h2>
            <p>Start the brain first. Then run <code>Get-Content "$HOME\.jarvis\token"</code> in PowerShell and paste the result here.</p>
            <input value={paste} onChange={(e) => setPaste(e.target.value)} placeholder="token" aria-label="Token" autoFocus />
            <button type="submit">Connect</button>
          </form>
        </div>
      )}
    </div>
  );
}
