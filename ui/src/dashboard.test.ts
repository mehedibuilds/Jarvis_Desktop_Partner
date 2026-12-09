import { describe, expect, it } from "vitest";
import { activeLinks, avgToolMs, clock, liveAgents, hubLights, roomLight, gauges, greetingFor, missionSummary, ROOMS, safetySummary, tone } from "./dashboard";
import type { Call, Turn } from "./types";

const call = (o: Partial<Call>): Call => ({ id: "x", turn: 1, tool: "t", args: {}, tier: 0, needs: "none", reason: "", status: "ok", at: 0, ...o });
const turn = (o: Partial<Turn>): Turn => ({ n: 1, text: "", done: true, at: 0, ...o });

describe("dashboard logic", () => {
  it("greets by the hour", () => {
    const at = (h: number) => greetingFor(new Date(2026, 10, 2, h));
    expect([at(6), at(13), at(19), at(23), at(2)]).toEqual(["Good morning", "Good afternoon", "Good evening", "Good night", "Good night"]);
  });

  it("sorts calls into how they were decided", () => {
    const s = safetySummary([
      call({}), call({ needs: "tap" }), call({ needs: "fingerprint" }),
      call({ status: "blocked" }), call({ status: "declined", needs: "tap" }), call({ status: "waiting", needs: "tap" }),
    ]);
    expect(s).toEqual({ auto: 1, approved: 2, blocked: 1, denied: 1, pending: 1 });
  });

  it("counts requests, running and failed", () => {
    const m = missionSummary(
      [turn({ n: 1 }), turn({ n: 2, done: false }), turn({ n: 3 })],
      [call({ turn: 3, status: "failed" }), call({ turn: 1 })],
    );
    expect(m).toEqual({ total: 3, running: 1, failed: 1 });
  });

  it("averages only calls that have a time", () => {
    expect(avgToolMs([call({ ms: 10 }), call({ ms: 30 }), call({})])).toBe(20);
    expect(avgToolMs([call({})])).toBeNull();
  });

  it("never invents a reading", () => {
    expect(gauges(undefined).map((g) => g.value)).toEqual([null, null, null, null]);
    const g = gauges({ cpu: 36.4, ram: 54, ram_used_gb: 8.6, ram_total_gb: 16, disk: 71, disk_used_gb: 300, disk_total_gb: 476, gpu: null });
    expect(g.map((x) => x.value)).toEqual([36, null, 54, 71]);
    expect(g[2].detail).toBe("8.6 of 16 GB");
  });

  it("colours by load", () => {
    expect([tone(null), tone(10), tone(80), tone(95)]).toEqual(["none", "ok", "warm", "hot"]);
  });

  it("formats the clock", () => {
    const c = clock(new Date(2026, 9, 29, 22, 42));
    expect(c.time).toMatch(/10:42/);
    expect(c.date).toContain("Oct 29, 2026");
  });

  it("describes all four agents and none is claimed to be running", () => {
    expect(ROOMS.map((r) => r.id)).toEqual(["research", "seo", "sara", "engineer"]);
    expect(ROOMS.every((r) => r.status !== ("running" as never))).toBe(true);
  });
});


describe("dashboard lights", () => {
  it("rooms are dark offline, dim while waiting and bright while working", () => {
    expect(roomLight(false, { state: "working" })).toBe("off");
    expect(roomLight(true)).toBe("dim");
    expect(roomLight(true, { state: "working" })).toBe("working");
  });
  const base = { online: true, busy: false, hasStats: false, approval: false, running: 0, agentsWorking: 0 };
  it("hub rooms glow only for real activity", () => {
    expect(hubLights({ ...base, online: false, busy: true })).toEqual({ mission: "off", activity: "off", safety: "off", system: "off" });
    expect(hubLights(base).activity).toBe("idle");
    expect(hubLights({ ...base, busy: true }).activity).toBe("active");
    expect(hubLights({ ...base, approval: true }).safety).toBe("alert");
    expect(hubLights({ ...base, running: 1 }).mission).toBe("active");
    expect(hubLights({ ...base, hasStats: true }).system).toBe("active");
  });
  it("only busy rooms get a pulsing link", () => {
    expect(activeLinks([], hubLights(base))).toEqual([]);
    expect(activeLinks(["sara"], hubLights({ ...base, approval: true }))).toEqual(["room:sara", "hub:safety"]);
  });
});

describe("agent staleness", () => {
  it("an agent that went quiet for three minutes is shown idle again", () => {
    const a = { old: { at: 100 }, fresh: { at: 990 } };
    expect(Object.keys(liveAgents(a, 1000))).toEqual(["fresh"]);
  });
  it("missionSummary counts the whole session, not just the visible turns", () => {
    expect(missionSummary([], [], 412).total).toBe(412);
  });
});
