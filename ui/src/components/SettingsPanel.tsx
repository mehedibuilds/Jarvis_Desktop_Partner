import { useEffect, useRef, useState } from "react";
import type { Account, ProviderInfo, State } from "../types";

type Send = (m: Record<string, unknown>) => void;

function KeyRow({ s, provider, id, label, last4, send }: {
  s: State; provider: string; id: string; label: string; last4: string; send: Send;
}) {
  const t = s.tests[`${provider}:${id}`];
  return (
    <li className="keyrow">
      <span className="klabel">{label}</span>
      <span className="kmask num" aria-label={`ends in ${last4}`}>••••{last4}</span>
      <span className={`ktest ${t ? (t.ok ? "ok" : "bad") : ""}`}>{t ? t.message : ""}</span>
      <button className="mini" onClick={() => send({ type: "settings.test", provider, id })}>Test</button>
      {id !== "env" && <button className="mini danger" onClick={() => send({ type: "settings.remove_key", provider, id })}>Remove</button>}
    </li>
  );
}

function AddKey({ provider, send }: { provider: string; send: Send }) {
  const [key, setKey] = useState("");
  const [label, setLabel] = useState("");
  const submit = () => {
    if (!key.trim()) return;
    send({ type: "settings.add_key", provider, key, label });
    setKey("");          // the key is gone from the screen the moment it is sent
    setLabel("");
  };
  return (
    <form className="addkey" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <input type="password" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" spellCheck={false}
             placeholder="Paste API key" aria-label={`${provider} API key`} />
      <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Name (optional)" aria-label="Key name" maxLength={40} />
      <button type="submit" disabled={!key.trim()}>Add key</button>
    </form>
  );
}

function Provider({ id, p, s, send }: { id: string; p: ProviderInfo; s: State; send: Send }) {
  return (
    <section className="prov">
      <header>
        <h4>{p.label}</h4>
        <span className={`pill ${p.configured ? "ok" : ""}`}>{p.needs_key ? (p.keys.length ? `${p.keys.length} key${p.keys.length > 1 ? "s" : ""}` : "no key") : "local"}</span>
      </header>
      {p.keys.length > 0 && (
        <ul className="keys">
          {p.keys.map((k) => <KeyRow key={k.id} s={s} provider={id} id={k.id} label={k.label} last4={k.last4} send={send} />)}
        </ul>
      )}
      {p.keys.length > 1 && (
        <p className="warn">Extra keys from the same account add no capacity, and stacking accounts on one provider can break its rules. One key per provider is best.</p>
      )}
      {p.needs_key && <AddKey provider={id} send={send} />}
    </section>
  );
}

function ModelSlots({ s, send }: { s: State; send: Send }) {
  const cfg = s.settings!;
  const [draft, setDraft] = useState<Record<string, string>>({});
  const providers = Array.from(new Set(cfg.slots.map((x) => x.provider)));
  return (
    <section className="block">
      <h3>Models</h3>
      <p className="note">Model IDs change often. JARVIS picks one when you add a key. Press Fetch to see what the provider offers today.</p>
      {providers.map((pid) => {
        const list = s.modelLists[pid];
        const hasKey = cfg.providers[pid]?.keys.length;
        return (
          <div key={pid} className="slotgroup">
            <div className="slothead">
              <strong>{cfg.providers[pid]?.label ?? pid}</strong>
              {pid !== "ollama" && (
                <button className="mini" disabled={!hasKey} onClick={() => send({ type: "settings.list_models", provider: pid })}>Fetch</button>
              )}
              {list && !list.ok && <span className="ktest bad">{list.message}</span>}
            </div>
            {cfg.slots.filter((x) => x.provider === pid).map((slot) => (
              <label key={slot.name} className="slot">
                <span>{slot.roles.join(" + ")}</span>
                <input
                  list={`dl-${slot.name}`} spellCheck={false} placeholder="model id"
                  value={draft[slot.name] ?? slot.value}
                  onChange={(e) => setDraft({ ...draft, [slot.name]: e.target.value })}
                  onBlur={() => {
                    const v = draft[slot.name];
                    if (v !== undefined && v !== slot.value) send({ type: "settings.set_model", name: slot.name, value: v });
                  }}
                  onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
                />
                {list?.ok && <datalist id={`dl-${slot.name}`}>{list.models.map((m) => <option key={m} value={m} />)}</datalist>}
              </label>
            ))}
          </div>
        );
      })}
    </section>
  );
}

