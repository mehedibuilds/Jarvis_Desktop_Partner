import type { Ev } from "./types";
import type { Link } from "./link";

/**
 * An in-browser stand-in for the brain, speaking the same events. Used for the
 * portfolio recording (no API keys, no risk to the PC) and for UI tests.
 */
export function startDemo(onEvent: (e: Ev) => void): Link {
  let id = 0;
  let turn = 0;
  let alive = true;
  let busy = false;
  let pendingApproval: { id: string; resolve: (ok: boolean) => void } | null = null;
  const timers: ReturnType<typeof setTimeout>[] = [];
  let cpu = 14;
  let ram = 38;

  const DIRECT = ["stats", "settings.state", "settings.test_result", "settings.models", "account.status", "settings.error", "settings.notice", "settings.voice_test", "voice.audio", "voice.stop"];
  const emit = (type: string, data: Record<string, unknown> = {}) =>
    alive && onEvent({ id: DIRECT.includes(type) ? 0 : ++id, ts: Date.now() / 1000, type, data });

  // ---- fake settings: remembers only the last 4 characters, like the real vault shows
  const prov = (label: string, keys: { id: string; label: string; last4: string; added: number }[], needs = true) =>
    ({ label, needs_key: needs, keys, configured: keys.length > 0 || !needs });
  const cfg = {
    providers: {
      groq: prov("Groq", [{ id: "a1", label: "main", last4: "a3f9", added: 1 }]),
      nvidia_nim: prov("NVIDIA NIM", [{ id: "b1", label: "main", last4: "7c21", added: 1 }]),
      gemini: prov("Google AI Studio (Gemini)", [{ id: "c1", label: "main", last4: "Qx0e", added: 1 }]),
      openrouter: prov("OpenRouter", []),
      ollama: prov("Ollama (local)", [], false),
    } as Record<string, ReturnType<typeof prov>>,
    slots: [
      { name: "GROQ_FAST_MODEL", provider: "groq", roles: ["fast"], value: "llama-3.3-70b-versatile" },
      { name: "NIM_SMART_MODEL", provider: "nvidia_nim", roles: ["smart", "long"], value: "meta/llama-3.3-70b-instruct" },
      { name: "GEMINI_LONG_MODEL", provider: "gemini", roles: ["smart", "long"], value: "gemini-flash-latest" },
      { name: "OPENROUTER_FREE_MODEL", provider: "openrouter", roles: ["fast", "smart"], value: "" },
      { name: "OLLAMA_PRIVATE_MODEL", provider: "ollama", roles: ["private"], value: "" },
    ],
    secure_store: true, store_kind: "KeyringStore", dry_run: true,
    voice: { stt_language: "bn", stt_first: "gemini", groq_stt_model: "whisper-large-v3-turbo", gemini_stt_model: "gemini-flash-lite-latest",
      gemini_tts_model: "gemini-3.8-flash-lite-tts", tts_voice: "Charon", edge_backup: true, edge_first: true, edge_voice: "bn-BD-PradeepNeural", edge_voice_en: "en-GB-RyanNeural", speech_lang: "bn", address: "স্যার", greeting: true, wake: true, wake_window: 25 } as Record<string, unknown>,
  };
  /** A soft two-note chirp as 24 kHz PCM16, so the orb has something to react to without any real TTS. */
  const chirp = (ms: number) => {
    const n = (24000 * ms) / 1000;
    const bytes = new Uint8Array(n * 2);
    const dv = new DataView(bytes.buffer);
    for (let i = 0; i < n; i++) {
      const t = i / 24000, env = Math.sin(Math.PI * (i / n)) ** 2;
      dv.setInt16(i * 2, Math.round(2600 * env * Math.sin(2 * Math.PI * (t < ms / 2000 ? 330 : 440) * t)), true);
    }
    let bin = "";
    bytes.forEach((b) => (bin += String.fromCharCode(b)));
    return btoa(bin);
  };
  const snapshot = () => ({ ...cfg, roles: ["fast", "smart", "long"], active: Object.entries(cfg.providers).filter(([, p]) => p.configured && p.needs_key).map(([k]) => k) });
  const announce = () => emit("providers", { roles: ["fast", "smart", "long"], active: snapshot().active });
  const settings = (msg: Record<string, unknown>) => {
    const k = String(msg.type);
    if (k === "settings.get") emit("settings.state", snapshot());
    else if (k === "settings.add_key") {
      const p = cfg.providers[String(msg.provider)];
      const raw = String(msg.key ?? "").trim();
      if (!p || raw.length < 8) return void emit("settings.error", { message: "that does not look like an API key (8-512 characters, no spaces)" });
      p.keys.push({ id: Math.random().toString(16).slice(2, 6), label: String(msg.label || `key ${p.keys.length + 1}`), last4: raw.slice(-4), added: Date.now() });
      p.configured = true;
      emit("settings.state", snapshot()); announce();
    } else if (k === "settings.remove_key") {
      const p = cfg.providers[String(msg.provider)];
      if (p) { p.keys = p.keys.filter((x) => x.id !== msg.id); p.configured = p.keys.length > 0 || !p.needs_key; }
      emit("settings.state", snapshot()); announce();
    } else if (k === "settings.set_model") {
      const slot = cfg.slots.find((x) => x.name === msg.name);
      if (slot) slot.value = String(msg.value ?? "");
      emit("settings.state", snapshot());
    } else if (k === "settings.test") {
      timers.push(setTimeout(() => emit("settings.test_result", { provider: msg.provider, key_id: msg.id, ok: true, message: "works, 23 models visible" }), 700));
    } else if (k === "settings.list_models") {
      timers.push(setTimeout(() => emit("settings.models", { provider: msg.provider, ok: true, message: "",
        models: ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "gemma2-9b-it", "qwen3-32b"] }), 500));
    } else if (k === "settings.set_voice") {
      cfg.voice[String(msg.key)] = msg.value;
      emit("settings.state", snapshot());
    } else if (k === "settings.test_voice") {
      timers.push(setTimeout(() => emit("settings.voice_test", { ok: true, message: "voice works", rate: 24000, pcm: chirp(700) }), 500));
    } else if (k === "account.status") {
      timers.push(setTimeout(() => emit("account.status", { accounts: [
        { name: "codex", label: "ChatGPT plan (Codex CLI)", installed: true, version: "codex 0.x", signed_in: true, install: "" },
        { name: "antigravity", label: "Google AI Pro plan (Antigravity CLI)", installed: true, version: "agy 1.x", signed_in: null, install: "" },
      ] }), 300));
    } else if (k === "account.signin") {
      emit("settings.notice", { message: "A sign-in window opened. Finish in your browser, then press Recheck." });
    }
  };
  const wait = (ms: number) => new Promise<void>((r) => timers.push(setTimeout(r, ms)));

  emit("hello", {
    version: "demo", session_id: "demo", roles: ["fast", "smart", "long", "private"],
    tools: Array.from({ length: 13 }, (_, i) => `tool_${i}`), dry_run: true, scope: "local", active: ["groq", "nvidia_nim", "gemini"],
    voice: { enabled: false, state: "off", available: true }, busy: false,
  });
  const statsTimer = setInterval(() => {
    cpu = Math.max(4, Math.min(70, cpu + (Math.random() - 0.5) * 9));
    ram = Math.max(30, Math.min(60, ram + (Math.random() - 0.5) * 1.5));
    emit("stats", { cpu: +cpu.toFixed(1), ram: +ram.toFixed(1), ram_used_gb: +(ram * 0.24).toFixed(1), ram_total_gb: 24 });
  }, 1500);

  const callEvent = (n: number, cid: string, tool: string, args: object, tier: number, needs: string) =>
    emit("tool.call", { turn: n, call_id: cid, tool, args, tier, needs, allow: true, reason: needs === "none" ? "allowed" : "needs approval" });

  async function reflexTurn(n: number, text: string) {
    emit("node", { turn: n, node: "reflex" });
    emit("mode", { turn: n, mode: "reflex" });
    await wait(260);
    emit("node", { turn: n, node: "gate" });
    const vol = /volume\s*(\d+)/i.exec(text);
    const apps = vol ? [] : text.replace(/\b(khulo|kholo|open)\b/gi, "").split(/\s+ar\s+|\s+and\s+|,/i)
      .map((a) => a.trim()).filter(Boolean).map((a) => (/code/i.test(a) ? "vscode" : a.toLowerCase()));
    const calls = vol
      ? [{ tool: "set_volume", args: { level: Number(vol[1]) } }]
      : apps.map((name) => ({ tool: "open_app", args: { name } }));
    calls.forEach((c, i) => callEvent(n, `r${i}`, c.tool, c.args, 1, "none"));
    await wait(220);
    emit("node", { turn: n, node: "approve" });
    emit("node", { turn: n, node: "execute" });
    for (let i = 0; i < calls.length; i++) {
      await wait(380);
      emit("tool.result", { turn: n, call_id: `r${i}`, tool: calls[i].tool, ok: true, message: "done", ms: 38 + i * 17 });
    }
    emit("reply", { turn: n, text: vol ? `Volume set to ${vol[1]}%.` : `Opened ${apps.join(" and ")}.` });
  }

  async function llmTurn(n: number, text: string) {
    const risky = /bondho|shutdown|off koro|restart/i.test(text);
    emit("node", { turn: n, node: "reflex" });
    emit("mode", { turn: n, mode: "fast" });
    await wait(300);
    emit("node", { turn: n, node: "plan" });
    await wait(900);
    emit("llm", { turn: n, role: "fast", model: "llama-3.3-70b-versatile", provider: "groq" });
    emit("node", { turn: n, node: "gate" });
    const tool = risky ? "shutdown_pc" : "system_status";
    callEvent(n, "c1", tool, risky ? { delay_seconds: 3600 } : {}, risky ? 2 : 0, risky ? "tap" : "none");
    await wait(350);
    emit("node", { turn: n, node: "approve" });
    let ok = true;
    if (risky) {
      const aid = "demo" + n;
      emit("approval.request", {
        approval_id: aid, turn: n, expires_at: Date.now() / 1000 + 45,
        items: [{ index: 0, tool, args: { delay_seconds: 3600 }, needs: "tap", reason: "shutdown needs a tap" }],
      });
      ok = await new Promise<boolean>((resolve) => {
        pendingApproval = { id: aid, resolve };
        timers.push(setTimeout(() => resolve(false), 45000));
      });
      pendingApproval = null;
      emit("approval.resolved", { approval_id: aid, outcome: ok ? "approved" : "denied" });
    }
    emit("node", { turn: n, node: "execute" });
    await wait(500);
    emit("tool.result", {
      turn: n, call_id: "c1", tool, ok, ms: ok ? 87 : 0,
      message: ok ? (risky ? "shutdown in 3600s" : "cpu ok") : "user declined",
    });
    emit("node", { turn: n, node: "plan" });
    await wait(700);
    emit("llm", { turn: n, role: "fast", model: "llama-3.3-70b-versatile", provider: "groq" });
    emit("reply", {
      turn: n,
      text: !ok ? "Okay, I did not do it."
        : risky ? "Shutdown in 1 hour. Say 'cancel' to stop it."
        : `CPU ${cpu.toFixed(0)}%, memory ${ram.toFixed(0)}%. All normal.`,
    });
  }

  const HEARD = ["volume 40 koro", "chrome ar vs code khulo", "cpu ar ram kemon", "ek ghonta pore pc bondho koro"];
  let heardIdx = 0;
  let speakTimer: ReturnType<typeof setTimeout>[] = [];
  const stopSpeaking = () => { speakTimer.forEach(clearTimeout); speakTimer = []; emit("voice.stop"); };

  function startTurn(text: string, spoken: boolean) {
    if (busy) return void emit("error", { message: "JARVIS is still working on the last request. Ask again when it finishes." });
    busy = true;
    const n = ++turn;
    emit("turn.start", { turn: n, text });
    // demo only: pretend the matching specialist picks the request up (the real brain sends the same event when an agent exists)
    const who = /research|competitor|fact/i.test(text) ? ["research", "Researching sources"] : /seo|keyword|rank/i.test(text) ? ["seo", "Checking keywords"]
      : /sara/i.test(text) ? ["sara", "Talking to Sara"] : /model|prompt|agent/i.test(text) ? ["engineer", "Comparing models"] : null;
    if (who) {
      emit("agent.state", { id: who[0], state: "working", task: who[1] });
      timers.push(setTimeout(() => emit("agent.state", { id: who[0], state: "idle" }), 7000));
    }
    const reflex = /^(volume\s*\d+|.*(khulo|open).*)/i.test(text.trim()) && text.split(/\s+/).length <= 8;
    (reflex ? reflexTurn(n, text) : llmTurn(n, text))
      .then(() => {
        if (!spoken) return;
        emit("voice.state", { enabled: true, state: "speaking", available: true });
        for (let i = 0; i < 3; i++) speakTimer.push(setTimeout(() => emit("voice.audio", { turn: n, seq: i + 1, last: false, rate: 24000, pcm: chirp(420) }), i * 380));
        speakTimer.push(setTimeout(() => emit("voice.audio", { turn: n, seq: 4, last: true, rate: 24000, pcm: "" }), 3 * 380));
        speakTimer.push(setTimeout(() => emit("voice.state", { enabled: true, state: "idle", available: true }), 1500));
      })
      .catch(() => undefined)
      .finally(() => {
        busy = false;
        emit("turn.end", { turn: n });
      });
  }

  return {
    send(msg) {
      if (msg.type === "say" && typeof msg.text === "string") {
        startTurn(msg.text, false);
      } else if (msg.type === "approve" && pendingApproval && msg.approval_id === pendingApproval.id) {
        const answers = (msg.answers ?? {}) as Record<string, boolean>;
        pendingApproval.resolve(Object.values(answers).some(Boolean));
      } else if (typeof msg.type === "string" && (msg.type.startsWith("settings.") || msg.type.startsWith("account."))) {
        settings(msg);
      } else if (msg.type === "voice") {
        const on = !!msg.enabled;
        emit("voice.state", { enabled: on, state: on ? "idle" : "off", available: true });
      } else if (msg.type === "voice.audio") {
        if (busy) return void emit("voice.error", { message: "still handling the last thing you said" });
        const text = HEARD[heardIdx++ % HEARD.length];
        emit("voice.state", { enabled: true, state: "transcribing", available: true });
        timers.push(setTimeout(() => { emit("voice.heard", { text }); startTurn(text, true); }, 650));
      } else if (msg.type === "voice.interrupt") {
        stopSpeaking();
        emit("voice.state", { enabled: true, state: "idle", available: true });
      }
    },
    close() {
      alive = false;
      clearInterval(statsTimer);
      timers.forEach(clearTimeout);
    },
  };
}
