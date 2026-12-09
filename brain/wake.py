"""Wake by name: JARVIS answers only when it is called ("Jarvis, open Chrome", "open Chrome, Jarvis", "জার্ভিস").

The check runs on the transcript, so it works in Bangla and English with no extra download and no
extra service. Speech recognition spells the name many ways (জার্ভিস, জারভিস, Jarvis, Jarves...), so
several spellings are accepted, plus a close-match test that still rejects names like "Travis".
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_WORD = re.compile(r"[\wঀ-৿]+")
_DROP = re.compile("[্‌‍]")          # hasanta and joiners: জার্ভিস == জারভিস
_BASE = ("jarvis", "জারভিস", "জারভিজ", "যারভিস", "জারবিস", "জারভিশ", "জার্ভিস")
_SPELLED = {"জেএআরভিআইএস", "জেএআরবিআইএস"}
_VARIANTS = {"jarvis", "jarvish", "jarviss", "jarves", "jervis", "gervis", "jarbis", "jarwis", "jarvice",
             "charvis", "jarvus", "jarvas", "জারভিস", "জারভিজ", "যারভিস", "জারবিস", "জারভিশ", "জারভিছ",
             "জারভিচ", "জারভাস", "জার্ভিস", "জারবিজ", "যারবিস", "জারভিসি", "জারভিসকে", "জারভিসের"} | _SPELLED
_LEAD = {"hey", "hi", "hello", "ok", "okay", "oi", "ohe", "ওহে", "হে", "এই", "ও", "ওই", "হেই", "হ্যালো", "হাই"}
MAX_PAIR = 9
_RUN = 5          # J.A.R.V.I.S spelled out: this many one- or two-letter pieces in a row become one word


def _norm(word: str) -> str:
    return _DROP.sub("", word.lower())


_NORM_VARIANTS = {_norm(v) for v in _VARIANTS}


def _is_name(token: str, fuzzy: bool = True) -> bool:
    t = _norm(token)
    if t in _VARIANTS or t in _NORM_VARIANTS:
        return True
    if not fuzzy:
        return False
    for base in _BASE:
        b = _norm(base)
        if t[:1] == b[:1] and len(t) >= 4 and SequenceMatcher(None, t, b).ratio() >= 0.85:
            return True
    return False


def _squash(text: str) -> str:
    """J.A.R.V.I.S, J A R V I S, জে এ আর ভি আই এস -> one word, so a spelled-out name still counts."""
    pieces = list(_WORD.finditer(text))
    out: list[tuple[int, int, str]] = []
    i = 0
    while i < len(pieces):
        j = i
        while j < len(pieces) and len(pieces[j].group()) <= 2 and \
                (j == i or not text[pieces[j - 1].end():pieces[j].start()].strip(" .\t-")):
            j += 1
        if j - i >= _RUN:
            out.append((pieces[i].start(), pieces[j - 1].end(), "".join(p.group() for p in pieces[i:j])))
            i = j
        else:
            i += 1
    for a, b, word in reversed(out):
        text = text[:a] + word + text[b:]
    return text


def find_name(text: str) -> tuple[bool, str]:
    """(was JARVIS called, the request with the name removed)."""
    original = text
    text = _squash(text)
    words = list(_WORD.finditer(text))
    hit: tuple[int, int] | None = None                 # word index range [a, b)
    for i, w in enumerate(words):
        if _is_name(w.group()):
            hit = (i, i + 1)
            break
        if i + 1 < len(words) and len(w.group()) + len(words[i + 1].group()) <= MAX_PAIR \
                and _is_name(w.group() + words[i + 1].group(), fuzzy=False):
            hit = (i, i + 2)
            break
    if hit is None:
        return False, original.strip()
    a, b = hit
    if a > 0 and _norm(words[a - 1].group()) in {_norm(x) for x in _LEAD}:
        a -= 1
    rest = text[:words[a].start()] + " " + text[words[b - 1].end():]
    rest = re.sub(r"^[\s,।.!?:;\-–]+|[\s,।.!?:;\-–]+$", "", re.sub(r"\s+", " ", rest))
    return True, rest
