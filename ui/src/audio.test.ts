import { describe, expect, it } from "vitest";
import { Vad, downsample, encodeWav, pcm16ToFloat, rms, toBase64 } from "./audio";

const run = (vad: Vad, levels: number[], ms = 20, strict = false) => levels.map((l) => vad.feed(l, ms, strict));
const rep = (n: number, v: number) => Array(n).fill(v);

describe("wav", () => {
  it("writes a valid 16-bit mono header and clamps samples", () => {
    const w = encodeWav(new Float32Array([0, 1, -1, 2]), 16000);
    const v = new DataView(w.buffer);
    expect(String.fromCharCode(...w.slice(0, 4))).toBe("RIFF");
    expect(String.fromCharCode(...w.slice(8, 12))).toBe("WAVE");
    expect(v.getUint32(24, true)).toBe(16000);
    expect(v.getUint16(34, true)).toBe(16);
    expect(v.getUint32(40, true)).toBe(8);
    expect(v.getInt16(44 + 2, true)).toBe(32767);
    expect(v.getInt16(44 + 4, true)).toBe(-32768);
    expect(v.getInt16(44 + 6, true)).toBe(32767);   // 2 clamps to 1
  });
  it("downsamples 48k to 16k by averaging", () => {
    const out = downsample(new Float32Array(480).fill(0.5), 48000, 16000);
    expect(out.length).toBe(160);
    expect(out[0]).toBeCloseTo(0.5);
  });
  it("round-trips PCM16 through base64", () => {
    const wav = encodeWav(new Float32Array([0.25, -0.25]), 24000);
    const f = pcm16ToFloat(toBase64(wav.slice(44)));
    expect(f[0]).toBeCloseTo(0.25, 3);
    expect(f[1]).toBeCloseTo(-0.25, 3);
  });
  it("rms of silence is zero", () => expect(rms(new Float32Array(10))).toBe(0));
});

describe("vad", () => {
  it("detects a spoken phrase then ends after the pause", () => {
    const vad = new Vad();
    const ev = run(vad, [...rep(30, 0.003), ...rep(40, 0.1), ...rep(60, 0.003)]);
    expect(ev.filter(Boolean)).toEqual(["start", "end"]);
  });
  it("ignores a short click", () => {
    const vad = new Vad();
    expect(run(vad, [...rep(30, 0.003), ...rep(3, 0.2), ...rep(60, 0.003)]).filter(Boolean)).toEqual([]);
  });
  it("discards speech shorter than the minimum", () => {
    const vad = new Vad();
    const ev = run(vad, [...rep(30, 0.003), ...rep(9, 0.1), ...rep(60, 0.003)]).filter(Boolean);
    expect(ev).toEqual(["start", "discard"]);
  });
  it("does not end during a short pause inside a sentence", () => {
    const vad = new Vad();
    const ev = run(vad, [...rep(30, 0.003), ...rep(20, 0.1), ...rep(20, 0.003), ...rep(20, 0.1), ...rep(60, 0.003)]);
    expect(ev.filter(Boolean)).toEqual(["start", "end"]);
  });
  it("is stricter while JARVIS speaks (its own echo does not trigger)", () => {
    const quiet = new Vad();
    expect(run(quiet, rep(60, 0.02), 20, true).filter(Boolean)).toEqual([]);
    const loud = new Vad();
    expect(run(loud, rep(60, 0.2), 20, true).filter(Boolean)).toContain("start");
  });
  it("adapts to a noisy room", () => {
    const vad = new Vad();
    run(vad, rep(200, 0.008));         // constant hum, below speech level
    expect(vad.threshold(false)).toBeGreaterThan(0.02);
  });
  it("push-to-talk release ends or discards", () => {
    const vad = new Vad();
    run(vad, [...rep(30, 0.003), ...rep(40, 0.1)]);
    expect(vad.force()).toBe("end");
    expect(vad.force()).toBeNull();
  });
  it("caps a never-ending recording", () => {
    const vad = new Vad();
    const ev = run(vad, rep(1500, 0.1)).filter(Boolean);
    expect(ev).toEqual(["start", "end", "start"]);
  });
});
