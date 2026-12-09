from pathlib import Path

import pytest

from brain.contracts import Approval, Session, Tier, ToolSpec
from brain.policy import AuditLog, PolicyEngine

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def engine(tmp_path):
    return PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml", AuditLog(tmp_path / "audit.jsonl"))


def test_read_tool_is_automatic(engine):
    d = engine.check("system_status", {}, Session())
    assert d.allow and d.needs is Approval.NONE and d.tier is Tier.READ


def test_reversible_tool_is_automatic_in_clean_session(engine):
    d = engine.check("lock_pc", {}, Session())
    assert d.allow and d.needs is Approval.NONE


def test_reversible_tool_needs_tap_after_reading_outside_content(engine):
    d = engine.check("open_app", {"name": "chrome"}, Session(tainted=True))
    assert d.allow and d.needs is Approval.TAP


def test_shutdown_needs_tap(engine):
    d = engine.check("shutdown_pc", {"delay_seconds": 30}, Session())
    assert d.allow and d.needs is Approval.TAP and d.tier is Tier.CONSEQUENTIAL


def test_forced_shutdown_escalates_to_fingerprint(engine):
    d = engine.check("shutdown_pc", {"force": True}, Session())
    assert d.allow and d.needs is Approval.FINGERPRINT and d.tier is Tier.HIGH_RISK


def test_high_risk_blocked_when_tainted(engine):
    d = engine.check("shutdown_pc", {"force": True}, Session(tainted=True))
    assert not d.allow


def test_unknown_tool_fails_closed(engine):
    d = engine.check("run_shell", {"cmd": "dir"}, Session())
    assert d.allow and d.needs is Approval.FINGERPRINT and d.tier is Tier.HIGH_RISK
    assert not engine.check("run_shell", {}, Session(tainted=True)).allow


def test_forbidden_tool_always_denied(engine):
    assert not engine.check("export_secrets", {}, Session()).allow


def test_tainting_tool_marks_session(tmp_path):
    eng = PolicyEngine({"read_web": ToolSpec("read_web", Tier.READ, taints=True)},
                       audit=AuditLog(tmp_path / "a.jsonl"))
    s = Session()
    eng.after_call("read_web", {"url": "x"}, s, ok=True)
    assert s.tainted


def test_audit_stores_hash_not_arguments(engine, tmp_path):
    engine.check("open_app", {"name": "very-private-name"}, Session(id="s1"))
    lines = engine.audit.read_all()
    assert lines[-1]["tool"] == "open_app" and lines[-1]["session"] == "s1"
    assert "very-private-name" not in (tmp_path / "audit.jsonl").read_text()


@pytest.mark.parametrize("val", ["yes", "TRUE", "on", "y", "1", 1, 1.0, True])
def test_any_truthy_force_spelling_escalates(engine, val):
    for tool in ("shutdown_pc", "restart_pc"):
        assert engine.effective_tier(tool, {"force": val}) is Tier.HIGH_RISK


@pytest.mark.parametrize("val", [False, "false", "False", "no", 0, "0", "", None])
def test_falsey_force_does_not_escalate(engine, val):
    assert engine.effective_tier("shutdown_pc", {"force": val}) is Tier.CONSEQUENTIAL


def test_window_titles_taint_the_session(engine):
    s = Session()
    engine.after_call("list_windows", {}, s, {"ok": True})
    assert s.tainted
    assert engine.check("remember", {"text": "x"}, s).needs is Approval.TAP
