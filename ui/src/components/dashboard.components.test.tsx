import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { House } from "./House";
import { Hub } from "./Hub";
import { Detail } from "./Detail";
import { initialState } from "../state";
import { hubLights, ROOMS } from "../dashboard";

const noop = () => undefined;

describe("dashboard components", () => {
  it("shows all four agents with honest status", () => {
    const html = renderToStaticMarkup(<House onOpen={noop} online agents={{}} />);
    for (const r of ROOMS) expect(html).toContain(r.name.replace(/&/g, "&amp;"));
    expect(html).toContain("Not connected");
    expect(html).toContain("Planned");
  });
  it("lights only the room whose agent is working and names its task", () => {
    const html = renderToStaticMarkup(<House onOpen={noop} online agents={{ sara: { state: "working", task: "Answering Telegram", at: 1 } }} />);
    expect(html.match(/light-working/g)).toHaveLength(1);
    expect(html).toContain("Answering Telegram");
    expect(html.match(/light-dim/g)).toHaveLength(3);
  });
  it("rooms are dark when the brain is offline", () => {
    const html = renderToStaticMarkup(<House onOpen={noop} online={false} agents={{ sara: { state: "working", at: 1 } }} />);
    expect(html).not.toContain("light-working");
    expect(html.match(/light-off/g)).toHaveLength(4);
  });
  it("shows the four hub rooms with live summaries", () => {
    const html = renderToStaticMarkup(<Hub s={initialState} onOpen={noop} lights={hubLights({ online: false, busy: false, hasStats: false, approval: false, running: 0, agentsWorking: 0 })} />);
    for (const n of ["Mission Control", "Live Activity", "Safety &amp; Approvals", "System Health &amp; AI Providers"]) expect(html).toContain(n);
    expect(html).toContain("0 requests");
    expect(html).toContain("Brain offline");
  });
  it("system detail says No data instead of inventing numbers", () => {
    const html = renderToStaticMarkup(<Detail open={{ kind: "hub", id: "system" }} s={initialState} onClose={noop} />);
    expect(html).toContain("No data");
    expect(html).not.toContain("NaN");
  });
  it("a planned agent explains what it will do", () => {
    const html = renderToStaticMarkup(<Detail open={{ kind: "room", room: ROOMS[2] }} s={initialState} onClose={noop} />);
    expect(html).toContain("Sara");
    expect(html).toContain("access token");
  });
});
