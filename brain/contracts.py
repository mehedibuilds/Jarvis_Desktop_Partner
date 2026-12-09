"""The shared types every part of JARVIS speaks. Keep this file small:
anything that changes often belongs elsewhere."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum, IntEnum


class Role(str, Enum):
    """What kind of thinking a request needs. Code asks for a role; the
    router decides which free provider serves it."""
    FAST = "fast"
    SMART = "smart"
    LONG = "long"
    VISION = "vision"
    PRIVATE = "private"
    CODE = "code"


class Mode(IntEnum):
    """How much compute a request gets (see the design doc)."""
    REFLEX = 0   # exact command, no LLM
    FAST = 1     # 1-2 LLM calls
    CAREFUL = 2  # plan + verify
    DEEP = 3     # background, multi-model


class Tier(IntEnum):
    READ = 0
    REVERSIBLE = 1
    CONSEQUENTIAL = 2
    HIGH_RISK = 3
    FORBIDDEN = 4


class Approval(str, Enum):
    NONE = "none"
    TAP = "tap"                  # one tap on the phone (CLI: y/n)
    FINGERPRINT = "fingerprint"  # biometric on the phone (CLI: type "yes")


@dataclass(frozen=True)
class ArgRule:
    """Raise a tool's tier when one argument matches a pattern."""
    arg: str
    pattern: str
    tier: Tier


@dataclass(frozen=True)
class ToolSpec:
    name: str
    tier: Tier
    taints: bool = False
    escalate: tuple[ArgRule, ...] = ()


@dataclass(frozen=True)
class Decision:
    allow: bool
    needs: Approval
    tier: Tier
    reason: str

    @property
    def needs_approval(self) -> bool:
        return self.allow and self.needs is not Approval.NONE


@dataclass
class Session:
    """One conversation thread. `tainted` flips to True once JARVIS has
    read content it did not write (web pages, files, emails)."""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    channel: str = "cli"
    tainted: bool = False
