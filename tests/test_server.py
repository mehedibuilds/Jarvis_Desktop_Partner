"""Console server: auth, origin check, event stream, approvals, replay."""
from contextlib import contextmanager
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from brain.events import EventBus
from brain.graph import build_graph
from brain.policy import AuditLog, PolicyEngine
from brain.server import create_app
from mcp_servers.pc_control.actions import PcActions
from mcp_servers.pc_control.os_layer import DryRunPlatform
from tests.test_graph import FakeHub, ScriptedLLM, tool_call

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "t0ken"
ORIGIN = {"origin": "tauri://localhost"}


def make_app(tmp_path, llm=None, hub=None, **kw):
    bus = EventBus()
    policy = PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", AuditLog(tmp_path / "audit.jsonl"))
    resolve = PcActions(DryRunPlatform()).resolve_app
    hub = hub or FakeHub({"set_volume": {"ok": True, "level": 30}})
    graph = build_graph(llm or ScriptedLLM(), hub, policy, resolve_app=resolve, emit=bus.publish)
    return create_app(graph, bus, TOKEN, **kw), hub


OPEN: list = []


@contextmanager
def client(app):
    """TestClient that closes every socket first; otherwise exit waits on them forever."""
    with TestClient(app) as c:
        try:
            yield c
        finally:
            while OPEN:
                ctx = OPEN.pop()
                try:
                    ctx.__exit__(None, None, None)
                except Exception:
                    pass


def connect(client, last_id=None):
    ctx = client.websocket_connect("/ws", headers=ORIGIN)
    ws = ctx.__enter__()
    OPEN.append(ctx)
    msg = {"type": "auth", "token": TOKEN}
    if last_id is not None:
        msg["last_id"] = last_id
    ws.send_json(msg)
    return ws


def read_until(ws, type_, limit=60):
    seen = []
    for _ in range(limit):
        e = ws.receive_json()
        seen.append(e)
        if e["type"] == type_:
            return e, seen
    raise AssertionError(f"no {type_}; saw {[e['type'] for e in seen]}")


def test_health_is_open(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as c:
        assert c.get("/health").json()["ok"] is True


def test_wrong_token_is_closed(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as c, c.websocket_connect("/ws", headers=ORIGIN) as ws:
        ws.send_json({"type": "auth", "token": "nope"})
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 4401


def test_foreign_origin_is_refused(tmp_path):
    app, _ = make_app(tmp_path)
    with TestClient(app) as c:
        with pytest.raises(WebSocketDisconnect) as e:
            with c.websocket_connect("/ws", headers={"origin": "https://evil.example"}):
                pass
        assert e.value.code == 4403


def test_reflex_turn_streams_events(tmp_path):
    app, hub = make_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({"type": "say", "text": "volume 30 koro"})
        _, seen = read_until(ws, "turn.end")
        types = [e["type"] for e in seen]
        assert types[0] == "turn.start" and "reply" in types
        assert next(e for e in seen if e["type"] == "mode")["data"]["mode"] == "reflex"
        call = next(e for e in seen if e["type"] == "tool.call")["data"]
        assert call["tool"] == "set_volume" and call["allow"] is True
        res = next(e for e in seen if e["type"] == "tool.result")["data"]
        assert res["ok"] and "ms" in res
        assert hub.called == [("set_volume", {"level": 30})]


def test_tap_approval_runs_after_yes(tmp_path):
    llm = ScriptedLLM(tool_call("shutdown_pc", {"delay_seconds": 60}),
                      {"role": "assistant", "content": "1 minute e shutdown hobe."})
    app, hub = make_app(tmp_path, llm)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "say", "text": "ek minute pore pc ta bondho kore dio"})
        req, _ = read_until(ws, "approval.request")
        assert hub.called == [] and req["data"]["items"][0]["needs"] == "tap"
        ws.send_json({"type": "approve", "approval_id": req["data"]["approval_id"], "answers": {"0": True}})
        reply, _ = read_until(ws, "reply")
        assert reply["data"]["text"] == "1 minute e shutdown hobe."
        assert hub.called == [("shutdown_pc", {"delay_seconds": 60})]


def test_high_risk_needs_typed_yes(tmp_path):
    llm = ScriptedLLM(tool_call("shutdown_pc", {"force": True}),
                      {"role": "assistant", "content": "Korlam na."})
    app, hub = make_app(tmp_path, llm)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "say", "text": "amar kaj shesh, unsaved hole o pc ta ekhoni zor kore bondho kore dao"})
        req, _ = read_until(ws, "approval.request")
        assert req["data"]["items"][0]["needs"] == "fingerprint"
        ws.send_json({"type": "approve", "approval_id": req["data"]["approval_id"], "answers": {"0": True}})
        read_until(ws, "reply")
        assert hub.called == []          # a bare tap did not run a high-risk action


def test_expired_approval_never_runs(tmp_path):
    llm = ScriptedLLM(tool_call("shutdown_pc", {}), {"role": "assistant", "content": "Thik ache."})
    app, hub = make_app(tmp_path, llm, approval_timeout=0.2)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "say", "text": "ajke kaj shesh, pc ta bondho kore dite paro na?"})
        done, seen = read_until(ws, "reply")
        assert any(e["type"] == "approval.resolved" and e["data"]["outcome"] == "expired" for e in seen)
        assert hub.called == []


def test_stale_or_wrong_approval_id_is_rejected(tmp_path):
    app, _ = make_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "approve", "approval_id": "ghost", "answers": {"0": True}})
        err, _ = read_until(ws, "error")
        assert "no longer open" in err["data"]["message"]


def test_second_turn_while_busy_is_refused(tmp_path):
    llm = ScriptedLLM(tool_call("shutdown_pc", {}), {"role": "assistant", "content": "ok"})
    app, _ = make_app(tmp_path, llm, approval_timeout=5)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "say", "text": "ajke kaj shesh, pc ta bondho kore dite paro na?"})
        req, _ = read_until(ws, "approval.request")
        ws.send_json({"type": "say", "text": "volume 10 koro"})
        err, _ = read_until(ws, "error")
        assert "still working" in err["data"]["message"]
        ws.send_json({"type": "approve", "approval_id": req["data"]["approval_id"], "answers": {"0": False}})
        read_until(ws, "turn.end")


def test_reconnect_replays_missed_events(tmp_path):
    app, _ = make_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        hello = ws.receive_json()
        ws.send_json({"type": "say", "text": "volume 30 koro"})
        _, seen = read_until(ws, "turn.end")
        OPEN.pop().__exit__(None, None, None)
        first_id = seen[0]["id"]
        ws2 = connect(c, last_id=first_id)
        ws2.receive_json()                       # hello
        replay = [ws2.receive_json() for _ in range(len(seen) - 1)]
        assert [e["id"] for e in replay] == [e["id"] for e in seen[1:]]


def test_voice_toggle_is_broadcast(tmp_path):
    app, _ = make_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "voice", "enabled": True})
        e, _ = read_until(ws, "voice.state")
        assert e["data"]["enabled"] is True and e["data"]["state"] == "idle"
        ws.send_json({"type": "voice", "enabled": False})
        e, _ = read_until(ws, "voice.state")
        assert e["data"]["state"] == "off"
