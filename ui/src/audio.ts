/** Pure audio helpers (no browser APIs), so they can be unit-tested. */

export function downsample(input: Float32Array, from: number, to: number): Float32Array {
  if (to >= from) return input;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const a = Math.floor(i * ratio);
    const b = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = a; j < b; j++) sum += input[j];
    out[i] = sum / Math.max(1, b - a);
  }
  return out;
}

/** 16-bit mono PCM WAV. */
export function encodeWav(samples: Float32Array, rate: number): Uint8Array {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (o: number, s: string) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  str(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const x = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true);
  }
  return new Uint8Array(buf);
}

export function toBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export function pcm16ToFloat(b64: string): Float32Array {
  const bin = atob(b64);
  const n = bin.length >> 1;
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    let x = bin.charCodeAt(i * 2) | (bin.charCodeAt(i * 2 + 1) << 8);
    if (x & 0x8000) x -= 0x10000;
    out[i] = x / 0x8000;
  }
  return out;
}

export function rms(frame: Float32Array): number {
  let sum = 0;
  for (let i = 0; i < frame.length; i++) sum += frame[i] * frame[i];
  return Math.sqrt(sum / Math.max(1, frame.length));
}

export type VadEvent = "start" | "end" | "discard" | null;

/**
 * Voice activity detector on frame loudness. It learns the room's noise floor while quiet, starts after
 * `startMs` of speech-level sound, ends after `hangMs` of quiet, and throws away blips shorter than `minMs`.
 * `strict` (while JARVIS is talking) raises the bar so its own voice leaking back does not trigger it.
 */
export class Vad {
  floor = 0.004;
  speaking = false;
  private loudMs = 0;
  private quietMs = 0;
  private spokenMs = 0;
  constructor(private o = { startMs: 160, hangMs: 560, minMs: 280, maxMs: 25000, ratio: 3.2, minLevel: 0.012 }) {}

  threshold(strict: boolean): number {
    return Math.max(this.o.minLevel, this.floor * this.o.ratio) * (strict ? 2.6 : 1);
  }

  feed(level: number, frameMs: number, strict = false): VadEvent {
    const loud = level > this.threshold(strict);
    if (!this.speaking) {
      if (!loud) this.floor = this.floor * 0.97 + level * 0.03;     // learn the room
      this.loudMs = loud ? this.loudMs + frameMs : 0;
      if (this.loudMs >= (strict ? this.o.startMs * 2 : this.o.startMs)) {
        this.speaking = true;
        this.quietMs = 0;
        this.spokenMs = this.loudMs;
        return "start";
      }
      return null;
    }
    this.spokenMs += frameMs;
    this.quietMs = loud ? 0 : this.quietMs + frameMs;
    if (this.quietMs >= this.o.hangMs || this.spokenMs >= this.o.maxMs) return this.finish();
    return null;
  }

  /** Called when the speaker lets go of push-to-talk. */
  force(): VadEvent { return this.speaking ? this.finish() : null; }

  private finish(): VadEvent {
    const long = this.spokenMs - this.quietMs >= this.o.minMs;
    this.speaking = false;
    this.loudMs = this.quietMs = this.spokenMs = 0;
    return long ? "end" : "discard";
  }

  reset() { this.speaking = false; this.loudMs = this.quietMs = this.spokenMs = 0; }
}
