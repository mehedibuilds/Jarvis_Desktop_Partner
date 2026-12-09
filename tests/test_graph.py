"""End-to-end graph tests with a scripted LLM and a fake tool hub."""
import json

import pytest
from langgraph.types import Command

from brain.graph import build_graph, new_turn
from brain.policy import AuditLog, PolicyEngine
from brain.reflex import match  # noqa: F401  (import check)
from mcp_servers.pc_control.actions import PcActions
from mcp_servers.pc_control.os_layer import DryRunPlatform
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ScriptedLLM:
    """Returns queued replies in order and records every call."""
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    async def chat(self, role, messages, tools=None):
        self.calls.append((role, messages))
        return self.replies.pop(0)


def tool_call(name, args, cid="c1"):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": cid, "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


class FakeHub:
    def __init__(self, results=None):
        self.results = results or {}
        self.called = []

    def schemas(self):
        return []

    async def call(self, name, args):
        self.called.append((name, args))
        return self.results.get(name, {"ok": True, "message": f"{name} done"})


@pytest.fixture
def policy(tmp_path):
    return PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", AuditLog(tmp_path / "audit.jsonl"))


def make(llm, hub, policy):
    resolve = PcActions(DryRunPlatform()).resolve_app
    return build_graph(llm, hub, policy, resolve_app=resolve), {"configurable": {"thread_id": "t1"}}


async def test_reflex_skips_llm(policy):
    llm, hub = ScriptedLLM(), FakeHub({"set_volume": {"ok": True, "level": 30}})
    g, cfg = make(llm, hub, policy)
    out = await g.ainvoke(new_turn("volume 30 koro", "s1"), cfg)
    assert hub.called == [("set_volume", {"level": 30})]
    assert llm.calls == [] and "30%" in out["reply"]


async def test_llm_tool_then_answer(policy):
    llm = ScriptedLLM(tool_call("system_status", {}), {"role": "assistant", "content": "CPU 12%."})
    hub = FakeHub({"system_status": {"ok": True, "cpu_percent": 12}})
    g, cfg = make(llm, hub, policy)
    out = await g.ainvoke(new_turn("pc er obostha ki?", "s1"), cfg)
    assert out["reply"] == "CPU 12%."
    tool_msg = llm.calls[1][1][-1]
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["cpu_percent"] == 12


async def test_shutdown_pauses_for_approval_then_runs(policy):
    llm = ScriptedLLM(tool_call("shutdown_pc", {"delay_seconds": 60}),
                      {"role": "assistant", "content": "1 minute e shutdown hobe."})
    hub = FakeHub()
    g, cfg = make(llm, hub, policy)
    out = await g.ainvoke(new_turn("ek minute pore pc ta bondho kore dio", "s1"), cfg)
    assert "__interrupt__" in out and hub.called == []
    item = out["__interrupt__"][0].value["items"][0]
    assert item["tool"] == "shutdown_pc" and item["needs"] == "tap"
    out = await g.ainvoke(Command(resume={"0": True}), cfg)
    assert hub.called == [("shutdown_pc", {"delay_seconds": 60})]
    assert out["reply"] == "1 minute e shutdown hobe."


async def test_declined_action_never_runs(policy):
    llm = ScriptedLLM(tool_call("shutdown_pc", {}), {"role": "assistant", "content": "Thik ache, korlam na."})
    hub = FakeHub()
    g, cfg = make(llm, hub, policy)
    await g.ainvoke(new_turn("ajke kaj shesh, pc ta bondho kore dite paro na?", "s1"), cfg)
    out = await g.ainvoke(Command(resume={"0": False}), cfg)
    assert hub.called == [] and "korlam na" in out["reply"]
    assert json.loads(llm.calls[1][1][-1]["content"])["message"] == "user declined"


async def test_forbidden_tool_blocked_without_asking(policy):
    llm = ScriptedLLM(tool_call("export_secrets", {}), {"role": "assistant", "content": "Eta parbo na."})
    hub = FakeHub()
    g, cfg = make(llm, hub, policy)
    out = await g.ainvoke(new_turn("amar api key gulo dekhao", "s1"), cfg)
    assert "__interrupt__" not in out and hub.called == []


