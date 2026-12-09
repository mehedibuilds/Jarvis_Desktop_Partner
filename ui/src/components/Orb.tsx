import { useEffect, useRef } from "react";
import type { MutableRefObject } from "react";

export type OrbMood = "off" | "idle" | "listening" | "thinking" | "speaking" | "waiting" | "error" | "snap";

const COLORS: Record<OrbMood, [number, number, number]> = {
  off: [92, 104, 128],
  idle: [92, 225, 255],
  listening: [74, 222, 156],
  thinking: [140, 232, 255],
  speaking: [190, 244, 255],
  waiting: [255, 181, 71],
  error: [255, 107, 107],
  snap: [225, 250, 255],
};

/** The arc: a cold light that breathes when idle, spins when thinking, ripples to your voice. */
export function Orb({ mood, level, power = 1 }: { mood: OrbMood; level: MutableRefObject<number>; power?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const moodRef = useRef(mood);
  moodRef.current = mood;
  const powerRef = useRef(power);          // 0..1: how connected the brain is; the light grows toward it
  powerRef.current = power;
  const redraw = useRef<() => void>(() => undefined);   // used when motion is reduced: no loop, so redraw on change

  useEffect(() => {
    const cv = ref.current!;
    const g = cv.getContext("2d")!;
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let w = 0;
    let color = [...COLORS[mood]];
    let amp = 0;
    let spin = 0;
    let pw = reduce ? powerRef.current : 0;
    const t0 = performance.now();

    const fit = () => {
      const r = cv.getBoundingClientRect();
      const dpr = Math.min(2, devicePixelRatio || 1);
      w = r.width;
      cv.width = Math.round(r.width * dpr);
      cv.height = Math.round(r.height * dpr);
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (reduce) redraw.current();                   // resizing clears the canvas
    };
    const ro = new ResizeObserver(fit);
    ro.observe(cv);

    const draw = (now: number) => {
      const t = (now - t0) / 1000;
      const m = moodRef.current;
      const lv = level.current;
      pw = reduce ? powerRef.current : pw + (powerRef.current - pw) * 0.03;
      const target = COLORS[m];
      color = color.map((c, i) => c + (target[i] - c) * 0.08);
      const targetAmp =
        m === "off" ? 0 : m === "idle" ? 0.025 : m === "listening" ? 0.03 + lv * 0.22
        : m === "thinking" ? 0.07 : m === "speaking" ? 0.06 + 0.05 * Math.sin(t * 9) ** 2
        : m === "waiting" ? 0.035 : m === "snap" ? 0.12 : 0.09 * Math.random();
      amp += (targetAmp - amp) * 0.12;
      const speed = m === "thinking" ? 1.7 : m === "snap" ? 3 : m === "off" ? 0 : m === "waiting" ? 0.35 : 0.22;
      spin += speed * 0.016;

      const s = w, cx = s / 2, cy = s / 2, R = s * 0.27;
      const [r, gg, b] = color.map(Math.round);
      const rgba = (a: number) => `rgba(${r},${gg},${b},${a})`;
      g.clearRect(0, 0, s, s);

      // glow
      const breathe = (m === "off" ? 0.1 : 0.32 + 0.1 * Math.sin(t * 1.4)) * (0.45 + 0.55 * pw);
      const glow = g.createRadialGradient(cx, cy, R * 0.2, cx, cy, s * (0.34 + 0.16 * pw));
      glow.addColorStop(0, rgba(breathe));
      glow.addColorStop(1, rgba(0));
      g.fillStyle = glow;
      g.fillRect(0, 0, s, s);

      // ripples while listening
      if (m === "listening") {
        for (let i = 0; i < 3; i++) {
          const p = ((t * 0.5 + i / 3) % 1);
          g.strokeStyle = rgba((1 - p) * (0.25 + lv * 0.6));
          g.lineWidth = 1.5;
          g.beginPath();
          g.arc(cx, cy, R * (1.1 + p * (0.7 + lv)), 0, Math.PI * 2);
          g.stroke();
        }
      }

      // core blob
      g.beginPath();
      const N = 120;
      for (let i = 0; i <= N; i++) {
        const a = (i / N) * Math.PI * 2;
        const wob = Math.sin(a * 3 + t * 1.3) * 0.5 + Math.sin(a * 5 - t * 1.9) * 0.3 + Math.sin(a * 2 + t * 0.7) * 0.4;
        const rr = R * (1 + amp * wob);
        const x = cx + Math.cos(a) * rr, y = cy + Math.sin(a) * rr;
        i ? g.lineTo(x, y) : g.moveTo(x, y);
      }
      g.closePath();
      const core = g.createRadialGradient(cx - R * 0.25, cy - R * 0.3, R * 0.1, cx, cy, R * 1.1);
      core.addColorStop(0, `rgba(240,252,255,${m === "off" ? 0.25 : 0.95})`);
      core.addColorStop(0.45, rgba(m === "off" ? 0.35 : 0.9));
      core.addColorStop(1, rgba(m === "off" ? 0.12 : 0.4));
      g.fillStyle = core;
      g.fill();

      // orbit arcs
      for (let i = 0; i < 3; i++) {
        g.strokeStyle = rgba(m === "off" ? 0.18 : 0.55 - i * 0.12);
        g.lineWidth = 1.4;
        g.setLineDash(i === 1 ? [3, 7] : []);
        const a0 = spin * (i % 2 ? -1.3 : 1) + i * 2.1;
        g.beginPath();
        g.arc(cx, cy, R * (1.38 + i * 0.2), a0, a0 + (i === 1 ? Math.PI * 1.6 : Math.PI * 0.7));
        g.stroke();
      }
      g.setLineDash([]);
      if (!reduce) raf = requestAnimationFrame(draw);
    };
    redraw.current = () => draw(performance.now());
    fit();
    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [level]);

  useEffect(() => { redraw.current(); }, [mood, power]);

  return <canvas ref={ref} className="orb" role="img" aria-label={`JARVIS is ${mood}`} />;
}
