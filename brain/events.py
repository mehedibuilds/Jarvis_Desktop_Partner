"""Typed event stream: the one thing every front end (desktop app, phone,
terminal, voice) listens to. The graph and the server publish; nothing here
knows about WebSockets.

Every event is {"id", "ts", "type", "data"}. Ids count up, so a client that
dropped off can ask for everything after its last id and get the gap filled.

Types (data fields):
  hello            version, session_id, roles, tools, dry_run, voice
  turn.start       turn, text
  mode             turn, mode            reflex | fast | careful
  node             turn, node            reflex | plan | gate | approve | execute
  llm              turn, role, model
  tool.call        turn, call_id, tool, args, tier, needs, allow, reason
  approval.request approval_id, turn, items[], expires_at
  approval.resolved approval_id, outcome approved | denied | expired
  tool.result      turn, call_id, tool, ok, message, ms
  reply            turn, text
  turn.end         turn
  voice.state      enabled, state, available
  stats            cpu, ram, ram_used_gb, ram_total_gb      (not replayed)
  error            message
"""
from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Any, Callable

Emit = Callable[..., None]


def noop_emit(type: str, **data: Any) -> None:  # noqa: A002
    return None


QUEUE_MAX = 2000


class EventBus:
    def __init__(self, ring: int = 500) -> None:
        self._seq = 0
        self._ring: deque[dict] = deque(maxlen=ring)
        self._subs: set[asyncio.Queue] = set()

    @property
    def last_id(self) -> int:
        return self._seq

    @property
    def subscribers(self) -> int:
        return len(self._subs)

    def publish(self, type: str, replay: bool = True, **data: Any) -> dict:  # noqa: A002
        self._seq += 1
        event = {"id": self._seq, "ts": round(time.time(), 3), "type": type, "data": data}
        if replay:
            self._ring.append(event)
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:          # a client that stopped reading must not grow memory without end
                self._subs.discard(q)
                q.dropped = True               # type: ignore[attr-defined]
        return event

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_MAX)
        q.dropped = False                      # type: ignore[attr-defined]
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def since(self, last_id: int) -> list[dict]:
        """Events after last_id still in the ring (oldest first)."""
        return [e for e in self._ring if e["id"] > last_id]