function AccountCard({ a, send }: { a: Account; send: Send }) {
  const state = !a.installed ? "Not installed" : a.signed_in === true ? "Signed in" : a.signed_in === false ? "Not signed in" : "Installed";
  return (
    <div className="acct">
      <div>
        <strong>{a.label}</strong>
        <span className={`pill ${a.signed_in ? "ok" : ""}`}>{state}</span>
        {a.version && <span className="ver num">{a.version}</span>}
        {!a.installed && <p className="note">{a.install}</p>}
        {a.installed && a.signed_in === null && <p className="note">Sign-in status ei CLI-r bhitor dekha jay.</p>}
      </div>
      <div className="acts">
        <button className="mini" disabled={!a.installed} onClick={() => send({ type: "account.signin", name: a.name })}>Sign in</button>
        <button className="mini" onClick={() => send({ type: "account.status" })}>Recheck</button>
      </div>
    </div>
  );
}

const VOICES = ["Charon", "Orus", "Algenib", "Iapetus", "Fenrir", "Puck", "Kore", "Zephyr", "Aoede", "Leda"];
const EDGE_VOICES: [string, string][] = [
  ["bn-BD-PradeepNeural", "Pradeep (male, Bangladesh)"], ["bn-IN-BashkarNeural", "Bashkar (male, India)"],
  ["bn-BD-NabanitaNeural", "Nabanita (female)"], ["bn-IN-TanishaaNeural", "Tanishaa (female)"],
];

