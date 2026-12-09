"""Settings over the socket: keys never come back, remote scope is refused, accounts are checked safely."""
import json
import subprocess
from pathlib import Path

import httpx

from brain.events import EventBus
from brain.graph import build_graph
from brain.llm import LLM
from brain.policy import AuditLog, PolicyEngine
from brain.server import create_app
from brain.settings_service import SettingsService, parse_model_ids
from brain.vault import MemoryStore, Vault
from tests.test_graph import FakeHub, ScriptedLLM
from tests.test_server import OPEN, ORIGIN, client, read_until  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SECRET = "gsk_TOPSECRETKEYVALUE9876"
RELAY = "relay-token"


class Fake:
    """Stand-ins for network and subprocess calls."""
    def __init__(self):
        self.responses = {}
        self.installed = {"codex": "/usr/bin/codex"}
        self.status_rc = 0
        self.popen_calls = []

    async def get(self, url, headers, params):
        r = self.responses.get("groq")
        if isinstance(r, Exception):
            raise r
        return r or {"data": [{"id": "llama-a"}, {"id": "llama-b"}]}

    def which(self, cmd):
        return self.installed.get(cmd)

    def run(self, cmd, **kw):
        if cmd[1:] == ["login", "status"]:
            return subprocess.CompletedProcess(cmd, self.status_rc, "Logged in", "")
        return subprocess.CompletedProcess(cmd, 0, "codex 9.9.9\n", "")

    def popen(self, cmd, **kw):
        self.popen_calls.append(cmd)


def build(tmp_path, fake=None):
    fake = fake or Fake()
    vault = Vault(MemoryStore(), tmp_path / "settings.json", environ={})
    llm = LLM(lookup=vault)
    audit = AuditLog(tmp_path / "audit.jsonl")
    svc = SettingsService(vault, llm, audit, http_get=fake.get, which=fake.which, run=fake.run, popen=fake.popen)
    bus = EventBus()
    policy = PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", audit)
    graph = build_graph(ScriptedLLM(), FakeHub(), policy, emit=bus.publish)
    app = create_app(graph, bus, "local-token", settings=svc, relay_token=RELAY)
    return app, svc, fake, audit


def connect(c, token="local-token"):
    ctx = c.websocket_connect("/ws", headers=ORIGIN)
    ws = ctx.__enter__()
    OPEN.append(ctx)
    ws.send_json({"type": "auth", "token": token})
    return ws


def wait_for(ws, type_, limit=40):
    for _ in range(limit):
        e = ws.receive_json()
        if e["type"] == type_:
            return e
    raise AssertionError(f"no {type_}")


def test_add_key_roundtrip_never_returns_the_secret(tmp_path):
    app, svc, _, audit = build(tmp_path)
    with client(app) as c:
        ws = connect(c)
        seen = [ws.receive_json()]
        ws.send_json({"type": "settings.add_key", "provider": "groq", "key": SECRET, "label": "main"})
        seen.append(wait_for(ws, "settings.state"))
        ws.send_json({"type": "settings.get"})
        seen.append(wait_for(ws, "settings.state"))
        assert SECRET not in json.dumps(seen)
        key = seen[-1]["data"]["providers"]["groq"]["keys"][0]
        assert key["last4"] == "9876" and key["label"] == "main"
    log = (tmp_path / "audit.jsonl").read_text()
    assert SECRET not in log and "key_added" in log


def test_adding_key_and_model_turns_on_roles_for_everyone(tmp_path):
    app, svc, _, _ = build(tmp_path)
    with client(app) as c:
        ws = connect(c)
        hello = ws.receive_json()
        assert hello["data"]["roles"] == [] and hello["data"]["scope"] == "local"
        ws.send_json({"type": "settings.set_model", "name": "GROQ_FAST_MODEL", "value": "llama-x"})
        wait_for(ws, "settings.state")
        ws.send_json({"type": "settings.add_key", "provider": "groq", "key": SECRET})
        # the earlier set_model also broadcast a (still empty) providers event; read until the new one
        for _ in range(6):
            ev = wait_for(ws, "providers")
            if ev["data"]["roles"]:
                break
        assert "fast" in ev["data"]["roles"] and ev["data"]["active"] == ["groq"]


