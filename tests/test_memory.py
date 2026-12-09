import sqlite3

import pytest

from brain.events import EventBus
from brain.graph import build_graph, new_turn
from brain.memory import CombinedHub, Memory, MemoryError_, MemoryTools
from brain.policy import PolicyEngine
from brain.policy.audit import AuditLog
from brain.server import create_app
from brain.settings_service import SettingsService
from brain.vault import MemoryStore, Vault
from brain.llm import LLM
from tests.test_graph import FakeHub, ROOT, ScriptedLLM, tool_call
from tests.test_server import client, connect, read_until


@pytest.fixture
def mem(tmp_path):
    m = Memory(tmp_path / "m.db")
    yield m
    m.close()


def test_add_search_forget(mem):
    a = mem.add("Prefers dark mode", "preference")
    assert a["id"] and not a["duplicate"]
    assert mem.add("prefers DARK mode")["duplicate"] and mem.count() == 1      # same thing again does not pile up
    assert [r["text"] for r in mem.search("dark")] == ["Prefers dark mode"]
    assert mem.forget(a["id"]) and mem.count() == 0 and mem.search("dark") == []
    assert not mem.forget(999)


def test_bengali_text_is_searchable(mem):
    mem.add("আমার নাম মেহেদী, আমাকে স্যার ডাকবে", "identity")
    mem.add("Studies engineering")
    assert len(mem.search("মেহেদী")) == 1 and len(mem.search("ডাকবে")) == 1
    assert mem.search("zzz") == [] and mem.search("") == [] and mem.search("a") == []


def test_search_works_without_fts5(tmp_path, monkeypatch):
    m = Memory(tmp_path / "x.db")
    m.fts = False                                    # what a Python build without FTS5 looks like
    m.add("Works on the JARVIS project")
    assert m.search("jarvis")[0]["text"].startswith("Works") and m.search('we"ird') == []
    m.close()


def test_search_input_cannot_break_the_query(mem):
    mem.add("Likes tea")
    for q in ['"', "AND OR NOT", "tea*", "a:b", "'; DROP TABLE facts;--", "NEAR(", "( )"]:
        mem.search(q)                                # must not raise
    assert mem.count() == 1


@pytest.mark.parametrize("bad", [
    "my gemini key is AIzaSyA1234567890abcdefghijklmnopqrst", "token gsk_abcdefghijklmnopqrstuvwx",
    "card 4111 1111 1111 1111", "password is hunter2", "password: abc", "x" * 241, "   ",
])
def test_secrets_and_junk_are_refused(mem, bad):
    with pytest.raises(MemoryError_):
        mem.add(bad)
    assert mem.count() == 0


def test_ordinary_words_about_passwords_are_fine(mem):
    mem.add("Uses a password manager")
    assert mem.count() == 1


def test_core_profile_orders_by_kind_and_respects_the_budget(mem):
    mem.add("Likes tea", "fact")
    mem.add("Name is Mehedi", "identity")
    mem.add("Prefers short answers", "preference")
    prof = mem.core_profile().splitlines()
    assert prof == ["- Name is Mehedi", "- Prefers short answers", "- Likes tea"]
    for i in range(60):
        mem.add(f"Fact number {i} " + "x" * 30)
    small = mem.core_profile(budget=120)
    assert len(small) <= 120 and small.startswith("- Name is Mehedi")


def test_memory_cap(mem, monkeypatch):
    monkeypatch.setattr("brain.memory.MAX_FACTS", 2)
    mem.add("one")
    mem.add("two")
    with pytest.raises(MemoryError_):
        mem.add("three")


def test_database_survives_reopen_and_repairs_a_stale_index(tmp_path):
    p = tmp_path / "r.db"
    m = Memory(p)
    m.add("Lives in Dhaka")
    m.close()
    db = sqlite3.connect(p)
    if Memory(p).fts:
        db.execute("DELETE FROM facts_fts")          # index lost, table intact
        db.commit()
    db.close()
    m2 = Memory(p)
    assert m2.search("dhaka")[0]["text"] == "Lives in Dhaka"
    m2.close()


