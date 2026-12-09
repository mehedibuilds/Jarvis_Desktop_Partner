"""The JARVIS orchestrator as a LangGraph state machine.

    user text
      -> reflex   exact command? skip the LLM
      -> plan     LLM picks tools (fast role; smart after 2 tool failures)
      -> gate     policy engine decides each call (code, not LLM)
      -> approve  pauses with interrupt() if any call needs a tap/fingerprint
      -> execute  runs allowed calls, records results, back to plan

Side effects live only in gate (audit) and execute (tools). approve has
none, because LangGraph re-runs an interrupted node from its start.
"""
from __future__ import annotations

import json
import operator
import os
import time
from datetime import datetime
from typing import Annotated, Any, Callable, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from brain import bangla, persona, reflex
from brain.contracts import Approval, Mode, Session
from brain.events import Emit, noop_emit
from brain.llm import ChatModel, NoModelError, parse_args
from brain.policy import PolicyEngine
from brain.tools import Hub

MAX_ROUNDS = 4
TOOL_RESULT_CHARS = 6000      # free tiers count tokens per minute: a huge tool result must not eat them

class State(TypedDict, total=False):
    messages: Annotated[list[dict], operator.add]
    session_id: str
    turn: int
    tainted: bool
    mode: int
    rounds: int
    failures: int
    pending: list[dict]       # [{id, name, args, error}]
    decisions: list[dict]     # [{allow, needs, tier, reason}]
    approvals: list[bool]
    reply: str
    voice: bool               # this turn came from the microphone
    speech: str               # what to say aloud (voice turns only)


HISTORY_MESSAGES = 16


def trim_history(messages: list[dict], keep: int = HISTORY_MESSAGES) -> list[dict]:
    """The last `keep` messages, starting at a user message so a tool result is never left
    without the assistant call that asked for it. Keeps prompts (and free-tier token use) small."""
    if len(messages) <= keep:
        return messages
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=0)
    start = len(messages) - keep
    while start < last_user and messages[start].get("role") != "user":
        start += 1
    return messages[min(start, last_user):]


class BoundedSaver(InMemorySaver):
    """InMemorySaver keeps every step of every turn forever (its own prune() is not implemented), so a
    JARVIS left running all day slowly fills memory. After each finished turn only the newest
    checkpoint is needed: it already holds the whole conversation."""

    def keep_latest(self, thread_id: str) -> int:
        removed = 0
        for ns, cps in list(self.storage.get(thread_id, {}).items()):
            if len(cps) <= 1:
                continue
            latest = max(cps)                       # ids are time-ordered; InMemorySaver picks the max too
            versions = self.serde.loads_typed(cps[latest][0]).get("channel_versions", {})
            for cid in [c for c in cps if c != latest]:
                del cps[cid]
                self.writes.pop((thread_id, ns, cid), None)
                removed += 1
            for key in [k for k in self.blobs if k[0] == thread_id and k[1] == ns and versions.get(k[2]) != k[3]]:
                del self.blobs[key]
        return removed


def sanitize_tool_calls(messages: list[dict]) -> list[dict]:
    """Providers reject a request where an assistant tool call has no matching tool result (or the reverse).
    An interrupted or failed turn can leave such a gap in the saved chat; this drops the dangling half so
    one bad turn never makes every later turn fail."""
    answered = {m.get("tool_call_id") for m in messages if m.get("role") == "tool"}
    asked = {c.get("id") for m in messages if m.get("role") == "assistant" for c in (m.get("tool_calls") or [])}
    out = []
    for m in messages:
        if m.get("role") == "tool" and m.get("tool_call_id") not in asked:
            continue
        calls = m.get("tool_calls") or []
        if m.get("role") == "assistant" and calls and any(c.get("id") not in answered for c in calls):
            if not (m.get("content") or "").strip():
                continue
            m = {k: v for k, v in m.items() if k != "tool_calls"}
        out.append(m)
    return out


def _clean(msg: dict) -> dict:
    return {k: v for k, v in msg.items() if not k.startswith("_")}


