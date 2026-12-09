import { useState } from "react";
import { Icon } from "./icons";

interface Props {
  online: boolean; busy: boolean; voiceOn: boolean;
  onSend: (t: string) => void; onToggleVoice: (on: boolean) => void;
}

/** One place to talk or type. The mic toggles voice; Enter sends text. */
export function ConversationBar({ online, busy, voiceOn, onSend, onToggleVoice }: Props) {
  const [v, setV] = useState("");
  const submit = () => {
    const t = v.trim();
    if (!t || !online || busy) return;
    onSend(t);
    setV("");
  };
  return (
    <form className="convbar" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <span className="cb-icon"><Icon name="spark" size={20} /></span>
      <label className="cb-field">
        <span className="cb-title">One Conversation</span>
        <input
          value={v} onChange={(e) => setV(e.target.value)} disabled={!online} autoComplete="off" aria-label="Message JARVIS"
          placeholder={!online ? "Not connected to the brain" : busy ? "JARVIS is working…" : "Ask JARVIS anything, in Bangla or English"}
        />
      </label>
      <button type="button" className={`cb-mic${voiceOn ? " on" : ""}`} disabled={!online} aria-pressed={voiceOn}
              aria-label={voiceOn ? "Turn voice off" : "Turn voice on"} onClick={() => onToggleVoice(!voiceOn)}>
        <Icon name="mic" size={20} />
      </button>
      <button type="submit" className="cb-send" disabled={!online || busy || !v.trim()} aria-label="Send"><Icon name="send" size={18} /></button>
    </form>
  );
}
