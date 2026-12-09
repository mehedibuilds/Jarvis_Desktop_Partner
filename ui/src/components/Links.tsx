import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { RefObject } from "react";

interface Path { id: string; d: string; to: [number, number]; side: "room" | "hub" }

/** Lines from the JARVIS orb to every room and hub card. Idle lines are faint; a working one carries a pulse of light. */
export function Links({ root, active, online }: { root: RefObject<HTMLElement | null>; active: string[]; online: boolean }) {
  const [paths, setPaths] = useState<Path[]>([]);
  const [size, setSize] = useState<[number, number]>([0, 0]);
  const reduce = useRef(typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches);

  const measure = () => {
    const el = root.current;
    if (!el) return;
    const box = el.getBoundingClientRect();
    const rel = (r: DOMRect) => ({ l: r.left - box.left, r: r.right - box.left, t: r.top - box.top, cy: r.top - box.top + r.height / 2 });
    const orbEl = el.querySelector<HTMLElement>('[data-node="orb"]');
    const house = el.querySelector<HTMLElement>('[data-node="house"]');
    const hub = el.querySelector<HTMLElement>('[data-node="hubcards"]');
    if (!orbEl || box.width < 1100) return setPaths([]);
    const o = orbEl.getBoundingClientRect();
    const ocx = o.left - box.left + o.width / 2, ocy = o.top - box.top + o.height / 2, or = o.width / 2;
    const out: Path[] = [];
    const add = (id: string, from: [number, number], to: [number, number], side: Path["side"]) => {
      const mx = (from[0] + to[0]) / 2;
      out.push({ id, d: `M${from[0]} ${from[1]} C${mx} ${from[1]} ${mx} ${to[1]} ${to[0]} ${to[1]}`, to, side });
    };
    const houseR = house ? rel(house.getBoundingClientRect()).r : 0;
    const hubL = hub ? rel(hub.getBoundingClientRect()).l : 0;
    el.querySelectorAll<HTMLElement>("[data-node^='room:']").forEach((n) => {
      add(n.dataset.node!, [ocx - or, ocy], [houseR, rel(n.getBoundingClientRect()).cy], "room");
    });
    el.querySelectorAll<HTMLElement>("[data-node^='hub:']").forEach((n) => {
      add(n.dataset.node!, [ocx + or, ocy], [hubL, rel(n.getBoundingClientRect()).cy], "hub");
    });
    setSize([box.width, box.height]);
    setPaths(out);
  };

  useLayoutEffect(measure, []);                      // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    el.querySelectorAll("[data-node]").forEach((n) => ro.observe(n));
    const t = setTimeout(measure, 400);              // fonts and the first layout settle
    window.addEventListener("resize", measure);
    // the side columns scroll on short windows: the lines must follow the cards
    let frame = 0;
    const onScroll = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(measure); };
    const cols = Array.from(el.querySelectorAll(".house-col, .hub-col, .core"));
    cols.forEach((c) => c.addEventListener("scroll", onScroll, { passive: true }));
    return () => {
      ro.disconnect(); clearTimeout(t); cancelAnimationFrame(frame);
      window.removeEventListener("resize", measure);
      cols.forEach((c) => c.removeEventListener("scroll", onScroll));
    };
  }, []);                                            // eslint-disable-line react-hooks/exhaustive-deps

  if (!paths.length) return null;
  const on = new Set(active);
  return (
    <svg className={`links${online ? " online" : ""}`} width={size[0]} height={size[1]} viewBox={`0 0 ${size[0]} ${size[1]}`} aria-hidden>
      {paths.map((p) => (
        <g key={p.id} className={on.has(p.id) ? "link hot" : "link"}>
          <path d={p.d} className="base" />
          {on.has(p.id) && <path d={p.d} className="flow" />}
          {on.has(p.id) && !reduce.current && (
            <circle r="3.2" className="spark">
              <animateMotion dur="1.4s" repeatCount="indefinite" path={p.d} />
            </circle>
          )}
          <circle cx={p.to[0]} cy={p.to[1]} r="3" className="end" />
        </g>
      ))}
    </svg>
  );
}