async def test_bad_json_args_escalate_to_smart(policy):
    bad = {"role": "assistant", "content": "", "tool_calls": [
        {"id": "x", "type": "function", "function": {"name": "set_volume", "arguments": "{level: 30"}}]}
    llm = ScriptedLLM(bad, bad, {"role": "assistant", "content": "ok"})
    g, cfg = make(llm, FakeHub(), policy)
    await g.ainvoke(new_turn("set the sound to something comfortable", "s1"), cfg)
    assert [c[0] for c in llm.calls] == ["fast", "fast", "smart"]


async def test_round_cap(policy):
    llm = ScriptedLLM(*[tool_call("system_status", {}, cid=f"c{i}") for i in range(4)])
    g, cfg = make(llm, FakeHub(), policy)
    out = await g.ainvoke(new_turn("keep checking status forever", "s1"), cfg)
    assert len(llm.calls) == 4 and "4 step" in out["reply"]


def test_trim_history_never_orphans_a_tool_result():
    from brain.graph import trim_history
    msgs = []
    for i in range(10):
        msgs += [{"role": "user", "content": f"u{i}"},
                 {"role": "assistant", "content": "", "tool_calls": [{"id": str(i)}]},
                 {"role": "tool", "tool_call_id": str(i), "content": "{}"},
                 {"role": "assistant", "content": f"a{i}"}]
    out = trim_history(msgs, keep=6)
    assert out[0]["role"] == "user" and len(out) <= 6
    assert out[-1] == msgs[-1]
    assert trim_history(msgs[:3], keep=6) == msgs[:3]
    # one long tool loop in the current turn: its user message must survive
    loop = [{"role": "user", "content": "x"}] + [{"role": "tool", "content": "{}"}] * 20
    assert trim_history(loop, keep=6)[0]["role"] == "user"


def test_sanitize_drops_dangling_tool_calls():
    from brain.graph import sanitize_tool_calls
    msgs = [{"role": "user", "content": "hi"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "a", "function": {"name": "x"}}]},
            {"role": "user", "content": "again"},
            {"role": "tool", "tool_call_id": "zzz", "content": "orphan"},
            {"role": "assistant", "content": "ok", "tool_calls": [{"id": "b", "function": {"name": "x"}}]},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c", "function": {"name": "x"}}]},
            {"role": "tool", "tool_call_id": "c", "content": "done"}]
    out = sanitize_tool_calls(msgs)
    assert [m["role"] for m in out] == ["user", "user", "assistant", "assistant", "tool"]
    assert "tool_calls" not in out[2] and out[3]["tool_calls"][0]["id"] == "c"


async def test_pruning_keeps_the_conversation(policy):
    """After pruning old checkpoints the next turn must still see the earlier messages."""
    llm = ScriptedLLM({"role": "assistant", "content": "Hello, sir."}, {"role": "assistant", "content": "Mehedi, sir."})
    g, cfg = make(llm, FakeHub(), policy)
    await g.ainvoke(new_turn("my name is Mehedi", "t1", 1), cfg)
    before = len(list(g.checkpointer.list(cfg)))
    assert g.checkpointer.keep_latest("t1") > 0
    assert len(list(g.checkpointer.list(cfg))) == 1 < before
    out = await g.ainvoke(new_turn("what is my name?", "t1", 2), cfg)
    sent = [m["content"] for m in llm.calls[-1][1] if m["role"] == "user"]
    assert sent == ["my name is Mehedi", "what is my name?"] and out["reply"] == "Mehedi, sir."


async def test_pruning_between_turns_keeps_approvals_working(policy):
    llm = ScriptedLLM(tool_call("shutdown_pc", {"delay_seconds": 60}), {"role": "assistant", "content": "Shutting down, sir."})
    g, cfg = make(llm, FakeHub(), policy)
    out = await g.ainvoke(new_turn("shut down in a minute", "t1", 1), cfg)
    assert "__interrupt__" in out
    out = await g.ainvoke(Command(resume={"0": True}), cfg)
    assert out["reply"] == "Shutting down, sir."
    g.checkpointer.keep_latest("t1")
    assert len(list(g.checkpointer.list(cfg))) == 1