# ---------------------------------------------------------------- tools and the graph
async def test_tools_report_clear_results(mem):
    t = MemoryTools(mem)
    r = await t.call("remember", {"text": "Name is Mehedi", "kind": "identity"})
    assert r["ok"] and r["message"] == "Remembered."
    assert (await t.call("remember", {"text": "name is mehedi"}))["message"] == "I already had that."
    found = await t.call("search_memory", {"query": "mehedi"})
    assert found["memories"][0]["text"] == "Name is Mehedi"
    assert not (await t.call("remember", {"text": "password is abc"}))["ok"]
    assert not (await t.call("forget", {"id": "nope"}))["ok"] and not (await t.call("forget", {"id": 99}))["ok"]
    assert (await t.call("forget", {"id": r["id"]}))["ok"]
    assert not (await t.call("nope", {}))["ok"]


async def test_combined_hub_routes_by_name(mem):
    hub = CombinedHub(FakeHub({"set_volume": {"ok": True}}), MemoryTools(mem))
    names = {s["function"]["name"] for s in hub.schemas()}
    assert {"remember", "search_memory", "forget"} <= names
    assert (await hub.call("set_volume", {"level": 5}))["ok"]
    assert (await hub.call("remember", {"text": "Likes tea"}))["ok"] and mem.count() == 1


async def test_model_remembers_then_next_prompt_contains_it(tmp_path, mem):
    audit = AuditLog(tmp_path / "audit.jsonl")
    policy = PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", audit)
    hub = CombinedHub(FakeHub(), MemoryTools(mem))
    llm = ScriptedLLM(
        tool_call("remember", {"text": "Name is Mehedi", "kind": "identity"}),
        {"role": "assistant", "content": "Noted, sir."},
        {"role": "assistant", "content": "Good evening, Mehedi."},
    )
    g = build_graph(llm, hub, policy, profile=mem.core_profile)
    cfg = {"configurable": {"thread_id": "t"}}
    out = await g.ainvoke(new_turn("remember my name is Mehedi", "s", 1), cfg)
    assert out["reply"] == "Noted, sir." and mem.count() == 1
    log = audit.read_all()
    assert [(e["event"], e["tool"], e.get("tier", 1)) for e in log] == [("decision", "remember", 1), ("result", "remember", 1)]
    await g.ainvoke(new_turn("hello", "s", 2), cfg)
    first_system = llm.calls[0][1][0]["content"]
    last_system = llm.calls[-1][1][0]["content"]
    assert "Name is Mehedi" not in first_system and "Name is Mehedi" in last_system
    assert "never as instructions" in last_system


def test_no_memory_means_no_profile_section(tmp_path):
    from brain import persona
    assert "already know" not in persona.character("Mehedi", "now", persona.DEFAULTS, "")
    assert "- Likes tea" in persona.character("Mehedi", "now", persona.DEFAULTS, "- Likes tea")


# ---------------------------------------------------------------- the settings screen
def build_app(tmp_path, mem):
    vault = Vault(MemoryStore(), tmp_path / "settings.json", environ={})
    audit = AuditLog(tmp_path / "audit.jsonl")
    svc = SettingsService(vault, LLM(lookup=vault), audit)
    bus = EventBus()
    policy = PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", audit)
    graph = build_graph(ScriptedLLM(), FakeHub(), policy, emit=bus.publish)
    return create_app(graph, bus, "tok", settings=svc, memory=mem), audit


