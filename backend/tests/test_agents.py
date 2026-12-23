"""Agent + orchestrator tests against the deterministic FakeMeko double."""
from __future__ import annotations

import base64
import json

import pytest

from backend.meko_fake import FakeMeko
from backend.shiftbook import Shiftbook
from backend.store import JsonStore


@pytest.fixture()
def env():
    meko = FakeMeko()
    store = JsonStore.load()
    return Shiftbook(meko, store), meko, store


# --------------------------------------------------------------------------
# Recall
# --------------------------------------------------------------------------
def test_recall_answers_with_citations(env):
    sb, meko, store = env
    conv = sb.conversation("recall", "test recall", "recall-1")
    card = sb.recall.ask("The walk-in chiller is beeping three times. What should I do?", "E09", conv)
    assert card["route"] == "recall"
    assert card["citations"], "Recall must cite at least one source"
    assert card["band"] in ("High", "Mid")
    refs = {(c["source"], c["ref"]) for c in card["citations"]}
    assert any(r[1] in ("M01", "equipment_chiller_manual.md") for r in refs)
    assert card["sensitive"] is False
    # context_search was actually called with the agent id
    assert any(name == "context_search" and args["agent_id"] == "recall" for name, args in meko.calls)


def test_recall_says_when_it_does_not_know(env):
    sb, meko, store = env
    conv = sb.conversation("recall", "test recall", "recall-2")
    card = sb.recall.ask("qwerty zxcvbn plmokn", "E09", conv)
    assert card["citations"] == []
    assert card["band"] == "Low"
    assert "don't have store context" in card["answer"]
    assert "no_matching_context" in card["missing"]


def test_recall_flags_sensitive_questions(env):
    sb, meko, store = env
    conv = sb.conversation("recall", "test recall", "recall-3")
    card = sb.recall.ask("A customer wants a refund for an opened cake box. Can I approve it?", "E09", conv)
    assert card["sensitive"] is True and card["needs_auditor"] is True


def test_orchestrator_routes_sensitive_to_auditor(env):
    sb, meko, store = env
    out = sb.ask("A customer wants a refund for an opened cake box. Can I approve it?", "E09")
    assert out["route"] == "auditor"
    assert out["decision_card"]["verdict"] == "MANAGER_APPROVAL"
    assert len(out["explanation"]) == 6


def test_orchestrator_routes_everyday_to_recall(env):
    sb, meko, store = env
    out = sb.ask("Does the hazelnut latte contain tree nuts?", "E09")
    assert out["route"] == "recall"
    assert out["answer_card"]["citations"]


# --------------------------------------------------------------------------
# Auditor
# --------------------------------------------------------------------------
def test_auditor_decision_card_complete(env):
    sb, meko, store = env
    conv = sb.conversation("auditor", "test audit", "audit-1")
    before = len(store.decisions())
    card = sb.auditor.handle("A customer asks for a refund of 45,000 won with a receipt. Can I process it?", "E09", conv)

    assert card["verdict"] == "MANAGER_APPROVAL"
    assert "refund_over_limit" in card["rule_keys"]
    assert card["rules"] and any(r["key"] == "refund_limit_krw" and r["value"] == "30000" for r in card["rules"])
    assert card["trace_ref"]
    assert card["artifact_hash"]
    # trace steps cover policy -> context_search -> message -> tokens -> artifact
    tools = [t["tool"] for t in card["trace"]]
    assert tools[:2] == ["postgres.store_rules", "context_search"]
    assert "conversation_add_message" in tools
    assert "artifact_put" in tools
    assert len(store.decisions()) == before + 1
    # artifact holds the whole decision card JSON
    blob = base64.b64decode(meko.artifacts[card["artifact_hash"]]["content_base64"]).decode()
    saved = json.loads(blob)
    assert saved["id"] == card["id"] and saved["verdict"] == "MANAGER_APPROVAL"
    assert len(sb.auditor.explain(card)) == 6


def test_auditor_allow_case(env):
    sb, meko, store = env
    conv = sb.conversation("auditor", "test audit", "audit-2")
    card = sb.auditor.handle("Refund 28,000 won for an unopened item with receipt.", "E08", conv)
    assert card["verdict"] == "ALLOW"
    assert card["what_would_change"]


def test_auditor_deny_case(env):
    sb, meko, store = env
    conv = sb.conversation("auditor", "test audit", "audit-3")
    card = sb.auditor.handle("A delivery driver asks to wait inside the kitchen after 22:00.", "E05", conv)
    assert card["verdict"] == "DENY"
    assert card["rule_keys"] == ["delivery_to_kitchen_after"]


def test_auditor_uses_prior_decisions_as_evidence(env):
    sb, meko, store = env
    conv = sb.conversation("auditor", "test audit", "audit-4")
    card = sb.auditor.handle("Opened food refund of 18,000 won with receipt.", "E09", conv)
    assert card["evidence"]["prior_decision_ids"]
    assert all(pid.startswith("D") for pid in card["evidence"]["prior_decision_ids"])