function VoiceBlock({ s, send, playSample }: { s: State; send: Send; playSample: (b64: string, rate: number) => void }) {
  const v = s.settings?.voice;
  const t = s.voiceTest;
  const [busy, setBusy] = useState(false);
  const played = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!t) return;
    setBusy(false);
    if (t.ok && t.pcm && played.current !== t.pcm) { played.current = t.pcm; playSample(t.pcm, t.rate ?? 24000); }
  }, [t, playSample]);
  if (!v) return null;
  const set = (key: string, value: string | boolean | number) => send({ type: "settings.set_voice", key, value });
  return (
    <section className="block">
      <h3>Voice</h3>
      <p className="note">Hearing: Gemini first, Groq Whisper as backup. Speaking: Edge voice first, Gemini voice as backup. Approvals are never given by voice, only by click.</p>
      <label className="field"><span>JARVIS speaks</span>
        <select value={v.speech_lang} onChange={(e) => set("speech_lang", e.target.value)}>
          <option value="bn">Bangla</option>
          <option value="en">English (British butler)</option>
        </select>
      </label>
      <label className="field"><span>Call me</span>
        <input defaultValue={v.address} maxLength={20} onBlur={(e) => e.target.value.trim() && e.target.value !== v.address && set("address", e.target.value.trim().replace(/\s+/g, ""))} />
      </label>
      <label className="check">
        <input type="checkbox" checked={v.greeting} onChange={(e) => set("greeting", e.target.checked)} />
        <span>Greet me when voice turns on</span>
      </label>
      <label className="check">
        <input type="checkbox" checked={v.wake} onChange={(e) => set("wake", e.target.checked)} />
        <span>Answer only when I say “Jarvis”</span>
      </label>
      {v.wake && (
        <label className="field"><span>Keep listening after a reply</span>
          <select value={String(v.wake_window)} onChange={(e) => set("wake_window", Number(e.target.value))}>
            <option value="0">Never, say the name every time</option>
            <option value="15">15 seconds</option>
            <option value="25">25 seconds</option>
            <option value="60">1 minute</option>
          </select>
        </label>
      )}
      <label className="field"><span>Language I hear</span>
        <select value={v.stt_language} onChange={(e) => set("stt_language", e.target.value)}>
          <option value="bn">Bangla (+ English words)</option>
          <option value="en">English</option>
          <option value="">Auto-detect</option>
        </select>
      </label>
      <label className="field"><span>Hearing engine</span>
        <select value={v.stt_first} onChange={(e) => set("stt_first", e.target.value)}>
          <option value="gemini">Gemini first (better Bangla, recommended)</option>
          <option value="groq">Groq Whisper first (higher limits, weaker Bangla)</option>
        </select>
      </label>
      <label className="field"><span>Edge voice (default)</span>
        <select value={v.edge_voice} onChange={(e) => set("edge_voice", e.target.value)}>
          {EDGE_VOICES.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      <label className="field"><span>Edge voice (English mode)</span>
        <select value={v.edge_voice_en} onChange={(e) => set("edge_voice_en", e.target.value)}>
          {[["en-GB-RyanNeural", "Ryan (British, male)"], ["en-GB-ThomasNeural", "Thomas (British, male)"],
            ["en-US-GuyNeural", "Guy (American, male)"], ["en-US-ChristopherNeural", "Christopher (American, male)"]]
            .map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      <label className="field"><span>Gemini voice (backup)</span>
        <select value={v.tts_voice} onChange={(e) => set("tts_voice", e.target.value)}>
          {VOICES.map((x) => <option key={x}>{x}</option>)}
        </select>
      </label>
      <label className="field"><span>Speech model</span>
        <input defaultValue={v.gemini_tts_model} onBlur={(e) => e.target.value !== v.gemini_tts_model && set("gemini_tts_model", e.target.value)} />
      </label>
      <label className="field"><span>Listening model</span>
        <input defaultValue={v.groq_stt_model} onBlur={(e) => e.target.value !== v.groq_stt_model && set("groq_stt_model", e.target.value)} />
      </label>
      <label className="check">
        <input type="checkbox" checked={v.edge_backup} onChange={(e) => set("edge_backup", e.target.checked)} />
        <span>Use Edge voice (free, no quota; unofficial, so it can occasionally fail)</span>
      </label>
      <label className="check">
        <input type="checkbox" checked={v.edge_first} disabled={!v.edge_backup} onChange={(e) => set("edge_first", e.target.checked)} />
        <span>Edge speaks first, Gemini voice is the backup (Gemini's free limit is small, so this is recommended)</span>
      </label>
      <button className="ghost" disabled={busy} onClick={() => { setBusy(true); send({ type: "settings.test_voice" }); }}>
        {busy ? "Testing…" : "Test voice"}
      </button>
      {t && !busy && <p className={`note ${t.ok ? "ok" : "bad"}`} role="status">{t.ok ? "Voice works." : t.message}</p>}
    </section>
  );
}

const KIND_LABEL: Record<string, string> = { identity: "About me", preference: "Preference", fact: "Fact" };

function SaraBlock({ s, send }: { s: State; send: Send }) {
  const info = s.settings?.sara;
  const [url, setUrl] = useState("");
  const [token, setToken] = useState("");
  if (!s.settings) return null;
  const ready = url.trim().length > 8 && token.trim().length >= 24;
  return (
    <section className="block">
      <h3>Sara</h3>
      <p className="note">Connect your Sara agent. Say “Jarvis, ask Sara …” and her answer comes back here. The token is stored in this PC’s credential store and is never shown again.</p>
      {info?.configured && (
        <p className="note">Connected to {info.url} (token ends in {info.last4}).</p>
      )}
      <label className="field"><span>Address</span>
        <input value={url} placeholder={info?.url || "https://sara.example.com"} onChange={(e) => setUrl(e.target.value)} autoComplete="off" spellCheck={false} />
      </label>
      <label className="field"><span>Token</span>
        <input type="password" value={token} placeholder="paste the token" onChange={(e) => setToken(e.target.value)} autoComplete="off" />
      </label>
      <div className="row">
        <button className="mini" disabled={!ready} onClick={() => { send({ type: "settings.set_sara", url: url.trim(), token: token.trim() }); setToken(""); }}>Save</button>
        <button className="mini" disabled={!info?.configured} onClick={() => send({ type: "settings.test_sara" })}>Test connection</button>
        <button className="mini danger" disabled={!info?.configured} onClick={() => send({ type: "settings.clear_sara" })}>Remove</button>
      </div>
    </section>
  );
}

function MemoryBlock({ s, send }: { s: State; send: Send }) {
  const m = s.memory;
  const [text, setText] = useState("");
  const [kind, setKind] = useState("fact");
  const [sure, setSure] = useState(false);
  const add = () => { const t = text.trim(); if (!t) return; send({ type: "memory.add", text: t, kind }); setText(""); };
  return (
    <section className="block">
      <h3>Memory</h3>
      <p className="note">What JARVIS knows about you. It is saved on this PC, but the short profile is sent to the AI model with each request, so keep it to things you are happy to share with it. Passwords, keys and card numbers are never stored.</p>
      <form className="memadd" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <input value={text} maxLength={240} placeholder="e.g. My name is Mehedi" aria-label="New memory" onChange={(e) => setText(e.target.value)} />
        <select value={kind} aria-label="Kind" onChange={(e) => setKind(e.target.value)}>
          {Object.entries(KIND_LABEL).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
        </select>
        <button type="submit" className="ghost" disabled={!text.trim()}>Add</button>
      </form>
      {!m || !m.items.length ? <p className="note">Nothing saved yet. Tell JARVIS about yourself, or add something above.</p> : (
        <ul className="memlist">
          {m.items.map((it) => (
            <li key={it.id}>
              <span className="kind">{KIND_LABEL[it.kind] ?? it.kind}</span>
              <span className="txt">{it.text}</span>
              <button className="ghost" aria-label={`Delete memory: ${it.text}`} onClick={() => send({ type: "memory.delete", id: it.id })}>Delete</button>
            </li>
          ))}
        </ul>
      )}
      {m && m.items.length > 0 && (
        sure ? (
          <p className="note">Delete all {m.count} memories? <button className="ghost" onClick={() => { send({ type: "memory.clear" }); setSure(false); }}>Yes, delete all</button> <button className="ghost" onClick={() => setSure(false)}>Cancel</button></p>
        ) : <button className="ghost" onClick={() => setSure(true)}>Delete all</button>
      )}
    </section>
  );
}

function UpdateBlock({ s, send }: { s: State; send: Send }) {
  const [file, setFile] = useState<string>("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (s.settingsMsg) setBusy(false); }, [s.settingsMsg]);
  const pick = (f: File | undefined) => {
    if (!f) return;
    setFile(f.name);
    setBusy(true);
    const r = new FileReader();
    r.onload = () => {
      const bytes = new Uint8Array(r.result as ArrayBuffer);
      let bin = "";
      for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      send({ type: "app.update", data: btoa(bin) });
    };
    r.onerror = () => setBusy(false);
    r.readAsArrayBuffer(f);
  };
  return (
    <section className="block">
      <h3>App update</h3>
      <p className="note">Version <strong className="num">{s.hello?.version ?? "?"}</strong>. Choose a newer JARVIS zip. JARVIS backs up the current version, installs the update and restarts. Your keys, settings and logs are kept, and if anything fails the old version is restored.</p>
      <label className="filebtn">
        <input type="file" accept=".zip" disabled={busy} onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
        <span className="mini">{busy ? `Updating ${file}…` : "Update from zip file"}</span>
      </label>
    </section>
  );
}

export function SettingsPanel({ s, send, onClose, demo, playSample }: {
  s: State; send: Send; onClose: () => void; demo: boolean; playSample: (b64: string, rate: number) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  // onClose may be a new function on every render; keep the latest in a ref so the
  // effects below run once. (Before: they re-ran every second, stole focus from the
  // key box while typing, and re-asked the brain for settings.)
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    send({ type: "settings.get" });
    send({ type: "account.status" });
    send({ type: "memory.list" });
    ref.current?.focus();
    const esc = (e: KeyboardEvent) => e.key === "Escape" && closeRef.current();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [send]);

  const cfg = s.settings;
  return (
    <div className="drawer-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className="drawer" role="dialog" aria-label="Settings" tabIndex={-1} ref={ref}>
        <header>
          <h2>Settings</h2>
          <button className="ghost" onClick={onClose}>Close</button>
        </header>

        {demo && <p className="banner">Demo mode: nothing here is really saved.</p>}
        {s.settingsMsg && <p className={`banner ${s.settingsMsg.kind}`} role="status">{s.settingsMsg.text}</p>}
        {!cfg ? <p className="note">Loading…</p> : (
          <>
            <p className="note vault">
              {cfg.secure_store
                ? "Keys are stored in Windows Credential Manager. The app can add or remove a key but never read it back, only its last 4 characters."
                : "No OS keyring was found, so keys are kept in a private file only you can read. That is weaker than a keyring."}
            </p>
            <section className="block">
              <h3>API keys</h3>
              {Object.entries(cfg.providers).filter(([, p]) => p.needs_key).map(([id, p]) => (
                <Provider key={id} id={id} p={p} s={s} send={send} />
              ))}
            </section>
            <VoiceBlock s={s} send={send} playSample={playSample} />
            {!demo && <SaraBlock s={s} send={send} />}
            {!demo && <MemoryBlock s={s} send={send} />}
            {!demo && <UpdateBlock s={s} send={send} />}
            <ModelSlots s={s} send={send} />
            <section className="block">
              <h3>Subscription accounts</h3>
              <p className="note">Sign-in happens in your browser. JARVIS never reads the token; it only checks that the CLI is installed and signed in. Used for big coding jobs, not for chat.</p>
              {(s.accounts ?? []).map((a) => <AccountCard key={a.name} a={a} send={send} />)}
              {!s.accounts && <p className="note">Checking…</p>}
            </section>
          </>
        )}
      </aside>
    </div>
  );
}
