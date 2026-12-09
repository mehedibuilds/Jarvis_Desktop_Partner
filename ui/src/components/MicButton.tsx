interface Props {
  enabled: boolean; online: boolean; available: boolean;
  pressing: boolean; heardYou: boolean; error: string | null;
  onToggle: (on: boolean) => void; onPress: (down: boolean) => void;
  handsFree: boolean; onHandsFree: (on: boolean) => void;
  wake?: boolean;
}

/** One big control: turn voice on, then talk. Hold it (or Space) to talk when hands-free is off. */
export function MicButton(p: Props) {
  const label = !p.online ? "Brain offline"
    : !p.enabled ? "Turn voice on"
    : p.pressing || p.heardYou ? "Listening…"
    : p.handsFree ? (p.wake ? "Say “Jarvis”" : "Speak, I am listening") : "Hold Space and speak";
  return (
    <div className="micblock">
      {!p.enabled ? (
        <button className="mic" disabled={!p.online} onClick={() => p.onToggle(true)} aria-label="Turn voice on">
          <MicIcon />
          <span>{label}</span>
        </button>
      ) : (
        <button
          className={`mic on${p.pressing || p.heardYou ? " hot" : ""}`}
          onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); p.onPress(true); }}
          onPointerUp={() => p.onPress(false)}
          onPointerCancel={() => p.onPress(false)}
          onKeyDown={(e) => { if (e.code === "Space") e.preventDefault(); }}
          aria-label="Hold to talk"
        >
          <MicIcon />
          <span>{label}</span>
        </button>
      )}
      {p.enabled && (
        <div className="micopts">
          <label className="check">
            <input type="checkbox" checked={p.handsFree} onChange={(e) => p.onHandsFree(e.target.checked)} />
            <span>Hands-free</span>
          </label>
          <button className="linkish" onClick={() => p.onToggle(false)}>Voice off</button>
        </div>
      )}
      {p.enabled && !p.available && <p className="hint warn">No voice key yet. Add a Gemini or Groq key in Settings (hearing) and enable Edge or Gemini voice (speaking).</p>}
      {p.error && <p className="hint warn">{p.error}</p>}
      {p.enabled && !p.error && <p className="hint">{p.wake && p.handsFree ? <>Say “Jarvis”, then your request. Or hold <kbd>Space</kbd> to talk without the name.</> : <>Hold <kbd>Space</kbd> to talk. You can interrupt JARVIS at any time.</>}</p>}
    </div>
  );
}

function MicIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  );
}