def test_manager_approve_promotes_learning(env):
    sb, meko, store = env
    conv = sb.conversation("auditor", "test audit", "audit-5")
    card = sb.auditor.handle("A customer wants a refund for an opened cake box. Can I approve it?", "E09", conv)
    res = sb.auditor.manager_approve(card["id"], "E01", "Approved as a one-time exception; offered store credit.", conv)
    assert res["promoted"] is True
    assert res["memory_id"]
    mem = [m for m in meko.memories if m["id"] == res["memory_id"]][0]
    assert mem["status"] == "promoted"
    assert "Approved as a one-time exception" in mem["memory"]
    updated = store.get_decision(card["id"])
    assert updated["note"] and updated["resolved_at"]
    assert any(name == "memory_promote" for name, _ in meko.calls)


def test_non_manager_cannot_approve(env):
    sb, meko, store = env
    conv = sb.conversation("auditor", "test audit", "audit-6")
    card = sb.auditor.handle("A customer wants a refund for an opened cake box.", "E09", conv)
    with pytest.raises(PermissionError):
        sb.auditor.manager_approve(card["id"], "E04", "nope", conv)


# --------------------------------------------------------------------------
# Scribe
# --------------------------------------------------------------------------
def test_scribe_debrief_records_message_and_memory(env):
    sb, meko, store = env
    conv = sb.scribe.start_shift_log("SH-021-CLOSE")
    assert conv in meko.conversations
    res = sb.scribe.record_debrief(conv, "SH-021-CLOSE", "E04", {
        "Any problems this shift?": "Oven timer beeped.",
        "Anything new you learned?": "Left oven tray sticks - lift the right edge first.",
        "What should the next shift know?": "Mop kitchen was not finished.",
        "Any tasks left undone?": "Mop kitchen and turn off hot water boiler.",
    })
    assert res["message_id"]
    assert res["memory_id"]
    new_mem = [m for m in meko.memories if m["id"] == res["memory_id"]][0]
    assert new_mem["memory"].startswith("Left oven tray sticks")
    assert new_mem["status"] == "private"
    assert len(meko.messages) == 1
    assert "End-of-shift debrief" in meko.messages[0]["input"]


def test_scribe_debrief_without_lesson_skips_memory(env):
    sb, meko, store = env
    conv = sb.scribe.start_shift_log("SH-021-CLOSE")
    res = sb.scribe.record_debrief(conv, "SH-021-CLOSE", "E04", ["none", "-", "all fine", "none"])
    assert res["memory_id"] is None


def test_scribe_note_requires_text(env):
    sb, meko, store = env
    conv = sb.scribe.start_shift_log("SH-021-CLOSE")
    with pytest.raises(ValueError):
        sb.scribe.record_note(conv, "SH-021-CLOSE", "E04", "  ")


# --------------------------------------------------------------------------
# Handover
# --------------------------------------------------------------------------
def test_handover_brief_lists_open_items_and_is_artifact(env):
    sb, meko, store = env
    conv = sb.scribe.start_shift_log("SH-021-CLOSE")
    res = sb.handover.build_brief("SH-021-CLOSE", conv)
    md = res["brief_markdown"]
    assert "SH-021-CLOSE" in md
    assert "Mop kitchen and turn off hot water boiler" in md
    assert "INC-25" in md
    assert res["filename"] == "handoff-brief-2026-06-21-close.md"
    assert res["content_hash"] in meko.artifacts
    stored = base64.b64decode(meko.artifacts[res["content_hash"]]["content_base64"]).decode()
    assert stored == md
    assert "SYNTHETIC STORE DATA" in md


def test_orchestrator_close_shift(env):
    sb, meko, store = env
    out = sb.close_shift("SH-021-CLOSE", "E04", {
        "Any problems this shift?": "Oven timer beeped.",
        "Anything new you learned?": "Left oven tray sticks - lift the right edge first.",
        "What should the next shift know?": "Mop kitchen was not finished.",
        "Any tasks left undone?": "Mop kitchen and turn off hot water boiler.",
    })
    assert out["debrief"]["memory_id"]
    assert out["handover"]["content_hash"]


# --------------------------------------------------------------------------
# Gapkeeper
# --------------------------------------------------------------------------
def test_gapkeeper_probe_finds_gaps_and_answer_closes_one(env):
    sb, meko, store = env
    conv = sb.conversation("gapkeeper", "gap test", "gap-1")
    questions = [
        "Can delivery drivers use the staff restroom?",
        "Do we need to provide water bowls for delivery drivers' dogs?",
        "What is the opening chiller temperature log procedure?",
    ]
    before = sb.gapkeeper.probe(questions, conv)
    assert before["probe_count"] == 3
    assert before["gap_count"] >= 1
    gap_q = before["gaps"][0]["question"]
    ans = sb.gapkeeper.add_answer(conv, f"Staff restroom is not for delivery drivers ({gap_q}). Call the manager if urgent.", "E01")
    assert ans["promoted"] is True
    after = sb.gapkeeper.verify_question(conv, gap_q)
    assert after["band"] != "Low"


def test_gapkeeper_status_unavailable_on_local_then_available(env):
    sb, meko, store = env
    conv = sb.conversation("gapkeeper", "gap test", "gap-2")
    assert sb.gapkeeper.status(conv)["available"] is False
    meko.selflearning_enabled = True
    res = sb.gapkeeper.status(conv)
    assert res["available"] is True
