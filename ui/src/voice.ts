import { useCallback, useEffect, useRef, useState } from "react";
import type { MutableRefObject } from "react";
import { Vad, downsample, encodeWav, pcm16ToFloat, rms, toBase64 } from "./audio";
import type { Ev } from "./types";

/** Plays the brain's spoken sentences back to back, and can be cut off at once (barge-in). */
export class PcmPlayer {
  private ctx: AudioContext | null = null;
  private an: AnalyserNode | null = null;
  private next = 0;
  private live = new Set<AudioBufferSourceNode>();
  private ended = true;           // true once the brain says "last" and everything has played
  private buf = new Uint8Array(512);
  private lastAt = 0;             // when audio last arrived
  private decoding: Promise<void> = Promise.resolve();   // keeps decoded (mp3) chunks in order

  get playing() {
    // if the brain never sends "last" (dropped connection), give up after a few quiet seconds
    if (!this.ended && this.live.size === 0 && performance.now() - this.lastAt > 8000) this.ended = true;
    return !this.ended || this.live.size > 0;
  }

  private ensure() {
    if (!this.ctx) {
      this.ctx = new AudioContext();
      this.an = this.ctx.createAnalyser();
      this.an.fftSize = 512;
      this.an.connect(this.ctx.destination);
    }
    if (this.ctx.state === "suspended") void this.ctx.resume();
    return this.ctx;
  }

  /** Raw 16-bit PCM from Gemini, or an encoded file (mp3 from the backup voice). */
  enqueue(b64: string, rate: number, mime = "audio/pcm") {
    if (!b64) return;
    const ctx = this.ensure();
    this.ended = false;
    this.lastAt = performance.now();
    if (!mime.startsWith("audio/pcm") && !mime.startsWith("audio/l16")) {
      const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      this.decoding = this.decoding.then(async () => {
        try { this.schedule(await ctx.decodeAudioData(bytes.buffer)); } catch { /* undecodable chunk: skip it */ }
      });
      return;
    }
    const samples = pcm16ToFloat(b64);
    if (!samples.length) return;
    const b = ctx.createBuffer(1, samples.length, rate);
    b.copyToChannel(samples as Float32Array<ArrayBuffer>, 0);
    this.schedule(b);
  }

  private schedule(b: AudioBuffer) {
    const ctx = this.ctx!;
    const src = ctx.createBufferSource();
    src.buffer = b;
    src.connect(this.an!);
    const at = Math.max(ctx.currentTime + 0.03, this.next);
    src.start(at);
    this.next = at + b.duration;
    this.live.add(src);
    src.onended = () => { this.live.delete(src); };
  }

  finish() { void this.decoding.then(() => { this.ended = true; }); }

  stop() {
    for (const s of this.live) { try { s.onended = null; s.stop(); } catch { /* already stopped */ } }
    this.live.clear();
    this.ended = true;
    this.next = 0;
    this.decoding = Promise.resolve();
  }

  level(): number {
    if (!this.an || !this.playing) return 0;
    this.an.getByteTimeDomainData(this.buf);
    let sum = 0;
    for (const v of this.buf) sum += ((v - 128) / 128) ** 2;
    return Math.min(1, Math.sqrt(sum / this.buf.length) * 4);
  }

  playPcm(b64: string, rate: number) { this.stop(); this.enqueue(b64, rate); this.finish(); }

  close() { this.stop(); void this.ctx?.close(); this.ctx = null; this.an = null; }
}

export interface VoiceIO {
  level: MutableRefObject<number>;     // 0..1: your voice while listening, JARVIS's while speaking
  heardYou: boolean;                   // the detector thinks you are talking right now
  speaking: boolean;
  error: string | null;
  pressing: boolean;
  onBrainEvent: (ev: Ev) => void;
  playSample: (b64: string, rate: number) => void;
  setPressing: (down: boolean) => void;
}

interface Opts {
  enabled: boolean;
  handsFree: boolean;
  /** true while the brain is working and a new utterance would be refused */
  blocked: boolean;
  send: (m: Record<string, unknown>) => void;
}

const SEND_RATE = 16000;
const PREROLL_FRAMES = 8;