def build_graph(llm: ChatModel, hub: Hub, policy: PolicyEngine,
                resolve_app: Callable[[str], Any] | None = None, checkpointer=None,
                emit: Emit = noop_emit, style: Callable[[], dict] | None = None,
                profile: Callable[[], str] | None = None):
    user_name = os.getenv("JARVIS_USER_NAME", "the user")
    cfg_now = style or (lambda: dict(persona.DEFAULTS))

    # ------------------------------------------------------------ nodes
    def reflex_node(state: State) -> dict:
        turn = state.get("turn", 0)
        emit("node", turn=turn, node="reflex")
        last = state["messages"][-1]
        plan = reflex.match(last.get("content", ""), resolve_app)
        if not plan:
            emit("mode", turn=turn, mode="fast")
            return {"mode": int(Mode.FAST), "pending": [], "rounds": 0, "failures": 0}
        emit("mode", turn=turn, mode="reflex")
        pending = [{"id": f"reflex-{turn}-{i}", "name": n, "args": a, "error": None}
                   for i, (n, a) in enumerate(plan.calls)]
        return {"mode": int(Mode.REFLEX), "pending": pending, "rounds": 0, "failures": 0}

    async def plan_node(state: State) -> dict:
        rounds = state.get("rounds", 0)
        turn = state.get("turn", 0)
        emit("node", turn=turn, node="plan")
        if rounds >= MAX_ROUNDS:
            text = "I stopped after 4 steps and the job is not finished. Try splitting it into smaller requests."
            return {"reply": text, "speech": persona.line("rounds", cfg_now()), "pending": [], "messages": [{"role": "assistant", "content": text}]}
        role = "smart" if state.get("failures", 0) >= 2 else "fast"
        if role == "smart":
            emit("mode", turn=turn, mode="careful")
        cfg = cfg_now()
        system = persona.character(user_name, datetime.now().strftime("%A %d %B %Y, %H:%M"), cfg, profile() if profile else "")
        if state.get("voice"):
            system += persona.voice_rules(cfg)
        convo = [{"role": "system", "content": system}] + [_clean(m) for m in sanitize_tool_calls(trim_history(state["messages"]))]
        try:
            msg = await llm.chat(role, convo, hub.schemas())
        except NoModelError as e:
            text = f"No AI model is configured: {e}"
            return {"reply": text, "speech": persona.line("no_model", cfg_now()), "pending": [], "messages": [{"role": "assistant", "content": text}]}
        except Exception as e:  # every provider in the chain failed
            text = f"Every AI provider is busy or failing right now ({type(e).__name__}). Try again in a minute."
            return {"reply": text, "speech": persona.line("busy", cfg_now()), "pending": [], "messages": [{"role": "assistant", "content": text}]}

        emit("llm", turn=turn, role=role, model=str(msg.get("_model", "")), provider=str(msg.get("_provider", "")))
        msg = _clean(msg)
        calls = msg.get("tool_calls") or []
        if not calls:
            content = msg.get("content", "") or ""
            return {"reply": content, "speech": bangla.clean_for_speech(content), "pending": [], "messages": [msg]}
        pending = []
        for c in calls:
            args, err = parse_args(c["function"].get("arguments"))
            pending.append({"id": c["id"], "name": c["function"]["name"], "args": args, "error": err})
        return {"messages": [msg], "pending": pending, "rounds": rounds + 1}

    def gate_node(state: State) -> dict:
        turn = state.get("turn", 0)
        emit("node", turn=turn, node="gate")
        session = Session(id=state["session_id"], tainted=state.get("tainted", False))
        decisions = []
        for call in state["pending"]:
            if call["error"]:
                decisions.append({"allow": False, "needs": "none", "tier": -1, "reason": call["error"]})
            else:
                d = policy.check(call["name"], call["args"], session)
                decisions.append({"allow": d.allow, "needs": d.needs.value, "tier": int(d.tier), "reason": d.reason})
            x = decisions[-1]
            emit("tool.call", turn=turn, call_id=call["id"], tool=call["name"], args=call["args"],
                 tier=x["tier"], needs=x["needs"], allow=x["allow"], reason=x["reason"])
        return {"decisions": decisions}

    def approve_node(state: State) -> dict:
        emit("node", turn=state.get("turn", 0), node="approve")
        asks = [
            {"index": i, "tool": c["name"], "args": c["args"], "needs": d["needs"], "reason": d["reason"]}
            for i, (c, d) in enumerate(zip(state["pending"], state["decisions"]))
            if d["allow"] and d["needs"] != Approval.NONE.value
        ]
        approvals = [True] * len(state["pending"])
        if asks:
            answer = interrupt({"type": "approval", "items": asks})
            for a in asks:
                ok = answer.get(str(a["index"]), False) if isinstance(answer, dict) else bool(answer)
                approvals[a["index"]] = bool(ok)
        return {"approvals": approvals}

    async def execute_node(state: State) -> dict:
        turn = state.get("turn", 0)
        emit("node", turn=turn, node="execute")
        session = Session(id=state["session_id"], tainted=state.get("tainted", False))
        results: list[tuple[str, dict, dict]] = []
        failures = state.get("failures", 0)
        for call, d, ok in zip(state["pending"], state["decisions"], state["approvals"]):
            started = time.perf_counter()
            if not d["allow"]:
                res = {"ok": False, "message": f"blocked by policy: {d['reason']}"}
                if call["error"]:
                    failures += 1
            elif not ok:
                res = {"ok": False, "message": "user declined"}
            else:
                res = await hub.call(call["name"], call["args"])
                policy.after_call(call["name"], call["args"], session, ok=bool(res.get("ok")),
                                  approved_by=None if d["needs"] == "none" else d["needs"])
                if str(res.get("message", "")).startswith(("tool error", "no such tool")):
                    failures += 1
            results.append((call["name"], call["args"], res))
            emit("tool.result", turn=turn, call_id=call["id"], tool=call["name"], ok=bool(res.get("ok")),
                 message=str(res.get("message", ""))[:300], ms=int((time.perf_counter() - started) * 1000))

        update: dict[str, Any] = {"tainted": session.tainted, "failures": failures, "pending": []}
        if state.get("mode") == int(Mode.REFLEX):
            text = reflex.reply_for(results)
            cfg = cfg_now()
            speech = persona.addressed(text, cfg) if persona.lang_of(cfg) == "en" \
                else bangla.speech_for(results, persona.address_of(cfg))
            update.update(reply=text, speech=speech,
                          messages=[{"role": "assistant", "content": text}])
        else:
            update["messages"] = [
                {"role": "tool", "tool_call_id": c["id"], "name": c["name"],
                 "content": json.dumps(r, ensure_ascii=False)[:TOOL_RESULT_CHARS]}
                for c, (_, _, r) in zip(state["pending"], results)
            ]
        return update

    # ------------------------------------------------------------ edges
    def after_reflex(state: State) -> str:
        return "gate" if state.get("pending") else "plan"

    def after_plan(state: State) -> str:
        return "gate" if state.get("pending") else END

    def after_execute(state: State) -> str:
        return END if state.get("mode") == int(Mode.REFLEX) else "plan"

    g = StateGraph(State)
    g.add_node("reflex", reflex_node)
    g.add_node("plan", plan_node)
    g.add_node("gate", gate_node)
    g.add_node("approve", approve_node)
    g.add_node("execute", execute_node)
    g.add_edge(START, "reflex")
    g.add_conditional_edges("reflex", after_reflex, ["gate", "plan"])
    g.add_conditional_edges("plan", after_plan, ["gate", END])
    g.add_edge("gate", "approve")
    g.add_edge("approve", "execute")
    g.add_conditional_edges("execute", after_execute, ["plan", END])
    return g.compile(checkpointer=checkpointer or BoundedSaver())


def new_turn(text: str, session_id: str, turn: int = 0, voice: bool = False) -> dict:
    """Input for one user turn. Per-turn counters reset; messages append."""
    return {"messages": [{"role": "user", "content": text}], "session_id": session_id,
            "turn": turn, "reply": "", "speech": "", "voice": voice, "rounds": 0, "failures": 0, "pending": [],
            "tainted": False}          # reading window titles tightens the rest of that request, not every later one
