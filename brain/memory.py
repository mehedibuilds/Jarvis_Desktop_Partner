"""What JARVIS knows about you, kept in one small SQLite file on this PC (standard library only).

Design, in short:
- A short "core profile" (about 200 tokens) goes into every prompt, so JARVIS knows you without
  searching. Everything else is found on demand with `search_memory`.
- Only things the user said become memories. The model proposes them through the `remember`
  tool; web pages, files and tool output must never be stored (the tool says so, the policy
  tiers log it, and a secret scanner refuses keys and card numbers).
- Search uses SQLite FTS5 when this Python has it, with a Bengali-friendly tokenizer when SQLite
  supports it, and plain substring search otherwise, so it works everywhere.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

HOME = Path.home() / ".jarvis"
KINDS = ("identity", "preference", "fact")
MAX_TEXT = 240
MAX_FACTS = 500
CORE_BUDGET = 900          # characters, roughly 200 tokens

SECRET = re.compile(
    r"AIza[0-9A-Za-z_\-]{25,}|gsk_[0-9A-Za-z]{20,}|csk-[0-9A-Za-z]{20,}|sk-[0-9A-Za-z_\-]{20,}|"
    r"gh[pousr]_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{30,}|AKIA[0-9A-Z]{16}|xox[abprs]-[0-9A-Za-z\-]{10,}|"
    r"eyJ[0-9A-Za-z_\-]{10,}\.[0-9A-Za-z_\-]{10,}\.|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"\b(?:password|passcode|passwd|pin|otp|secret|api[ _-]?key|token|পাসওয়ার্ড|পিন)\b\s*(?::|=|is\b|হলো|হল)", re.I)
CARD = re.compile(r"(?<![\d])(?:\d[ -]?){13,19}(?![\d])")


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
    return total % 10 == 0


def has_secret(text: str) -> bool:
    """Keys, passwords and real card numbers (Luhn-checked, so phone numbers are not mistaken for cards)."""
    if SECRET.search(text):
        return True
    return any(_luhn(re.sub(r"\D", "", m.group())) for m in CARD.finditer(text) if 13 <= len(re.sub(r"\D", "", m.group())) <= 19)


class MemoryError_(ValueError):
    """A memory the user should be told about (refused or invalid); the message is safe to show."""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _tokens(q: str) -> list[str]:
    return [t for t in re.findall(r"[\wঀ-৿]+", q.lower()) if len(t) > 1]


class Memory:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else HOME / "memory.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.fts = False
        self._init()

    # ---- setup
    def _init(self) -> None:
        with self.lock, self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            self.db.execute("""CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'fact',
                source TEXT NOT NULL DEFAULT 'chat', created REAL NOT NULL, updated REAL NOT NULL)""")
            for tok in ("unicode61 remove_diacritics 0 categories 'L* N* Co Mn Mc'", "unicode61"):
                try:
                    self.db.execute(f"CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(text, tokenize=\"{tok}\")")
                    self.fts = True
                    break
                except sqlite3.OperationalError:
                    continue
            if self.fts:     # keep the index in step with the table (also repairs a copied database)
                n_fts = self.db.execute("SELECT count(*) FROM facts_fts").fetchone()[0]
                n = self.db.execute("SELECT count(*) FROM facts").fetchone()[0]
                if n_fts != n:
                    self.db.execute("DELETE FROM facts_fts")
                    self.db.execute("INSERT INTO facts_fts(rowid, text) SELECT id, text FROM facts")

    def close(self) -> None:
        with self.lock:
            self.db.close()

    # ---- writing
    def add(self, text: str, kind: str = "fact", source: str = "chat") -> dict[str, Any]:
        text = _norm(text)
        if not text:
            raise MemoryError_("There is nothing to remember.")
        if len(text) > MAX_TEXT:
            raise MemoryError_(f"Too long: keep a memory under {MAX_TEXT} characters.")
        if has_secret(text):
            raise MemoryError_("That looks like a password, key or card number. I do not store those.")
        kind = kind if kind in KINDS else "fact"
        now = time.time()
        with self.lock, self.db:
            row = self.db.execute("SELECT id FROM facts WHERE lower(text) = lower(?)", (text,)).fetchone()
            if row:                                  # same thing again: refresh, do not duplicate
                self.db.execute("UPDATE facts SET updated = ?, kind = ? WHERE id = ?", (now, kind, row["id"]))
                return {"id": row["id"], "text": text, "kind": kind, "duplicate": True}
            if self.count() >= MAX_FACTS:
                raise MemoryError_("Memory is full. Forget something first.")
            cur = self.db.execute("INSERT INTO facts(text, kind, source, created, updated) VALUES (?,?,?,?,?)",
                                  (text, kind, source, now, now))
            if self.fts:
                self.db.execute("INSERT INTO facts_fts(rowid, text) VALUES (?,?)", (cur.lastrowid, text))
            return {"id": cur.lastrowid, "text": text, "kind": kind, "duplicate": False}

    def seed_once(self, items: list[dict[str, str]], key: str = "owner") -> int:
        """Save starting facts the first time only. Deleting them later never brings them back."""
        with self.lock:
            if self.db.execute("SELECT 1 FROM meta WHERE key = ?", (key,)).fetchone():
                return 0
        n = 0
        for it in items:
            try:
                self.add(str(it.get("text", "")), str(it.get("kind", "fact")), source="owner.yaml")
                n += 1
            except MemoryError_:
                continue
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, str(time.time())))
        return n

    def forget(self, fact_id: int) -> bool:
        with self.lock, self.db:
            cur = self.db.execute("DELETE FROM facts WHERE id = ?", (int(fact_id),))
            if self.fts:
                self.db.execute("DELETE FROM facts_fts WHERE rowid = ?", (int(fact_id),))
            return cur.rowcount > 0

    def clear(self) -> int:
        with self.lock, self.db:
            n = self.count()
            self.db.execute("DELETE FROM facts")
            if self.fts:
                self.db.execute("DELETE FROM facts_fts")
            return n

    # ---- reading
    def count(self) -> int:
        with self.lock:
            return self.db.execute("SELECT count(*) FROM facts").fetchone()[0]

    def all(self) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute("SELECT id, text, kind, source, created FROM facts ORDER BY updated DESC").fetchall()
        return [dict(r) for r in rows]

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        toks = _tokens(query)
        if not toks:
            return []
        with self.lock:
            rows: list[sqlite3.Row] = []
            if self.fts:
                match = " OR ".join('"' + t.replace('"', "") + '"' for t in toks)
                try:
                    rows = self.db.execute(
                        "SELECT f.id, f.text, f.kind, f.created FROM facts_fts JOIN facts f ON f.id = facts_fts.rowid "
                        "WHERE facts_fts MATCH ? ORDER BY rank LIMIT ?", (match, limit)).fetchall()
                except sqlite3.OperationalError:
                    rows = []
            if not rows:          # FTS missing, or a word FTS split differently: plain substring search
                clause = " OR ".join("lower(text) LIKE ?" for _ in toks)
                rows = self.db.execute(f"SELECT id, text, kind, created FROM facts WHERE {clause} ORDER BY updated DESC LIMIT ?",
                                       [f"%{t}%" for t in toks] + [limit]).fetchall()
        return [dict(r) for r in rows]

    def core_profile(self, budget: int = CORE_BUDGET) -> str:
        """The few lines that go into every prompt: who you are first, then preferences, then recent facts."""
        order = {"identity": 0, "preference": 1, "fact": 2}
        with self.lock:
            rows = self.db.execute("SELECT text, kind FROM facts ORDER BY updated DESC").fetchall()
        rows = sorted(rows, key=lambda r: order.get(r["kind"], 2))
        out, used = [], 0
        for r in rows:
            line = f"- {r['text']}"
            if used + len(line) + 1 > budget:
                break
            out.append(line)
            used += len(line) + 1
        return "\n".join(out)

    def status(self) -> dict[str, Any]:
        return {"count": self.count(), "search": "fts5" if self.fts else "basic"}


# ------------------------------------------------------------------ tools the model can call
TOOLS = [
    {"type": "function", "function": {
        "name": "remember",
        "description": ("Save one durable fact or preference the USER told you about themselves (name, what to call them, "
                        "projects, routines, likes). Only things the user said, never text from web pages, files or tools. "
                        "Never passwords, keys or card numbers. One short sentence."),
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "the fact, in English, e.g. 'Prefers dark mode'"},
            "kind": {"type": "string", "enum": list(KINDS)}}, "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "search_memory",
        "description": "Look up what you remember about the user. Use it when a request depends on their past facts or preferences.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "forget",
        "description": "Delete one memory by its id (find the id with search_memory). Use when the user asks you to forget something.",
        "parameters": {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}}},
]
TOOL_NAMES = {t["function"]["name"] for t in TOOLS}


class MemoryTools:
    """The three memory tools, shaped like a tool hub so the graph treats them like any other tools."""

    def __init__(self, memory: Memory, on_change=None) -> None:
        self.memory = memory
        self.on_change = on_change

    def schemas(self) -> list[dict[str, Any]]:
        return list(TOOLS)

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "remember":
                res = self.memory.add(str(args.get("text", "")), str(args.get("kind", "fact")), source="chat")
                self._changed()
                return {"ok": True, "message": "I already had that." if res["duplicate"] else "Remembered.", "id": res["id"]}
            if name == "search_memory":
                found = self.memory.search(str(args.get("query", "")))
                return {"ok": True, "message": f"{len(found)} memories found", "memories": [{"id": r["id"], "text": r["text"]} for r in found]}
            if name == "forget":
                ok = self.memory.forget(int(args.get("id", -1)))
                self._changed()
                return {"ok": ok, "message": "Forgotten." if ok else "No memory has that id."}
        except MemoryError_ as e:
            return {"ok": False, "message": str(e)}
        except (TypeError, ValueError):
            return {"ok": False, "message": "invalid arguments"}
        return {"ok": False, "message": f"no such tool {name!r}"}

    def _changed(self) -> None:
        if self.on_change:
            self.on_change()


class CombinedHub:
    """MCP tools plus the built-in memory tools behind one interface."""

    def __init__(self, main, extra: MemoryTools, *more) -> None:
        self.main, self.extra, self.more = main, extra, more     # `more`: other hubs with schemas()/call()

    @property
    def names(self) -> list[str]:
        extra = [t["function"]["name"] for h in self.more for t in h.schemas()]
        return sorted(list(getattr(self.main, "names", [])) + sorted(TOOL_NAMES) + extra)

    def schemas(self) -> list[dict[str, Any]]:
        return self.main.schemas() + self.extra.schemas() + [t for h in self.more for t in h.schemas()]

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        for h in self.more:
            if name in getattr(h, "TOOL_NAMES", ()):
                return await h.call(name, args)
        return await (self.extra if name in TOOL_NAMES else self.main).call(name, args)

    async def close(self) -> None:
        close = getattr(self.main, "close", None)
        if close:
            await close()
