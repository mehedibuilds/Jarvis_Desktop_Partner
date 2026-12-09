"""Random and malformed messages must never drop the connection or crash the brain."""
import random

from tests.test_server import client, connect, make_app, read_until

TYPES = ["say", "approve", "voice", "voice.audio", "voice.interrupt", "ping", "settings.get", "settings.set_voice",
         "settings.add_key", "settings.remove_key", "settings.set_model", "memory.add", "memory.delete", "memory.clear",
         "app.update", "nonsense", None, 5]
VALUES = [None, "", "x" * 5000, 0, -1, 10**12, 3.5, True, [], {}, {"a": 1}, ["x"], "জার্ভিস", "\u0000", "AAAA"]


def test_random_messages_keep_the_socket_alive(tmp_path):
    random.seed(3)
    app, _ = make_app(tmp_path)
    with client(app) as c:
        ws = connect(c)
        for _ in range(300):
            msg = {"type": random.choice(TYPES)}
            for k in random.sample(["text", "answers", "confirm", "approval_id", "enabled", "audio", "ptt", "key",
                                    "value", "id", "provider", "data", "kind", "name"], 3):
                msg[k] = random.choice(VALUES)
            if msg["type"] in ("memory.clear", "app.update", "settings.remove_key"):
                continue          # real side effects; covered by their own tests
            ws.send_json(msg)
        ws.send_text("not json")
        ws.send_text("[1, 2, 3]")
        ws.send_json({"type": "ping"})
        read_until(ws, "pong", limit=5000)


def test_random_settings_memory_and_voice_messages(tmp_path):
    from brain.events import EventBus
    from brain.graph import build_graph
    from brain.llm import LLM
    from brain.memory import Memory
    from brain.policy import AuditLog, PolicyEngine
    from brain.server import create_app
    from brain.settings_service import SettingsService
    from brain.vault import MemoryStore, Vault
    from brain.voice.fake import FakeVoice
    from tests.test_graph import FakeHub, ScriptedLLM
    from tests.test_server import ROOT, TOKEN

    random.seed(11)
    vault = Vault(MemoryStore(), tmp_path / "settings.json", environ={})
    audit = AuditLog(tmp_path / "audit.jsonl")
    svc = SettingsService(vault, LLM(lookup=vault), audit)
    bus = EventBus()
    graph = build_graph(ScriptedLLM(), FakeHub(), PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", audit), emit=bus.publish)
    mem = Memory(tmp_path / "m.db")
    app = create_app(graph, bus, TOKEN, settings=svc, memory=mem, voice_service=FakeVoice())
    keys = ["edge_voice", "speech_lang", "wake", "wake_window", "address", "greeting", "bogus", 7, None]
    with client(app) as c:
        ws = connect(c)
        for _ in range(250):
            t = random.choice(["settings.set_voice", "memory.add", "memory.delete", "settings.get", "voice",
                               "voice.interrupt", "settings.set_model", "settings.list_models"])
            msg = {"type": t, "key": random.choice(keys), "value": random.choice(VALUES), "text": random.choice(VALUES),
                   "id": random.choice(VALUES), "enabled": random.choice(VALUES), "provider": random.choice(VALUES),
                   "name": random.choice(VALUES), "kind": random.choice(VALUES)}
            ws.send_json(msg)
        ws.send_json({"type": "ping"})
        read_until(ws, "pong", limit=20000)
    v = vault.voice()
    assert isinstance(v["wake"], bool) and isinstance(v["wake_window"], int) and 0 <= v["wake_window"] <= 120
    assert v["speech_lang"] in ("bn", "en")
    mem.close()