def test_bad_inputs_get_a_readable_error_not_a_crash(tmp_path):
    app, *_ = build(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "settings.add_key", "provider": "groq", "key": "short"})
        assert "API key" in wait_for(ws, "settings.error")["data"]["message"]
        ws.send_json({"type": "settings.set_model", "name": "NOT_A_SLOT", "value": "x"})
        assert "unknown model slot" in wait_for(ws, "settings.error")["data"]["message"]
        ws.send_json({"type": "settings.get"})          # socket still alive
        wait_for(ws, "settings.state")


def test_remote_scope_cannot_touch_settings(tmp_path):
    app, svc, *_ = build(tmp_path)
    with client(app) as c:
        ws = connect(c, token=RELAY)
        assert ws.receive_json()["data"]["scope"] == "remote"
        for msg in ({"type": "settings.get"},
                    {"type": "settings.add_key", "provider": "groq", "key": SECRET},
                    {"type": "account.signin", "name": "codex"}):
            ws.send_json(msg)
            assert "only be changed" in wait_for(ws, "settings.error")["data"]["message"]
        assert svc.vault.key_entries("groq") == []


def test_test_key_reports_ok_and_failure_without_echoing_key(tmp_path):
    app, svc, fake, _ = build(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "settings.add_key", "provider": "groq", "key": SECRET})
        state = wait_for(ws, "settings.state")
        kid = state["data"]["providers"]["groq"]["keys"][0]["id"]
        ws.send_json({"type": "settings.test", "provider": "groq", "id": kid})
        ok = wait_for(ws, "settings.test_result")["data"]
        assert ok["ok"] and "2 models" in ok["message"]
        req = httpx.Request("GET", "https://x")
        fake.responses["groq"] = httpx.HTTPStatusError("bad", request=req, response=httpx.Response(401, request=req))
        ws.send_json({"type": "settings.test", "provider": "groq", "id": kid})
        bad = wait_for(ws, "settings.test_result")["data"]
        assert not bad["ok"] and "401" in bad["message"] and SECRET not in json.dumps(bad)


def test_list_models_needs_a_key_first(tmp_path):
    app, *_ = build(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "settings.list_models", "provider": "groq"})
        r = wait_for(ws, "settings.models")["data"]
        assert not r["ok"] and r["message"] == "add a key first"
        ws.send_json({"type": "settings.add_key", "provider": "groq", "key": SECRET})
        wait_for(ws, "settings.state")
        ws.send_json({"type": "settings.list_models", "provider": "groq"})
        assert wait_for(ws, "settings.models")["data"]["models"] == ["llama-a", "llama-b"]


def test_account_status_and_signin(tmp_path):
    app, svc, fake, _ = build(tmp_path)
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "account.status"})
        accts = {a["name"]: a for a in wait_for(ws, "account.status")["data"]["accounts"]}
        assert accts["codex"]["installed"] and accts["codex"]["signed_in"] is True
        assert accts["codex"]["version"].startswith("codex")
        assert accts["antigravity"]["installed"] is False and accts["antigravity"]["signed_in"] is None
        ws.send_json({"type": "account.signin", "name": "codex"})
        wait_for(ws, "settings.notice")
        assert fake.popen_calls == [["/usr/bin/codex", "login"]]
        ws.send_json({"type": "account.signin", "name": "antigravity"})
        assert "not installed" in wait_for(ws, "settings.error")["data"]["message"]
        ws.send_json({"type": "account.signin", "name": "rm -rf"})
        assert "unknown account" in wait_for(ws, "settings.error")["data"]["message"]


