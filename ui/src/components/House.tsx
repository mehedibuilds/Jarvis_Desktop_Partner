import type { ReactNode } from "react";
import { ROOMS, roomLight, STATUS_TEXT } from "../dashboard";
import type { Room } from "../dashboard";
import type { AgentState } from "../types";
import { Icon } from "./icons";
import type { IconName } from "./icons";

const ICON: Record<Room["id"], IconName> = { research: "flask", seo: "growth", sara: "heart", engineer: "code" };

/** A person at a desk, drawn from four shapes. Posture and speed come from the room's light (see dashboard.css). */
function Person({ x, y = 70, facing = 1 }: { x: number; y?: number; facing?: 1 | -1 }) {
  return (
    <g className="person" transform={`translate(${x} ${y}) scale(${facing} 1)`}>
      <g className="p-bob">
        <rect className="p-body" x="-7" y="-21" width="14" height="21" rx="5" />
        <circle className="p-head" cx="0" cy="-28" r="6" />
        <path className="p-arm a1" d="M-4 -16 L9 -6" />
        <path className="p-arm a2" d="M2 -16 L12 -5" />
      </g>
    </g>
  );
}

/** What each specialist is surrounded by. Pure decoration, but it moves: faster and brighter while the agent works. */
const SCENE: Record<Room["id"], ReactNode> = {
  research: (
    <>
      <rect className="desk" x="6" y="70" width="148" height="3" rx="1.5" />
      <rect className="mon" x="66" y="20" width="62" height="38" rx="3" />
      <rect className="scan" x="68" y="22" width="58" height="3" />
      <g className="globe">
        <circle cx="97" cy="39" r="12" /><ellipse cx="97" cy="39" rx="5" ry="12" /><path d="M85 39h24M87.5 32h19M87.5 46h19" />
      </g>
      <rect className="mon small" x="12" y="30" width="44" height="28" rx="3" />
      <path className="lines" d="M17 38h30M17 44h22M17 50h27" />
      <circle className="dot d1" cx="62" cy="64" r="1.8" /><circle className="dot d2" cx="62" cy="64" r="1.8" /><circle className="dot d3" cx="62" cy="64" r="1.8" />
      <Person x={142} facing={-1} />
    </>
  ),
  seo: (
    <>
      <rect className="desk" x="6" y="70" width="148" height="3" rx="1.5" />
      <rect className="mon" x="48" y="14" width="80" height="46" rx="3" />
      <g className="bars">
        <rect className="b1" x="58" y="34" width="9" height="20" /><rect className="b2" x="72" y="34" width="9" height="20" />
        <rect className="b3" x="86" y="34" width="9" height="20" /><rect className="b4" x="100" y="34" width="9" height="20" />
        <rect className="b5" x="114" y="34" width="9" height="20" />
      </g>
      <path className="trend" d="M58 44L72 38L86 41L100 28L120 20" />
      <path className="arrowhead" d="M114 20h6v6" />
      <Person x={22} />
    </>
  ),
  sara: (
    <>
      <rect className="desk" x="6" y="76" width="148" height="3" rx="1.5" />
      <rect className="sofa" x="10" y="52" width="70" height="22" rx="8" />
      <rect className="sofa arm" x="6" y="46" width="12" height="30" rx="5" />
      <rect className="shelf" x="122" y="26" width="26" height="50" rx="2" /><path className="lines" d="M122 44h26M122 60h26" />
      <path className="heart" d="M108 30c-9-6-15-11-15-17 0-5 4-8 8-8 3 0 6 2 7 5 1-3 4-5 7-5 4 0 8 3 8 8 0 6-6 11-15 17z" transform="translate(0 6) scale(.9) translate(11 4)" />
      <g className="bubble"><rect x="52" y="6" width="30" height="16" rx="7" /><path d="M60 22l-3 6 9-6" /><path className="lines" d="M58 12h18M58 17h11" /></g>
      <Person x={46} y={72} />
    </>
  ),
  engineer: (
    <>
      <rect className="desk" x="6" y="70" width="148" height="3" rx="1.5" />
      <rect className="mon" x="12" y="18" width="78" height="42" rx="3" />
      <g className="code"><rect className="c1" x="20" y="26" width="30" height="3" /><rect className="c2" x="26" y="33" width="44" height="3" />
        <rect className="c3" x="26" y="40" width="22" height="3" /><rect className="c4" x="20" y="47" width="38" height="3" /></g>
      <g className="cube"><path d="M122 26l16 8v18l-16 8-16-8V34z" /><path d="M106 34l16 8 16-8M122 42v18" /></g>
      <Person x={104} y={74} facing={-1} />
    </>
  ),
};

interface Props { onOpen: (r: Room) => void; online: boolean; agents: Record<string, AgentState> }

export function House({ onOpen, online, agents }: Props) {
  return (
    <section className="house" aria-labelledby="house-t">
      <header className="panelhead">
        <span className="badge"><Icon name="house" size={22} /></span>
        <div>
          <h2 id="house-t">Agents House</h2>
          <p>Your specialist AI team</p>
        </div>
      </header>
      <div className="roof" aria-hidden />
      <div className="rooms" data-node="house">
        {ROOMS.map((r) => {
          const ag = agents[r.id];
          const light = roomLight(online, ag);
          const status = ag?.state === "working" ? "Working" : STATUS_TEXT[r.status];
          return (
            <button key={r.id} className={`room ${r.id} light-${light}`} data-node={`room:${r.id}`} onClick={() => onOpen(r)}
                    aria-label={`${r.name}, ${status}. Open details`}>
              <span className="window">
                <svg className="scene" viewBox="0 0 160 90" aria-hidden preserveAspectRatio="xMidYMax meet">{SCENE[r.id]}</svg>
                {light === "working" && <span className="tag-working">Working</span>}
              </span>
              <span className="rname"><i className="rbadge"><Icon name={ICON[r.id]} size={16} /></i>{r.name}</span>
              {light === "working" && ag?.task
                ? <span className="rtask">{ag.task}</span>
                : <span className={`pill ${light === "working" ? "work" : r.status}`}><i />{status}</span>}
            </button>
          );
        })}
      </div>
    </section>
  );
}
