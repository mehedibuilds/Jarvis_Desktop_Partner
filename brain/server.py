"""Local console server: lets the desktop app (and later the phone relay) watch
and drive the brain over one WebSocket.

Security, in order of what stops what:
  * binds to 127.0.0.1 only (see brain/serve.py)
  * a browser page on another site cannot connect: its Origin is checked
  * any other local program needs the token (a file only you can read)
  * the token is sent in the first message, not in the URL, so it stays out of logs
  * approvals expire, belong to one request id, and a high-risk one also needs
    the exact word "yes" typed by the person
  * Settings (keys, models, sign-in) work only for the local token. A relay for the
    phone gets its own token with scope "remote", which cannot touch Settings.
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import time
import uuid
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from langgraph.types import Command
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from brain import persona
from brain import version as app_version
from brain.events import EventBus
from brain.graph import new_turn

DEFAULT_ORIGINS = frozenset({
    "tauri://localhost", "http://tauri.localhost", "https://tauri.localhost",
    "http://localhost:1420", "http://127.0.0.1:1420",     # Vite dev server
    "http://127.0.0.1:8765", "http://localhost:8765",     # the app window: the brain serves the UI itself
})
AUTH_TIMEOUT = 5.0


TURN_TIMEOUT = 300      # seconds for one request, approvals included


_bg: set = set()


def _same(a: str, b: str) -> bool:
    """Constant-time token check that also copes with non-ASCII input (compare_digest raises on it)."""
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


class TurnRunner:
    """Runs one user turn at a time and turns graph interrupts into approval events."""

    def __init__(self, graph, bus: EventBus, session_id: str, approval_timeout: float = 120.0) -> None:
        self.graph, self.bus, self.session_id = graph, bus, session_id
        self.approval_timeout = approval_timeout
        self.turn = 0
        self.style = lambda: dict(persona.DEFAULTS)     # spoken language and honorific; create_app swaps in the live settings
        self.speaker = None          # set by create_app: (text, turn) -> None, starts speaking in the background
        self.task: asyncio.Task | None = None
        self._pending: dict[str, Any] | None = None

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def start(self, text: str, voice: bool = False) -> bool:
        if self.busy:
            return False
        self.turn += 1
        self.task = asyncio.create_task(self._run(text, self.turn, voice))
        return True

    async def _run(self, text: str, turn: int, voice: bool = False) -> None:
        cfg = {"configurable": {"thread_id": self.session_id}}
        self.bus.publish("turn.start", turn=turn, text=text)
        try:
            async with asyncio.timeout(TURN_TIMEOUT):          # a bad provider day must not hold "busy" for minutes
                out = await self.graph.ainvoke(new_turn(text, self.session_id, turn, voice), cfg)
                while "__interrupt__" in out:
                    request = out["__interrupt__"][0].value
                    answers = await self._ask(turn, request["items"], voice)
                    out = await self.graph.ainvoke(Command(resume=answers), cfg)
            self.bus.publish("reply", turn=turn, text=out.get("reply", ""))
            if voice and self.speaker:
                self.speaker(out.get("speech") or out.get("reply", ""), turn)
        except Exception as e:  # keep the server alive whatever the graph does
            self.bus.publish("error", message=f"{type(e).__name__}: {e}")
        finally:
            self._pending = None
            await self._prune(cfg["configurable"]["thread_id"])
            self.bus.publish("turn.end", turn=turn)

    async def _prune(self, thread_id: str) -> None:
        """Keep only the newest saved state of this chat; older ones are never read and would grow all day."""
        keep = getattr(getattr(self.graph, "checkpointer", None), "keep_latest", None)
        if keep:
            try:
                keep(thread_id)
            except Exception:  # noqa: BLE001  (housekeeping must never break a turn)
                pass

    async def _ask(self, turn: int, items: list[dict], voice: bool = False) -> dict[str, bool]:
        aid = uuid.uuid4().hex[:10]
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending = {"id": aid, "future": fut, "items": items}
        self.bus.publish("approval.request", approval_id=aid, turn=turn, items=items,
                         expires_at=round(time.time() + self.approval_timeout, 3))
        if voice and self.speaker:       # tell the person; the answer itself is still a click
            high = any(it["needs"] == "fingerprint" for it in items)
            self.speaker(persona.line("approval_high" if high else "approval", self.style()), turn)
        try:
            answers = await asyncio.wait_for(fut, self.approval_timeout)
        except asyncio.TimeoutError:
            self.bus.publish("approval.resolved", approval_id=aid, outcome="expired")
            # explicit denials: an empty resume value is ignored by LangGraph and would re-ask forever
            return {str(it["index"]): False for it in items}
        finally:
            self._pending = None
        outcome = "approved" if any(answers.values()) else "denied"
        self.bus.publish("approval.resolved", approval_id=aid, outcome=outcome)
        return answers

    def answer(self, approval_id: str, answers: dict[str, bool], confirm: str | None) -> str | None:
        """Returns an error message, or None if the answer was accepted."""
        p = self._pending
        if not p or p["id"] != approval_id or p["future"].done():
            return "that approval is no longer open"
        final: dict[str, bool] = {}
        for it in p["items"]:
            key = str(it["index"])
            ok = bool(answers.get(key, False))
            if ok and it["needs"] == "fingerprint" and (confirm or "").strip().lower() != "yes":
                ok = False   # high-risk: a bare tap is not enough
            final[key] = ok
        p["future"].set_result(final)
        return None


SETTINGS_MESSAGES = {"settings.get", "settings.add_key", "settings.remove_key", "settings.set_model",
                     "settings.test", "settings.list_models", "account.status", "account.signin",
                     "settings.set_voice", "settings.test_voice", "app.update",
                     "settings.set_sara", "settings.clear_sara", "settings.test_sara",
                     "memory.list", "memory.add", "memory.delete", "memory.clear"}


def create_app(graph, bus: EventBus, token: str, *, hello: dict | None = None,
               allowed_origins: frozenset[str] = DEFAULT_ORIGINS, approval_timeout: float = 120.0,
               stats_interval: float = 2.0, settings=None, relay_token: str | None = None,
               voice_service=None, static_dir=None, on_update=None, memory=None, on_quit=None, sara=None) -> Starlette:
    session_id = uuid.uuid4().hex[:12]
    runner = TurnRunner(graph, bus, session_id, approval_timeout)
    from brain.voice.session import VoiceSession
    voice = {"enabled": False, "state": "off", "available": bool(voice_service and voice_service.status()["ready"])}
    vs = VoiceSession(voice_service, bus, runner) if voice_service else None
    if vs:
        runner.speaker = vs.speak_bg
    if settings is not None:
        runner.style = settings.vault.voice
    info = {"version": app_version.current(), "session_id": session_id, **(hello or {})}

    def emit_voice() -> None:
        if vs:
            voice["available"] = bool(voice_service.status()["ready"])
            vs.enabled = voice["enabled"]
            vs.muted = not voice["enabled"] and vs.muted
            if voice["enabled"] and vs.current not in ("off", ""):
                voice["state"] = vs.current          # a settings change must not make a speaking JARVIS look idle
        bus.publish("voice.state", **voice)

    async def stats_loop() -> None:
        import psutil
        psutil.cpu_percent(None)
        while True:
            await asyncio.sleep(stats_interval)
            if bus.subscribers:     # nobody watching -> no work
                from brain import sysinfo
                try:       # nvidia-smi can take a moment: never on the event loop
                    data = await asyncio.to_thread(sysinfo.vitals)
                except Exception:  # noqa: BLE001  (a missing counter must not stop the stats)
                    continue
                bus.publish("stats", replay=False, **data)

    @asynccontextmanager
    async def lifespan(_: Starlette):
        task = asyncio.create_task(stats_loop())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def health(_) -> JSONResponse:
        # enough for the launcher to tell whether the brain already running is the one it wants
        return JSONResponse({"ok": True, "app": "jarvis", "version": info["version"],
                             "dry_run": bool(info.get("dry_run")), "root": str(app_version.ROOT)})

    async def quit_(request) -> JSONResponse:
        """The launcher of a newer copy, or of the other mode (live / dry run), asks this brain to make room."""
        if not on_quit or not _same(request.headers.get("x-jarvis-token", ""), token):
            return JSONResponse({"ok": False}, status_code=403)
        asyncio.get_running_loop().call_later(0.3, on_quit)
        return JSONResponse({"ok": True})

    async def direct(ws: WebSocket, type_: str, data: dict) -> None:
        """Answer only the window that asked (settings data never goes on the shared bus)."""
        try:
            await ws.send_json({"id": 0, "ts": round(time.time(), 3), "type": type_, "data": data})
        except Exception:
            pass

    async def handle_memory(kind: str, msg: dict, ws: WebSocket) -> None:
        from brain.memory import MemoryError_
        if memory is None:
            await direct(ws, "settings.error", {"message": "memory is not available"})
            return
        try:
            if kind == "memory.add":
                memory.add(str(msg.get("text", "")), str(msg.get("kind", "fact")), source="settings")
                if settings and settings.audit:
                    settings.audit.write("settings", action="memory_added")
            elif kind == "memory.delete":
                memory.forget(int(msg.get("id", -1)))
                if settings and settings.audit:
                    settings.audit.write("settings", action="memory_deleted")
            elif kind == "memory.clear":
                n = memory.clear()
                if settings and settings.audit:
                    settings.audit.write("settings", action="memory_cleared", count=n)
        except MemoryError_ as e:
            await direct(ws, "settings.error", {"message": str(e)})
        except (TypeError, ValueError):
            await direct(ws, "settings.error", {"message": "invalid request"})
        await direct(ws, "memory.state", {"items": memory.all(), **memory.status()})

    async def handle_settings(kind: str, msg: dict, ws: WebSocket) -> None:
        from brain.vault import VaultError
        svc = settings
        try:
            if kind == "settings.get":
                await direct(ws, "settings.state", svc.snapshot())
            elif kind == "settings.add_key":
                provider = str(msg.get("provider", ""))
                svc.add_key(provider, str(msg.get("key", "")), str(msg.get("label", "")))
                bus.publish("providers", **svc.overview())
                await direct(ws, "settings.state", svc.snapshot())      # the key shows up at once
                try:
                    if await svc.autofill_models(provider):               # then the models, if it can
                        bus.publish("providers", **svc.overview())
                except Exception:
                    pass
                await direct(ws, "settings.state", svc.snapshot())
            elif kind == "settings.remove_key":
                svc.remove_key(str(msg.get("provider", "")), str(msg.get("id", "")))
                bus.publish("providers", **svc.overview())
                await direct(ws, "settings.state", svc.snapshot())
            elif kind == "settings.set_model":
                svc.set_model(str(msg.get("name", "")), str(msg.get("value", "")))
                bus.publish("providers", **svc.overview())
                await direct(ws, "settings.state", svc.snapshot())
            elif kind == "settings.test":
                await direct(ws, "settings.test_result", await svc.test_key(str(msg.get("provider", "")), str(msg.get("id", ""))))
            elif kind == "settings.list_models":
                await direct(ws, "settings.models", await svc.list_models(str(msg.get("provider", ""))))
            elif kind == "settings.set_voice":
                svc.vault.set_voice(str(msg.get("key", "")), msg.get("value"))
                emit_voice()
                await direct(ws, "settings.state", svc.snapshot())
            elif kind == "settings.set_sara":
                svc.vault.set_sara(str(msg.get("url", "")), str(msg.get("token", "")))
                if svc.audit:
                    svc.audit.write("settings", action="sara_set")
                await direct(ws, "settings.state", svc.snapshot())
            elif kind == "settings.clear_sara":
                svc.vault.clear_sara()
                if svc.audit:
                    svc.audit.write("settings", action="sara_cleared")
                await direct(ws, "settings.state", svc.snapshot())
            elif kind == "settings.test_sara":
                res = await sara.check() if sara else {"ok": False, "message": "Sara is not available."}
                await direct(ws, "settings.notice", {"message": res["message"]})
            elif kind.startswith("memory."):
                await handle_memory(kind, msg, ws)
            elif kind == "settings.test_voice":
                await direct(ws, "settings.voice_test", await vs.test() if vs else {"ok": False, "message": "voice is not set up"})
            elif kind == "app.update":
                from brain import updater
                try:
                    raw = base64.b64decode(str(msg.get("data", "")), validate=True)
                except ValueError:
                    raise VaultError("the update file could not be read") from None
                await direct(ws, "settings.notice", {"message": "Checking the update…"})
                try:
                    done = await asyncio.to_thread(updater.apply, raw)
                except updater.UpdateError as e:
                    raise VaultError(str(e)) from None
                if svc.audit:
                    svc.audit.write("settings", action="app_updated", to=done["to"], frm=done["from"])
                await direct(ws, "settings.notice", {"message": f"Updated from {done['from']} to {done['to']}. Restarting…"})
                if on_update:
                    asyncio.get_running_loop().call_later(1.0, on_update)
            elif kind == "account.status":
                await direct(ws, "account.status", {"accounts": await svc.accounts()})
            elif kind == "account.signin":
                await direct(ws, "settings.notice", svc.sign_in(str(msg.get("name", ""))))
        except VaultError as e:
            await direct(ws, "settings.error", {"message": str(e)})
        except Exception as e:   # never let a settings bug drop the socket
            await direct(ws, "settings.error", {"message": f"{type(e).__name__}: {e}"})

    async def handle(msg: dict, ws: WebSocket, scope: str = "local") -> None:
        kind = msg.get("type")
        if kind in SETTINGS_MESSAGES:
            if scope != "local" or settings is None:
                await direct(ws, "settings.error", {"message": "Settings can only be changed from the app on this PC."})
                return
            # slow ones (network, subprocess) must not block the socket's receive loop
            task = asyncio.create_task(handle_settings(kind, msg, ws))
            _bg.add(task)                                  # keep a reference so it is not collected mid-flight
            task.add_done_callback(_bg.discard)
            return
        if kind == "say":
            text = str(msg.get("text", "")).strip()[:2000]
            if not text:
                return
            if not runner.start(text):
                bus.publish("error", message="JARVIS is still working on the last request. Ask again when it finishes.")
        elif kind == "approve":
            answers = msg.get("answers")
            confirm = msg.get("confirm")
            if scope != "local":
                # a relay (phone) connection can refuse an action but never allow one: allowing needs this PC's screen
                answers = {k: False for k in answers} if isinstance(answers, dict) else {}
                confirm = None
            err = runner.answer(str(msg.get("approval_id", "")), answers if isinstance(answers, dict) else {},
                                confirm if isinstance(confirm, str) else None)
            if err:
                bus.publish("error", message=err)
        elif kind == "voice":
            was = voice["enabled"]
            voice["enabled"] = bool(msg.get("enabled"))
            if vs and voice["enabled"]:
                vs.muted = False
            voice["state"] = "idle" if voice["enabled"] else "off"
            if vs and not voice["enabled"]:
                vs.muted = True
                vs.cancel_speaking()
                bus.publish("voice.stop", replay=False)
            emit_voice()
            if vs and voice["enabled"] and not was and voice["available"]:
                if runner.style().get("greeting", True):
                    vs.speak_bg(persona.greeting(runner.style()))
                vs.prewarm()
        elif kind == "voice.audio":
            if vs is None:
                bus.publish("voice.error", message="voice is not set up on this brain")
                return
            try:
                wav = base64.b64decode(str(msg.get("audio", "")), validate=True)
            except ValueError:
                return
            ptt = bool(msg.get("ptt"))
            # while waiting for the name, a chat in the room landing mid-turn is not worth a warning
            if not vs.hear(wav, ptt=ptt) and (ptt or not runner.style().get("wake", True) or vs.is_awake()):
                bus.publish("voice.error", message="still handling the last thing you said")
        elif kind == "voice.interrupt":
            if vs:
                vs.interrupt()
        elif kind == "ping":
            await ws.send_json({"type": "pong"})

    async def ws_endpoint(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        if origin is not None and origin not in allowed_origins:
            await ws.close(code=4403)
            return
        await ws.accept()
        try:
            first = json.loads(await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT))
        except (asyncio.TimeoutError, ValueError, WebSocketDisconnect):
            await ws.close(code=4401)
            return
        if not isinstance(first, dict):
            await ws.close(code=4401)
            return
        presented = str(first.get("token", ""))
        if first.get("type") != "auth":
            await ws.close(code=4401)
            return
        if _same(presented, token):
            scope = "local"
        elif relay_token and _same(presented, relay_token):
            scope = "remote"
        else:
            await ws.close(code=4401)
            return

        queue = bus.subscribe()
        try:
            await ws.send_json({"id": 0, "ts": round(time.time(), 3), "type": "hello",
                                "data": {**info, **(settings.overview() if settings else {}), "scope": scope,
                                         "voice": dict(voice), "busy": runner.busy, "last_id": bus.last_id}})
            last = first.get("last_id")
            if isinstance(last, int):
                for e in bus.since(last):
                    await ws.send_json(e)
            else:
                queue_start = bus.last_id
                for e in bus.since(max(0, queue_start - 60)):
                    await ws.send_json(e)

            async def pump() -> None:
                while True:
                    try:
                        ev = await asyncio.wait_for(queue.get(), timeout=5)
                    except asyncio.TimeoutError:
                        if getattr(queue, "dropped", False):      # this client fell too far behind: let it reconnect
                            await ws.close(code=1013)
                            return
                        continue
                    await ws.send_json(ev)

            sender = asyncio.create_task(pump())
            try:
                while True:
                    raw = await ws.receive_text()
                    try:
                        msg = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(msg, dict):
                        try:
                            await handle(msg, ws, scope)
                        except WebSocketDisconnect:
                            raise
                        except Exception as e:  # noqa: BLE001  (one bad message must not drop the connection)
                            bus.publish("error", message=f"could not handle that message ({type(e).__name__})")
            finally:
                sender.cancel()
        except WebSocketDisconnect:
            pass
        finally:
            bus.unsubscribe(queue)

    routes: list = [Route("/health", health), Route("/quit", quit_, methods=["POST"]), WebSocketRoute("/ws", ws_endpoint)]
    if static_dir and Path(static_dir, "index.html").exists():     # last, so it never shadows /health or /ws
        routes.append(Mount("/", StaticFiles(directory=str(static_dir), html=True)))
    return Starlette(routes=routes, lifespan=lifespan)