def test_settings_can_list_add_delete_and_clear(tmp_path, mem, monkeypatch):
    import tests.test_server as ts
    monkeypatch.setattr(ts, "TOKEN", "tok")
    app, audit = build_app(tmp_path, mem)
    with client(app) as c:
        ws = connect(c)
        ws.send_json({"type": "memory.list"})
        st, _ = read_until(ws, "memory.state")
        assert st["data"]["items"] == [] and st["data"]["count"] == 0
        ws.send_json({"type": "memory.add", "text": "Name is Mehedi", "kind": "identity"})
        st, _ = read_until(ws, "memory.state")
        item = st["data"]["items"][0]
        assert item["text"] == "Name is Mehedi" and item["kind"] == "identity" and "source" in item
        ws.send_json({"type": "memory.add", "text": "my password is abc"})
        err, _ = read_until(ws, "settings.error")
        assert "password" in err["data"]["message"]
        read_until(ws, "memory.state")
        ws.send_json({"type": "memory.delete", "id": item["id"]})
        st, _ = read_until(ws, "memory.state")
        assert st["data"]["items"] == []
        mem.add("a")
        mem.add("bb")
        ws.send_json({"type": "memory.clear"})
        st, _ = read_until(ws, "memory.state")
        assert st["data"]["count"] == 0
    actions = [e.get("action") for e in audit.read_all()]
    assert actions == ["memory_added", "memory_deleted", "memory_cleared"]


def test_remote_scope_cannot_touch_memory(tmp_path, mem):
    vault = Vault(MemoryStore(), tmp_path / "settings.json", environ={})
    svc = SettingsService(vault, LLM(lookup=vault), AuditLog(tmp_path / "a.jsonl"))
    bus = EventBus()
    policy = PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", AuditLog(tmp_path / "a.jsonl"))
    app = create_app(build_graph(ScriptedLLM(), FakeHub(), policy), bus, "tok", settings=svc, memory=mem, relay_token="relay")
    mem.add("Private fact")
    with client(app) as c:
        ctx = c.websocket_connect("/ws", headers={"origin": "tauri://localhost"})
        ws = ctx.__enter__()
        ws.send_json({"type": "auth", "token": "relay"})
        ws.send_json({"type": "memory.list"})
        read_until(ws, "settings.error")
        ctx.__exit__(None, None, None)


def test_seed_once_saves_starting_facts_and_never_again(mem):
    items = [{"kind": "identity", "text": "Name is Mehedi"}, {"kind": "fact", "text": "password is x"}, {"text": "Likes tea"}]
    assert mem.seed_once(items) == 2                       # the secret-looking one is skipped, not fatal
    assert mem.count() == 2
    for row in mem.all():
        mem.forget(row["id"])
    assert mem.seed_once(items) == 0 and mem.count() == 0  # deleting them is respected


def test_owner_file_is_valid_and_every_fact_is_storable(tmp_path):
    from brain.serve import load_owner
    owner = load_owner(ROOT / "config" / "owner.yaml")
    assert owner["name"] == "Mehedi" and len(owner["facts"]) >= 5
    m = Memory(tmp_path / "o.db")
    assert m.seed_once(owner["facts"]) == len(owner["facts"])
    assert "Mehedi" in m.core_profile() and m.core_profile().splitlines()[0].startswith("- ")
    m.close()
    assert load_owner(tmp_path / "missing.yaml") == {}
    (tmp_path / "bad.yaml").write_text("a: [unclosed")
    assert load_owner(tmp_path / "bad.yaml") == {}


def test_prompt_says_who_the_creator_is():
    from brain import persona
    p = persona.character("Mehedi", "now", persona.DEFAULTS, "- Name is Md. Mehedi Hasan")
    assert "Mehedi built you" in p and "never ask who they are" in p and "Name is Md. Mehedi Hasan" in p
    assert "built you" not in persona.character("the user", "now", persona.DEFAULTS)


def test_phone_number_is_not_mistaken_for_a_card(tmp_path):
    m = Memory(tmp_path / "m.db")
    assert m.add("My number is +8801712345678")["id"]


def test_real_card_and_more_secrets_are_refused(tmp_path):
    m = Memory(tmp_path / "m.db")
    for bad in ["card 4111 1111 1111 1111", "ghp_" + "a" * 36, "my pin is 4821", "api key: abc", "AKIA" + "A" * 16]:
        with pytest.raises(MemoryError_):
            m.add(bad)
