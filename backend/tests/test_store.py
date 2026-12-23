"""JsonStore tests (the same methods PostgresStore implements)."""
from __future__ import annotations

from backend.store import JsonStore


def test_summary():
    s = JsonStore.load()
    assert s.summary() == {
        "employees": 9, "shifts": 42, "tasks": 273, "incidents": 30,
        "open_incidents": 1, "equipment": 12, "store_rules": 12, "decisions": 10,
    }


def test_lookup_helpers():
    s = JsonStore.load()
    assert s.employee("E09")["name"] == "Hana Seo"
    shift = s.shift_for("2026-06-21", "close")
    assert shift and shift["id"] == "SH-021-CLOSE"
    assert s.shift("nope") is None
    undone = s.undone_tasks("SH-021-CLOSE")
    assert len(undone) == 1 and "Mop kitchen" in undone[0]["label"]
    assert s.rule("refund_limit_krw") == "30000"
    assert s.rule("missing_key", "fallback") == "fallback"
    assert s.open_incidents()[0]["id"] == "INC-25"


def test_decision_crud():
    s = JsonStore.load()
    n = len(s.decisions())
    s.add_decision({
        "id": "DEC-TEST-01", "asked_at": "2026-06-21T21:00:00+09:00", "employee_id": "E09",
        "question": "Refund 5,000 won for an unopened cookie with receipt.", "verdict": "ALLOW",
        "rule_keys": ["refund_limit_krw"], "evidence": {}, "trace_ref": "trace-test",
        "resolved_at": None, "note": None,
    })
    assert len(s.decisions()) == n + 1
    assert s.get_decision("DEC-TEST-01")["verdict"] == "ALLOW"
    updated = s.update_decision("DEC-TEST-01", note="approved", resolved_at="2026-06-21T21:05:00+09:00")
    assert updated["note"] == "approved"
    assert s.update_decision("missing", note="x") is None


def test_find_decisions():
    s = JsonStore.load()
    hits = s.find_decisions("refund", limit=2)
    assert len(hits) == 2
    assert all("refund" in d["question"].lower() for d in hits)
    assert s.find_decisions("delivery", limit=5)
    assert s.find_decisions("", limit=5) == []
