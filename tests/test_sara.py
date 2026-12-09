import asyncio

import httpx
import pytest

from brain.memory import CombinedHub
from brain.policy.engine import PolicyEngine, Session
from brain.sara import SaraTools
from brain.vault import MemoryStore, Vault, VaultError

TOKEN = "t" * 32


def vault(tmp_path, **env):
    return Vault(MemoryStore(), path=tmp_path / "s.json", environ=env)


def run(c):
    return asyncio.run(c)


def test_set_and_read_back(tmp_path):
    v = vault(tmp_path)
    assert v.sara() == ("", "")
    v.set_sara("https://sara.example.com/", TOKEN)
    assert v.sara() == ("https://sara.example.com", TOKEN)
    pub = v.public()["sara"]
    assert pub == {"configured": True, "url": "https://sara.example.com", "last4": TOKEN[-4:]}
    assert TOKEN not in str(v.public())
    assert TOKEN not in (tmp_path / "s.json").read_text()      # the file never holds the secret
    v.clear_sara()
    assert v.sara() == ("", "") and not v.public()["sara"]["configured"]


@pytest.mark.parametrize("url", ["", "ftp://x.com", "http://sara.example.com", "https://a b.com", "javascript:alert(1)",
                                 "https://x.com/?q=1", "https://" + "a" * 250 + ".com"])
def test_bad_urls_refused(tmp_path, url):
    with pytest.raises(VaultError):
        vault(tmp_path).set_sara(url, TOKEN)


@pytest.mark.parametrize("token", ["", "short", "x" * 30 + " y", "x" * 300])
def test_bad_tokens_refused(tmp_path, token):
    with pytest.raises(VaultError):
        vault(tmp_path).set_sara("https://s.example.com", token)


def test_http_allowed_for_localhost_only(tmp_path):
    v = vault(tmp_path)
    v.set_sara("http://127.0.0.1:8770", TOKEN)
    assert v.sara()[0] == "http://127.0.0.1:8770"


def test_env_fallback(tmp_path):
    v = vault(tmp_path, SARA_URL="https://e.example.com", SARA_TOKEN=TOKEN)
    assert v.sara() == ("https://e.example.com", TOKEN)


def make(tmp_path, answer):
    v = vault(tmp_path)
    v.set_sara("https://sara.example.com", TOKEN)
    seen, ev = {}, []

    async def post(url, headers, body, timeout):
        seen.update(url=url, headers=headers, body=body)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return SaraTools(v, emit=lambda t, **d: ev.append((t, d)), post=post), seen, ev


def test_ask_ok_and_lights(tmp_path):
    t, seen, ev = make(tmp_path, (200, {"ok": True, "reply": "  hello  "}))
    res = run(t.call("ask_sara", {"text": "tumi kemon acho"}))
    assert res == {"ok": True, "message": "hello", "from": "sara"}
    assert seen["url"] == "https://sara.example.com/ask" and seen["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert [e[1]["state"] for e in ev] == ["working", "idle"] and all(e[1]["id"] == "sara" for e in ev)


@pytest.mark.parametrize("answer,word", [
    ((401, {"ok": False}), "token"), ((503, None), "not answering"), ((200, {"ok": True, "reply": ""}), "could not"),
    ((200, None), "could not"), ((500, {"ok": False}), "could not"), (httpx.ConnectError("x"), "reach")])
def test_failures_are_clean_and_go_idle(tmp_path, answer, word):
    t, _, ev = make(tmp_path, answer)
    res = run(t.call("ask_sara", {"text": "hi"}))
    assert res["ok"] is False and word in res["message"] and TOKEN not in res["message"]
    assert ev[-1][1]["state"] == "idle"


def test_not_configured_and_no_schema(tmp_path):
    t = SaraTools(vault(tmp_path))
    assert t.schemas() == []
    assert run(t.call("ask_sara", {"text": "hi"}))["ok"] is False
    assert run(t.call("other", {}))["ok"] is False


def test_empty_or_huge_text_never_sent(tmp_path):
    t, seen, _ = make(tmp_path, (200, {"ok": True, "reply": "x"}))
    assert not run(t.call("ask_sara", {"text": "  "}))["ok"]
    assert not run(t.call("ask_sara", {"text": "a" * 4001}))["ok"]
    assert not seen


def test_long_reply_capped(tmp_path):
    t, _, _ = make(tmp_path, (200, {"ok": True, "reply": "a" * 9000}))
    assert len(run(t.call("ask_sara", {"text": "hi"}))["message"]) == 3000


def test_check(tmp_path):
    v = vault(tmp_path)
    v.set_sara("https://sara.example.com", TOKEN)

    def mk(r):
        async def get(url, headers, timeout):
            if isinstance(r, Exception):
                raise r
            return r
        return SaraTools(v, get=get)

    assert run(mk((200, {"ok": True, "ready": True})).check())["ok"]
    assert "starting" in run(mk((200, {"ok": True, "ready": False})).check())["message"]
    assert "token" in run(mk((401, None)).check())["message"]
    assert not run(mk(httpx.ConnectError("x")).check())["ok"]
    assert not run(SaraTools(vault(tmp_path / "n")).check())["ok"]


def test_combined_hub_routes_and_names(tmp_path):
    t, _, _ = make(tmp_path, (200, {"ok": True, "reply": "yo"}))

    class Main:
        names = ["a"]
        def schemas(self): return []
        async def call(self, n, a): return {"ok": True, "message": "main"}

    class Mem:
        def schemas(self): return []
        async def call(self, n, a): return {"ok": True, "message": "mem"}

    hub = CombinedHub(Main(), Mem(), t)
    assert "ask_sara" in hub.names
    assert run(hub.call("ask_sara", {"text": "hi"}))["message"] == "yo"
    assert run(hub.call("zzz", {}))["message"] == "main"


def test_policy_tier_and_taint():
    from pathlib import Path
    import brain.sara
    root = Path(brain.sara.__file__).resolve().parents[1]
    pe = PolicyEngine.from_yaml(root / "config" / "tiers.yaml")
    assert int(pe.effective_tier("ask_sara", {"text": "hi"})) == 1
    assert pe.spec("ask_sara").taints is True
    sess = Session(id="x")
    pe.after_call("ask_sara", {"text": "hi"}, sess, ok=True, approved_by=None)
    assert sess.tainted is True