def test_signed_out_codex_reports_false(tmp_path):
    fake = Fake()
    fake.status_rc = 1
    app, svc, *_ = build(tmp_path, fake)
    import asyncio
    accts = {a["name"]: a for a in asyncio.run(svc.accounts())}
    assert accts["codex"]["signed_in"] is False


def test_parse_model_ids_per_provider():
    assert parse_model_ids("openrouter", {"data": [{"id": "a:free"}, {"id": "b"}]}) == ["a:free"]
    assert parse_model_ids("gemini", {"models": [
        {"name": "models/g1", "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/e1", "supportedGenerationMethods": ["embedContent"]}]}) == ["g1"]
    assert parse_model_ids("groq", "garbage") == []


def test_model_list_parsing_handles_every_provider_shape():
    from brain.settings_service import parse_model_ids
    # some providers return a bare JSON array
    assert parse_model_ids("groq", [{"id": "openai/gpt-4.1"}, {"id": "meta/llama"}, "junk"]) == ["meta/llama", "openai/gpt-4.1"]
    # OpenAI-style {"data": [...]}
    assert parse_model_ids("groq", {"data": [{"id": "b"}, {"id": "a"}]}) == ["a", "b"]
    # Gemini: only models that can generateContent, without the models/ prefix
    body = {"models": [{"name": "models/g1", "supportedGenerationMethods": ["generateContent"]},
                       {"name": "models/emb", "supportedGenerationMethods": ["embedContent"]}]}
    assert parse_model_ids("gemini", body) == ["g1"]
    # OpenRouter: free ones only
    assert parse_model_ids("openrouter", {"data": [{"id": "x:free"}, {"id": "y"}]}) == ["x:free"]
    assert parse_model_ids("groq", "nonsense") == [] and parse_model_ids("groq", None) == []


# ------------------------------------------------------------------ automatic model choice
def test_pick_model_prefers_known_good_and_skips_non_chat_models():
    from brain.settings_service import pick_model
    groq = ["whisper-large-v3", "llama-3.1-8b-instant", "llama-3.3-70b-versatile", "meta-llama/llama-guard-4-12b"]
    assert pick_model("GROQ_FAST_MODEL", groq) == "llama-3.3-70b-versatile"
    gem = ["gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash-preview-tts", "gemini-flash-lite-latest"]
    assert pick_model("GEMINI_FAST_MODEL", gem) == "gemini-flash-lite-latest"
    assert pick_model("GEMINI_LONG_MODEL", ["gemini-3.5-flash-lite", "gemini-3.5-flash"]) == "gemini-3.5-flash"
    assert pick_model("GROQ_FAST_MODEL", ["whisper-large-v3"]) == ""
    assert pick_model("NOT_A_SLOT", groq) == ""


async def test_autofill_fills_only_empty_slots_and_keeps_the_users_choice(tmp_path):
    _, svc, fake, _ = build(tmp_path)
    fake.responses["groq"] = {"data": [{"id": "llama-3.3-70b-versatile"}, {"id": "whisper-large-v3"}]}
    svc.vault.add_key("groq", SECRET)
    assert await svc.autofill_models("groq") == ["GROQ_FAST_MODEL"]
    assert svc.vault.value("GROQ_FAST_MODEL") == "llama-3.3-70b-versatile"
    svc.vault.set_model("GROQ_FAST_MODEL", "my-own-choice")
    assert await svc.autofill_models("groq") == []
    assert svc.vault.value("GROQ_FAST_MODEL") == "my-own-choice"


async def test_autofill_survives_a_provider_error(tmp_path):
    _, svc, fake, _ = build(tmp_path)
    fake.responses["groq"] = httpx.ConnectError("down")
    svc.vault.add_key("groq", SECRET)
    assert await svc.autofill_models("groq") == []


