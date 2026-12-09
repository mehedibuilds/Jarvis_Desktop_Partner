"""The policy engine. The LLM proposes a tool call; this code decides.
No model is ever asked whether something is safe.

Rules, in order:
  1. Forbidden tools are always denied.
  2. Unknown tools are treated as tier 3 (fail closed).
  3. Argument rules may raise the tier (never lower it).
  4. Tier sets the approval needed; a tainted session tightens it.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from brain.contracts import Approval, ArgRule, Decision, Session, Tier, ToolSpec
from brain.policy.audit import AuditLog, args_hash


class PolicyEngine:
    def __init__(
        self,
        specs: dict[str, ToolSpec],
        forbidden: set[str] | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        self.specs = specs
        self.forbidden = forbidden or set()
        self.audit = audit or AuditLog()

    @classmethod
    def from_yaml(cls, path: str | Path, audit: AuditLog | None = None) -> "PolicyEngine":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        specs: dict[str, ToolSpec] = {}
        for name, cfg in (data.get("tools") or {}).items():
            rules = tuple(
                ArgRule(arg=r["arg"], pattern=r["pattern"], tier=Tier(r["tier"]))
                for r in cfg.get("escalate", [])
            )
            specs[name] = ToolSpec(
                name=name,
                tier=Tier(cfg["tier"]),
                taints=bool(cfg.get("taints", False)),
                escalate=rules,
            )
        return cls(specs, set(data.get("forbidden") or []), audit)

    # ------------------------------------------------------------------ #
    def spec(self, tool: str) -> ToolSpec:
        return self.specs.get(tool) or ToolSpec(name=tool, tier=Tier.HIGH_RISK)

    def effective_tier(self, tool: str, args: dict[str, Any]) -> Tier:
        if tool in self.forbidden:
            return Tier.FORBIDDEN
        spec = self.spec(tool)
        tier = spec.tier
        for rule in spec.escalate:
            if rule.arg in args and re.search(rule.pattern, str(args[rule.arg])):
                tier = max(tier, rule.tier)
        return tier

    def check(self, tool: str, args: dict[str, Any], session: Session) -> Decision:
        tier = self.effective_tier(tool, args)
        decision = self._decide(tool, tier, session)
        self.audit.write(
            "decision",
            session=session.id,
            tool=tool,
            args=args_hash(args),
            tier=int(tier),
            tainted=session.tainted,
            allow=decision.allow,
            needs=decision.needs.value,
            reason=decision.reason,
        )
        return decision

    def _decide(self, tool: str, tier: Tier, session: Session) -> Decision:
        known = tool in self.specs or tool in self.forbidden
        tainted = session.tainted
        note = " (session has read outside content)" if tainted else ""

        if tier is Tier.FORBIDDEN:
            return Decision(False, Approval.NONE, tier, "forbidden tool")
        if tier is Tier.HIGH_RISK:
            if tainted:
                return Decision(False, Approval.NONE, tier,
                                "high-risk action blocked after reading outside content; ask again in a fresh session")
            why = "high-risk action" if known else "unknown tool, treated as high-risk"
            return Decision(True, Approval.FINGERPRINT, tier, why)
        if tier is Tier.CONSEQUENTIAL:
            return Decision(True, Approval.TAP, tier, "consequential action" + note)
        if tier is Tier.REVERSIBLE and tainted:
            return Decision(True, Approval.TAP, tier, "reversible action" + note)
        return Decision(True, Approval.NONE, tier, "auto")

    # ------------------------------------------------------------------ #
    def after_call(self, tool: str, args: dict[str, Any], session: Session,
                   ok: bool, approved_by: str | None = None) -> None:
        """Record the result and taint the session if the tool read outside content."""
        if self.spec(tool).taints:
            session.tainted = True
        self.audit.write(
            "result",
            session=session.id,
            tool=tool,
            args=args_hash(args),
            ok=ok,
            approved_by=approved_by,
            tainted_after=session.tainted,
        )
