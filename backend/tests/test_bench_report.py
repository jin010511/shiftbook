"""P4 tests — evaluation benchmark (baseline vs Shiftbook) and the audit report.

Both are deterministic: the benchmark runs on the in-memory FakeMeko double and
the report renders the same audit payload the Audit & Learnings tab uses.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.eval_bench import (
    EXPECTED_VERDICTS,
    baseline_search,
    load_corpus,
    reading_stats,
    run_benchmark,
)
from backend.meko_fake import FakeMeko
from backend.store import JsonStore


@pytest.fixture(scope="module")
def bench():
    return run_benchmark(FakeMeko(), JsonStore.load())


@pytest.fixture()
def client():
    app = create_app(meko_mode="fake")
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# Baseline keyword search
# ---------------------------------------------------------------------------
def test_baseline_search_ranks_overlap_and_respects_top_k():
    chunks = load_corpus()
    hits = baseline_search(chunks, "The walk-in chiller is beeping three times. What should I do?", top_k=3)
    assert len(hits) == 3
    assert hits[0]["score"] >= hits[1]["score"] >= hits[2]["score"]
    assert all(h["score"] > 0 for h in hits)
    # a question with no corpus token returns nothing
    assert baseline_search(chunks, "zzzz qqqq", top_k=3) == []
    # every KB document block and every memory is in the corpus (20 memories + KB blocks)
    assert sum(1 for c in chunks if c["source"] == "memory") == 20


def test_reading_stats_marks_a_two_minute_explanation():
    stats = reading_stats(["One short sentence.", "Another short sentence."])
    assert stats["sentences"] == 2
    assert stats["words"] == 6
    assert stats["read_time_sec"] < 5
    assert "flesch_reading_ease" in stats


# ---------------------------------------------------------------------------
# Benchmark metrics
# ---------------------------------------------------------------------------
def test_benchmark_answers_15_questions_with_citations(bench):
    assert bench["questions"] == 15
    assert bench["shiftbook_answers_with_citation"] == 15
    assert bench["shiftbook_any_expected_top3"] >= bench["baseline_any_expected_top3"]
    assert sum(bench["shiftbook_bands"].values()) == 15


def test_benchmark_policy_verdicts_are_correct_and_baseline_has_none(bench):
    assert bench["sensitive_questions"] == 4 == len(EXPECTED_VERDICTS)
    assert bench["shiftbook_policy_verdicts_correct"] == 4
    assert bench["shiftbook_policy_rules_cited"] == 4
    assert bench["baseline_policy_verdicts"] == 0
    for row in bench["rows"]:
        if row["id"] in EXPECTED_VERDICTS:
            assert row["shiftbook_verdict"] == row["expected_verdict"]
            assert row["shiftbook_rule_keys"]
            assert row["baseline_verdict"] is None


def test_benchmark_gap_probes_and_self_learning_before_after(bench):
    assert bench["gap_probes"] == 4
    assert bench["shiftbook_gap_open_flagged"] == 2
    assert bench["baseline_gap_open_flagged"] == 0
    assert all(g["baseline_returns_a_note"] for g in bench["gap_rows"])  # baseline never says "unknown"
    assert bench["self_learning"]["open_gaps_before"] == 2
    assert bench["self_learning"]["open_gaps_after"] == 0
    assert len(bench["self_learning_rows"]) == 2
    for row in bench["self_learning_rows"]:
        assert row["before_band"] == "Low"
        assert row["after_band"] != "Low"
        assert row["after_score"] > row["before_score"]
        assert row["promoted"] is True


def test_benchmark_trace_completeness_and_readability(bench):
    assert bench["decisions_total"] == 14  # 10 seed + 4 runtime sensitive decisions
    assert bench["decisions_with_trace_ref"] == 14
    assert bench["runtime_decisions"] == 4
    assert bench["runtime_decisions_full_trace"] == 4
    assert bench["trace_steps_median"] >= 5
    assert "postgres.store_rules" in bench["trace_tools"]
    assert "context_search" in bench["trace_tools"]
    assert "artifact_put" in bench["trace_tools"]
    assert bench["explanation_sentences_mean"] == 6
    assert bench["explanation_read_time_sec_mean"] < 120  # the 2-minute test


# ---------------------------------------------------------------------------
# Audit report endpoint
# ---------------------------------------------------------------------------
def test_audit_report_endpoint_returns_markdown(client):
    r = client.get("/api/audit/report")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert "attachment" in r.headers["content-disposition"]
    body = r.text
    assert body.startswith("# Shiftbook — Audit Report")
    assert "SYNTHETIC DEMO DATA" in body
    assert "## 1. Summary" in body
    assert "## 2. Decision log" in body
    assert "| D01 |" in body and "trace-d01" in body
    assert "## 4. Promoted Learnings (shared knowledge)" in body
    assert "## 5. Private memories (not shared)" in body
    assert "## 6. Handoff briefs" in body
    assert "## 7. Gap answers (self-learning loop)" in body
    assert "## 8. Audit event timeline" in body


def test_audit_report_includes_runtime_decision_trace(client):
    res = client.post("/api/decide", json={
        "question": "A customer wants a refund for an opened cake box. Can I approve it?",
        "employee_id": "E09",
    })
    assert res.status_code == 200
    card = res.json()["decision_card"]
    r = client.get("/api/audit/report")
    body = r.text
    assert card["id"] in body
    assert "## 3. Decision traces (runtime cards)" in body
    assert "`postgres.store_rules`" in body
    assert "`context_search`" in body
    assert card["trace_ref"] in body
    assert "**2-minute explanation**" in body
    assert "Runtime decision cards with a full trace" in body
    assert "1 / 1" in body
    # every decision row in the log carries its rule keys and trace ref
    assert "`opened_food_refund`" in body
