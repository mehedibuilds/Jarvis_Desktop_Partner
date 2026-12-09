/** What the dashboard shows, worked out from the live state. Pure functions, so they can be tested. */
import type { Call, Stats, Turn } from "./types";

export function greetingFor(d: Date): string {
  const h = d.getHours();
  if (h >= 5 && h < 12) return "Good morning";
  if (h >= 12 && h < 17) return "Good afternoon";
  if (h >= 17 && h < 21) return "Good evening";
  return "Good night";
}

export interface Safety { approved: number; denied: number; blocked: number; pending: number; auto: number }

/** How each tool call was decided. "auto" ran freely (reads and reversible actions); the rest involved you or the policy. */
export function safetySummary(calls: Call[]): Safety {
  const s: Safety = { approved: 0, denied: 0, blocked: 0, pending: 0, auto: 0 };
  for (const c of calls) {
    if (c.status === "blocked") s.blocked++;
    else if (c.status === "declined") s.denied++;
    else if (c.status === "waiting") s.pending++;
    else if (c.needs !== "none") s.approved++;
    else s.auto++;
  }
  return s;
}

export interface Mission { total: number; running: number; failed: number }

export function missionSummary(turns: Turn[], calls: Call[], total = turns.length): Mission {
  const failedTurns = new Set(calls.filter((c) => c.status === "failed").map((c) => c.turn));
  return {
    total,
    running: turns.filter((t) => !t.done).length,
    failed: turns.filter((t) => t.done && failedTurns.has(t.n)).length,
  };
}

export function avgToolMs(calls: Call[]): number | null {
  const ms = calls.map((c) => c.ms).filter((m): m is number => typeof m === "number");
  return ms.length ? Math.round(ms.reduce((a, b) => a + b, 0) / ms.length) : null;
}

export interface Gauge { key: string; label: string; value: number | null; detail: string }

/** The four vitals. A reading that does not exist is null ("no data"), never a made-up number. */
export function gauges(st?: Stats): Gauge[] {
  const pct = (v: number | null | undefined) => (typeof v === "number" ? Math.round(v) : null);
  return [
    { key: "cpu", label: "CPU", value: pct(st?.cpu), detail: "" },
    { key: "gpu", label: "GPU", value: pct(st?.gpu), detail: st?.gpu_name ?? "" },
    { key: "ram", label: "RAM", value: pct(st?.ram), detail: st ? `${st.ram_used_gb} of ${st.ram_total_gb} GB` : "" },
    { key: "disk", label: "Storage", value: pct(st?.disk), detail: st?.disk_total_gb ? `${st.disk_used_gb} of ${st.disk_total_gb} GB` : "" },
  ];
}

export const tone = (v: number | null): "none" | "ok" | "warm" | "hot" =>
  v === null ? "none" : v >= 90 ? "hot" : v >= 75 ? "warm" : "ok";

export function clock(d: Date): { date: string; time: string } {
  return {
    date: d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: "numeric" }),
    time: d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }),
  };
}

export type RoomStatus = "planned" | "not-connected";

export interface Room {
  id: "research" | "seo" | "sara" | "engineer";
  name: string;
  role: string;
  status: RoomStatus;
  summary: string;
  does: string[];
  note: string;
}

/** The four specialists. None of them is running yet: the status says so, and nothing pretends otherwise. */
export const ROOMS: Room[] = [
  {
    id: "research", name: "Research & Intelligence", role: "Research",
    status: "planned",
    summary: "Drives the desktop browser on its own to research the web, check facts, compare competitors and write a source-based report you can act on.",
    does: ["Opens the browser and reads pages itself", "Cross-checks facts across sources", "Competitor analysis", "Reports with the sources listed, ready to act on"],
    note: "Needs browser control, the next big piece JARVIS gets.",
  },
  {
    id: "seo", name: "SEO & Growth", role: "Growth",
    status: "planned",
    summary: "Runs website SEO, keyword research and content optimization, and works on growth across Facebook, Instagram and YouTube.",
    does: ["Website SEO checks", "Keyword research", "Content optimization", "Social growth for Facebook, Instagram and YouTube"],
    note: "Needs browser control and your social accounts connected.",
  },
  {
    id: "sara", name: "Sara", role: "Personal agent",
    status: "not-connected",
    summary: "Your personal agent, built with LangGraph and running on your VPS. JARVIS will talk to her from here.",
    does: ["Shows whether Sara is online", "Sends her a request and shows her answer", "Keeps her activity in Live Activity"],
    note: "To connect her, JARVIS needs the address and an access token of Sara's API on your VPS.",
  },
  {
    id: "engineer", name: "AI Engineering & Model Intelligence", role: "AI engineer",
    status: "planned",
    summary: "Works like an AI engineer: models, prompt engineering, AI loops, model selection, agent architecture and performance tuning.",
    does: ["Compares and selects models", "Prompt engineering", "Agent architecture reviews", "Performance and cost tuning"],
    note: "Will start from the model and provider data JARVIS already has.",
  },
];

export const STATUS_TEXT: Record<RoomStatus, string> = { planned: "Planned", "not-connected": "Not connected" };

export type HubId = "mission" | "activity" | "safety" | "system";

export type Light = "off" | "dim" | "working";

/** How bright a room is: dark with no brain, dim while its agent waits, bright while it works. */
export function roomLight(online: boolean, agent?: { state: string }): Light {
  if (!online) return "off";
  return agent?.state === "working" ? "working" : "dim";
}

export type HubLight = "off" | "idle" | "active" | "alert";

export interface HubInput {
  online: boolean; busy: boolean; hasStats: boolean; approval: boolean; running: number; agentsWorking: number;
}

/** Which hub rooms glow: what is genuinely happening, nothing else. */
export function hubLights(i: HubInput): Record<HubId, HubLight> {
  if (!i.online) return { mission: "off", activity: "off", safety: "off", system: "off" };
  return {
    mission: i.running > 0 || i.agentsWorking > 0 ? "active" : "idle",
    activity: i.busy || i.agentsWorking > 0 ? "active" : "idle",
    safety: i.approval ? "alert" : "idle",
    system: i.hasStats ? "active" : "idle",
  };
}

/** The links on the dashboard that should carry a pulse: one per working room, one per busy hub room. */
export function activeLinks(rooms: string[], hubs: Record<HubId, HubLight>): string[] {
  const out = rooms.map((r) => `room:${r}`);
  for (const id of Object.keys(hubs) as HubId[]) if (hubs[id] === "active" || hubs[id] === "alert") out.push(`hub:${id}`);
  return out;
}

/** An agent that said "working" and then went quiet for this long is shown as idle again (its "done" event may have been lost). */
export const AGENT_STALE_S = 180;

export function liveAgents<T extends { at: number }>(agents: Record<string, T>, nowSec: number): Record<string, T> {
  return Object.fromEntries(Object.entries(agents).filter(([, a]) => nowSec - a.at < AGENT_STALE_S));
}