export function useVoice({ enabled, handsFree, blocked, send }: Opts): VoiceIO {
  const level = useRef(0);
  const player = useRef<PcmPlayer>(null as unknown as PcmPlayer);
  if (!player.current) player.current = new PcmPlayer();
  const [heardYou, setHeardYou] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [pressing, setPress] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const live = useRef({ handsFree, blocked, send, pressing: false });
  live.current = { handsFree, blocked, send, pressing };
  const manual = useRef(false);
  const ctl = useRef<{ press: (d: boolean) => void }>({ press: () => undefined });

  useEffect(() => {
    if (!enabled) { setError(null); setHeardYou(false); return; }
    let stop = false;
    let stream: MediaStream | undefined;
    let ctx: AudioContext | undefined;
    let node: ScriptProcessorNode | undefined;
    const vad = new Vad();
    const pre: Float32Array[] = [];
    let rec: Float32Array[] | null = null;
    let micRate = 48000;
    let lvl = 0;

    const begin = () => { rec = [...pre]; pre.length = 0; setHeardYou(true); };
    const finish = (send_: boolean) => {
      const frames = rec;
      const ptt = manual.current;          // holding the mic button counts as calling JARVIS
      rec = null;
      setHeardYou(false);
      manual.current = false;
      if (!frames || !send_) return;
      const total = frames.reduce((n, f) => n + f.length, 0);
      if (total < micRate * 0.35) return;                  // a tap, not speech
      const all = new Float32Array(total);
      let o = 0;
      for (const f of frames) { all.set(f, o); o += f.length; }
      const wav = encodeWav(downsample(all, micRate, SEND_RATE), Math.min(SEND_RATE, micRate));
      live.current.send({ type: "voice.audio", ptt, audio: toBase64(wav) });
    };

    ctl.current.press = (down: boolean) => {
      if (down) {
        if (live.current.blocked && !player.current.playing) return;
        if (player.current.playing) { player.current.stop(); live.current.send({ type: "voice.interrupt" }); }
        manual.current = true;
        vad.reset();
        begin();
      } else if (manual.current) {
        finish(true);
      }
    };

    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
        });
        if (stop) return stream.getTracks().forEach((t) => t.stop());
        ctx = new AudioContext();
        micRate = ctx.sampleRate;
        const src = ctx.createMediaStreamSource(stream);
        node = ctx.createScriptProcessor(2048, 1, 1);
        const mute = ctx.createGain();
        mute.gain.value = 0;
        src.connect(node); node.connect(mute); mute.connect(ctx.destination);
        const frameMs = (2048 / micRate) * 1000;
        node.onaudioprocess = (e) => {
          const frame = new Float32Array(e.inputBuffer.getChannelData(0));
          const r = rms(frame);
          lvl = lvl * 0.6 + Math.min(1, r * 5) * 0.4;
          const talking = player.current.playing;
          level.current = talking ? player.current.level() : lvl;
          if (rec) rec.push(frame);
          else { pre.push(frame); if (pre.length > PREROLL_FRAMES) pre.shift(); }
          if (manual.current) return;                         // push-to-talk is in charge
          if (!live.current.handsFree) return;
          if (live.current.blocked && !talking && !vad.speaking) return;
          const ev = vad.feed(r, frameMs, talking);
          if (ev === "start") {
            if (talking) { player.current.stop(); live.current.send({ type: "voice.interrupt" }); }
            begin();
          } else if (ev === "end") finish(true);
          else if (ev === "discard") finish(false);
        };
        setError(null);
      } catch {
        setError("No microphone access. Allow the microphone for this app in Windows Settings.");
      }
    })();

    const tick = setInterval(() => setSpeaking(player.current.playing), 120);
    return () => {
      stop = true;
      clearInterval(tick);
      ctl.current.press = () => undefined;
      if (node) { node.onaudioprocess = null; node.disconnect(); }
      stream?.getTracks().forEach((t) => t.stop());
      void ctx?.close();
      player.current.stop();
      level.current = 0;
      setSpeaking(false);
      setHeardYou(false);
    };
  }, [enabled]);

  // hold Space to talk (not while typing in a field)
  useEffect(() => {
    if (!enabled) return;
    const editable = (t: EventTarget | null) => {
      const el = t as HTMLElement | null;
      if (!el) return false;
      // Space belongs to the control that has focus (buttons, checkboxes, fields); only the mic button itself starts talking
      if (el.closest?.("[aria-label='Hold to talk']")) return false;
      return ["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A"].includes(el.tagName) || el.isContentEditable || el.getAttribute?.("role") === "button";
    };
    const down = (e: KeyboardEvent) => {
      if (e.code !== "Space" || e.repeat || editable(e.target)) return;
      e.preventDefault();
      setPress(true);
      ctl.current.press(true);
    };
    const up = (e: KeyboardEvent) => {
      if (e.code !== "Space" || editable(e.target)) return;
      e.preventDefault();
      setPress(false);
      ctl.current.press(false);
    };
    const release = () => { setPress(false); ctl.current.press(false); };      // focus lost while Space was held: no keyup will come
    const hidden = () => { if (document.hidden) release(); };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    window.addEventListener("blur", release);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("keydown", down); window.removeEventListener("keyup", up);
      window.removeEventListener("blur", release); document.removeEventListener("visibilitychange", hidden);
    };
  }, [enabled]);

  useEffect(() => () => player.current.close(), []);

  const onBrainEvent = useCallback((ev: Ev) => {
    if (ev.type === "voice.audio") {
      if (ev.data.last) player.current.finish();
      else player.current.enqueue(String(ev.data.pcm), Number(ev.data.rate) || 24000, String(ev.data.mime || "audio/pcm"));
    } else if (ev.type === "voice.stop") {
      player.current.stop();
    }
  }, []);

  const setPressing = useCallback((down: boolean) => { setPress(down); ctl.current.press(down); }, []);
  const playSample = useCallback((b64: string, rate: number) => { void player.current.playPcm(b64, rate); }, []);

  return { level, heardYou, speaking, error, pressing, onBrainEvent, playSample, setPressing };
}