def test_adding_a_key_alone_turns_the_role_on(tmp_path):
    """The reported bug: key added, 'roles: none' stayed. Now the model is picked automatically."""
    app, svc, fake, _ = build(tmp_path)
    fake.responses["groq"] = {"data": [{"id": "llama-3.3-70b-versatile"}]}
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "settings.add_key", "provider": "groq", "key": SECRET})
        for _ in range(10):
            ev = wait_for(ws, "providers")
            if ev["data"]["roles"]:
                break
        assert "fast" in ev["data"]["roles"] and ev["data"]["active"] == ["groq"]


# ------------------------------------------------------------------ app: static UI and in-app update
def test_the_brain_serves_the_ui_and_still_answers_health_and_ws(tmp_path):
    static = tmp_path / "dist"
    static.mkdir()
    (static / "index.html").write_text("<html>JARVIS UI</html>")
    from starlette.testclient import TestClient
    bus = EventBus()
    policy = PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", AuditLog(tmp_path / "a.jsonl"))
    graph = build_graph(ScriptedLLM(), FakeHub(), policy, emit=bus.publish)
    served = create_app(graph, bus, "local-token", static_dir=static)
    with TestClient(served) as c:
        assert "JARVIS UI" in c.get("/").text
        assert c.get("/health").json()["ok"] is True
    with client(served) as c:
        ws = connect(c)
        assert ws.receive_json()["type"] == "hello"


def test_app_window_origin_may_connect_but_a_random_site_may_not(tmp_path):
    import pytest as _pt
    from starlette.websockets import WebSocketDisconnect
    app, *_ = build(tmp_path)
    from starlette.testclient import TestClient
    with TestClient(app) as c:
        with c.websocket_connect("/ws", headers={"origin": "http://127.0.0.1:8765"}) as ws:
            ws.send_json({"type": "auth", "token": "local-token"})
            assert ws.receive_json()["type"] == "hello"
        with _pt.raises(WebSocketDisconnect), c.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.send_json({"type": "auth", "token": "local-token"})
            ws.receive_json()


def test_app_update_over_the_socket(tmp_path, monkeypatch):
    import base64
    import io
    import zipfile
    from brain import updater
    called = {}
    monkeypatch.setattr(updater, "apply", lambda raw: called.setdefault("raw", raw) and {"from": "0.3.0", "to": "0.4.0", "backup": "b.zip"})
    app, svc, fake, audit = build(tmp_path)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("VERSION", "0.4.0")
    with client(app) as c:
        ws = connect(c)
        ws.receive_json()
        ws.send_json({"type": "app.update", "data": base64.b64encode(b.getvalue()).decode()})
        n = wait_for(ws, "settings.notice")
        n2 = wait_for(ws, "settings.notice")
        assert "0.3.0" in n2["data"]["message"] and "0.4.0" in n2["data"]["message"]
        assert called["raw"] == b.getvalue()
        ws.send_json({"type": "app.update", "data": "!!!not-base64!!!"})
        assert "could not be read" in wait_for(ws, "settings.error")["data"]["message"]
    assert "app_updated" in (tmp_path / "audit.jsonl").read_text()


def test_a_phone_cannot_update_the_app(tmp_path):
    app, *_ = build(tmp_path)
    with client(app) as c:
        ws = connect(c, token=RELAY)
        assert ws.receive_json()["data"]["scope"] == "remote"
        ws.send_json({"type": "app.update", "data": "AAAA"})
        assert "only be changed from the app on this PC" in wait_for(ws, "settings.error")["data"]["message"]


def test_cerebras_picks_gpt_oss_then_glm_then_anything_chat():
    from brain.settings_service import pick_model
    assert pick_model("CEREBRAS_SMART_MODEL", ["llama3.1-8b", "gpt-oss-120b", "zai-glm-4.7"]) == "gpt-oss-120b"
    assert pick_model("CEREBRAS_SMART_MODEL", ["llama3.1-8b", "zai-glm-4.7"]) == "zai-glm-4.7"
    assert pick_model("CEREBRAS_FAST_MODEL", ["text-embedding-x"]) == ""
