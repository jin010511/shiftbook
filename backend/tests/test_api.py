"""FastAPI endpoint tests (P2–P3) against the offline FakeMeko double.

Every test builds a fresh app (fresh in-memory Meko + JSON store) so the
prewarmed demo state never leaks between tests.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.api import create_app


@pytest.fixture()
def client():
    app = create_app(meko_mode="fake")
    with TestClient(app) as c:
        yield c


# --------------------------------------------------------------------------
# health / reference data
# --------------------------------------------------------------------------
def test_health_reports_fake_mode_and_datapack(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["synthetic"] is True
    assert body["demo_date"] == "2026-06-21"
    assert body["meko_mode"] == "fake"
    dp = body["datapack"]
    assert dp["name"] == "shiftbook-mirae (synthetic)"
    assert dp["knowledge_documents"] == 7
    assert dp["memories_total"] == 20
    assert dp["memories_promoted"] == 12
    assert dp["memories_private"] == 8
    assert dp["selflearning"] == "probe-fallback"
    assert body["store"]["shifts"] == 42
    assert body["store"]["decisions"] == 10
    # prewarmed gap probe: 4 probes, 2 Low gaps (staff restroom, water bowls)
    assert body["gaps"]["probed"] is True
    assert body["gaps"]["probe_count"] == 4
    assert body["gaps"]["open"] == 2


def test_auto_mode_without_credentials_falls_back_to_fake(monkeypatch):
    for var in ("SHIFTBOOK_MEKO", "MEKO_MODE", "MEKO_API_KEY", "MEKO_LOCAL_TOKEN", "MEKO_DATAPACK_ID"):
        monkeypatch.delenv(var, raising=False)
    app = create_app(meko_mode="auto", prewarm=False)
    with TestClient(app) as c:
        body = c.get("/api/health").json()
    assert body["meko_mode"] == "fake"
    assert body["meko_requested"] == "auto"
    assert "FakeMeko" in body["meko_note"]


def test_employees_roles_and_reference_data(client):
    emps = client.get("/api/employees").json()
    assert emps["count"] == 9
    by_id = {e["id"]: e for e in emps["employees"]}
    assert by_id["E01"]["role_key"] == "manager"
    assert by_id["E04"]["role_key"] == "staff"
    assert by_id["E09"]["role_key"] == "new_hire"  # Hana Seo joined 2026-06-19

    rules = client.get("/api/rules").json()
    assert rules["count"] == 12
    keys = {r["key"]: r["value"] for r in rules["rules"]}
    assert keys["refund_limit_krw"] == "30000"
    assert keys["delivery_to_kitchen_after"] == "22:00"

    inc = client.get("/api/incidents").json()
    assert inc["count"] == 30
    open_only = client.get("/api/incidents", params={"status": "open"}).json()
    assert open_only["count"] == 1
    assert open_only["incidents"][0]["id"] == "INC-25"
    assert client.get("/api/incidents", params={"status": "bogus"}).status_code == 422


# --------------------------------------------------------------------------
# shifts
# --------------------------------------------------------------------------
def test_shifts_list_and_work_date_filter(client):
    body = client.get("/api/shifts").json()
    assert body["count"] == 42
    assert len(body["work_dates"]) == 21
    assert body["work_dates"][0] == "2026-06-01"
    assert body["work_dates"][-1] == "2026-06-21"
    assert body["demo_date"] == "2026-06-21"

    today = client.get("/api/shifts", params={"work_date": "2026-06-21"}).json()
    assert today["count"] == 2
    by_id = {s["id"]: s for s in today["shifts"]}
    assert by_id["SH-021-OPEN"]["kind"] == "open"
    assert by_id["SH-021-OPEN"]["employee_name"] == "Su-bin Jung"
    assert by_id["SH-021-OPEN"]["tasks_total"] == 6
    assert by_id["SH-021-OPEN"]["tasks_undone"] == 0
    assert by_id["SH-021-CLOSE"]["kind"] == "close"
    assert by_id["SH-021-CLOSE"]["employee_name"] == "Do-yun Kang"
    assert by_id["SH-021-CLOSE"]["tasks_total"] == 7
    assert by_id["SH-021-CLOSE"]["tasks_undone"] == 1
    # prewarmed demo brief exists for today's close shift
    assert by_id["SH-021-CLOSE"]["handover"]["generated"] is True
    assert by_id["SH-021-CLOSE"]["handover"]["acknowledged"] is False


def test_shift_detail_has_checklist_incidents_and_handover(client):
    r = client.get("/api/shifts/SH-021-CLOSE")
    assert r.status_code == 200
    body = r.json()
    assert body["shift"]["id"] == "SH-021-CLOSE"
    assert len(body["tasks"]) == 7
    assert [t["label"] for t in body["undone_tasks"]] == ["Mop kitchen and turn off hot water boiler"]
    assert any(i["id"] == "INC-25" for i in body["open_incidents"])
    ho = body["handover"]
    assert ho["filename"] == "handoff-brief-2026-06-21-close.md"
    assert "SYNTHETIC STORE DATA" in ho["brief_markdown"]
    assert "Mop kitchen and turn off hot water boiler" in ho["brief_markdown"]
    assert ho["content_hash"]
    assert body["next_shift"] is None  # last shift of the 21-day window

    prev = client.get("/api/shifts/SH-020-CLOSE").json()
    assert prev["next_shift"]["id"] == "SH-021-OPEN"
    assert prev["next_shift"]["employee_name"] == "Su-bin Jung"

    assert client.get("/api/shifts/NO-SUCH").status_code == 404


# --------------------------------------------------------------------------
# ask (Recall routing)
# --------------------------------------------------------------------------
def test_ask_recall_returns_citations_and_confidence_band(client):
    r = client.post(
        "/api/ask",
        json={"question": "The walk-in chiller is beeping three times. What should I do?", "employee_id": "E09"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["route"] == "recall"
    assert body["employee"]["name"] == "Hana Seo"
    card = body["answer_card"]
    assert card["band"] in ("High", "Mid")
    assert card["citations"]
    refs = {(c["source"], c["ref"]) for c in card["citations"]}
    assert any(ref in ("M01", "equipment_chiller_manual.md") for _, ref in refs)
    # every citation card carries a source, a text snippet and a score
    for c in card["citations"]:
        assert c["source"] in ("memory", "knowledge", "conversation")
        assert c["text"] and c["score"] is not None
    assert card["buckets"]["knowledge"] >= 1
    assert card["missing"] == [] or isinstance(card["missing"], list)
    assert body["decision_card"] is None


def test_ask_low_confidence_says_it_does_not_know(client):
    body = client.post("/api/ask", json={"question": "qwerty zxcvbn plmokn", "employee_id": "E09"}).json()
    assert body["route"] == "recall"
    card = body["answer_card"]
    assert card["citations"] == []
    assert card["band"] == "Low"
    assert "don't have store context" in card["answer"]
    assert "no_matching_context" in card["missing"]


def test_ask_routes_sensitive_questions_to_auditor_and_all_verdicts(client):
    q = "A customer wants a refund for an opened cake box. Can I approve it?"
    body = client.post("/api/ask", json={"question": q, "employee_id": "E09"}).json()
    assert body["route"] == "auditor"
    card = body["decision_card"]
    assert card["verdict"] == "MANAGER_APPROVAL"
    assert "opened_food_refund" in card["rule_keys"]
    assert len(body["explanation"]) == 6

    # the card created through /api/ask is retrievable and approvable
    fetched = client.get(f"/api/decisions/{card['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["decision_card"]["verdict"] == "MANAGER_APPROVAL"

    allow = client.post(
        "/api/ask", json={"question": "Refund 28,000 won for an unopened item with receipt.", "employee_id": "E08"}
    ).json()
    assert allow["route"] == "auditor" and allow["decision_card"]["verdict"] == "ALLOW"

    deny = client.post(
        "/api/ask",
        json={"question": "A delivery driver asks to wait inside the kitchen after 22:00.", "employee_id": "E05"},
    ).json()
    assert deny["route"] == "auditor" and deny["decision_card"]["verdict"] == "DENY"
    assert deny["decision_card"]["rule_keys"] == ["delivery_to_kitchen_after"]

    age = client.post(
        "/api/ask", json={"question": "A 17-year-old wants to buy a can of sparkling wine.", "employee_id": "E03"}
    ).json()
    assert age["route"] == "auditor" and age["decision_card"]["verdict"] == "DENY"
    assert age["decision_card"]["rule_keys"] == ["age_check_under"]


# --------------------------------------------------------------------------
# decide (Auditor) + explain + approve + rerun
# --------------------------------------------------------------------------
def test_decide_returns_decision_card_rules_trace_and_persists(client):
    before = client.get("/api/decisions").json()["count"]
    r = client.post(
        "/api/decide",
        json={"question": "A customer wants a refund for an opened cake box. Can I approve it?", "employee_id": "E09"},
    )
    assert r.status_code == 200
    body = r.json()
    card = body["decision_card"]
    assert card["verdict"] == "MANAGER_APPROVAL"
    assert card["decision_class"] == "refund"
    assert card["rule_keys"] == ["opened_food_refund", "refund_limit_krw"]
    rules = {x["key"]: x["value"] for x in card["rules"]}
    assert rules["refund_limit_krw"] == "30000"
    assert rules["opened_food_refund"] == "manager_discretion"
    assert card["reasons"] and card["what_would_change"] and card["next_steps"]
    assert card["trace_ref"] and card["trace_ref"].startswith("msg-")
    assert card["artifact_hash"] and len(card["artifact_hash"]) == 64
    tools = [t["tool"] for t in card["trace"]]
    assert tools[:2] == ["postgres.store_rules", "context_search"]
    assert "conversation_add_message" in tools and "artifact_put" in tools
    assert card["evidence"]["citations"], "Auditor always attaches Meko evidence"
    assert card["evidence"]["band"] in ("High", "Mid", "Low")
    assert len(body["explanation"]) == 6
    assert body["explanation"][0].startswith("1. What was asked:")

    after = client.get("/api/decisions").json()
    assert after["count"] == before + 1
    detail = client.get(f"/api/decisions/{card['id']}").json()
    assert detail["decision_card"]["id"] == card["id"]
    assert detail["decision_card"]["trace"]


def test_approve_promotes_learning_and_rejects_non_manager(client):
    card = client.post(
        "/api/decide", json={"question": "A customer wants a refund for an opened cake box.", "employee_id": "E09"}
    ).json()["decision_card"]
    did = card["id"]

    # staff cannot promote a ruling to Learnings
    denied = client.post(f"/api/decide/{did}/approve", json={"manager_id": "E04", "note": "no"})
    assert denied.status_code == 403

    r = client.post(
        f"/api/decide/{did}/approve",
        json={"manager_id": "E01", "note": "One-time exception; offered store credit instead."},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["promoted"] is True
    assert body["memory_id"]
    assert "Manager ruling" in body["learning_text"]
    assert "One-time exception" in body["learning_text"]
    assert body["decision"]["resolved_at"]

    # the ruling is now a shared Learning in Meko memory
    mems = client.get("/api/memories", params={"status": "promoted"}).json()
    assert mems["count"] == 13
    new = next(m for m in mems["memories"] if m["id"] == body["memory_id"])
    assert new["status"] == "promoted"
    assert new["claim_type"] == "manager_ruling"
    assert new["author_name"] == "Ji-woo Han"
    assert new["author_role_key"] == "manager"

    # approving the same decision twice is refused
    again = client.post(f"/api/decide/{did}/approve", json={"manager_id": "E01", "note": "again"})
    assert again.status_code == 409
    assert client.post("/api/decide/DEC-NOPE/approve", json={"manager_id": "E01"}).status_code == 404

    audit = client.get("/api/audit").json()
    assert audit["stats"]["decisions_approved"] >= 1
    assert any(e["type"] == "learning" and e["id"] == body["memory_id"] for e in audit["events"])


def test_rerun_decision_creates_a_new_trace(client):
    first = client.post(
        "/api/decide", json={"question": "A customer wants a refund for an opened cake box.", "employee_id": "E09"}
    ).json()["decision_card"]
    r = client.post(f"/api/decide/{first['id']}/rerun", json={"employee_id": "E09"})
    assert r.status_code == 200
    body = r.json()
    assert body["previous_decision_id"] == first["id"]
    assert body["decision_card"]["id"] != first["id"]
    assert body["decision_card"]["verdict"] == first["verdict"]
    assert body["decision_card"]["trace_ref"]
    assert len(body["explanation"]) == 6
    assert client.post("/api/decide/DEC-NOPE/rerun", json={"employee_id": "E09"}).status_code == 404


# --------------------------------------------------------------------------
# handover + acknowledge
# --------------------------------------------------------------------------
def test_handover_create_with_debrief_and_acknowledge(client):
    debrief = {
        "Any problems this shift?": "Oven timer beeped at 16:30; reset with a 3-second hold.",
        "Anything new you learned?": "When the left oven tray sticks, lift the right edge first.",
        "What should the next shift know?": "Mop the kitchen was not finished; vacuum battery still charging.",
        "Any tasks left undone?": "Mop kitchen and turn off hot water boiler.",
    }
    r = client.post(
        "/api/handover",
        json={"shift_id": "SH-021-OPEN", "employee_id": "E08", "debrief": debrief},
    )
    assert r.status_code == 200
    ho = r.json()["handover"]
    assert ho["filename"] == "handoff-brief-2026-06-21-open.md"
    assert ho["content_hash"]
    assert "When the left oven tray sticks" in ho["brief_markdown"]
    assert ho["debrief"]["memory_id"]
    assert ho["next_shift"]["id"] == "SH-021-CLOSE"
    assert ho["next_shift"]["employee_name"] == "Do-yun Kang"
    assert ho["acknowledged"] is False

    # the debrief lesson is a private candidate memory (not promoted yet)
    mems = client.get("/api/memories", params={"status": "private"}).json()
    new = next(m for m in mems["memories"] if m["id"] == ho["debrief"]["memory_id"])
    assert new["status"] == "private"
    assert new["claim_type"] == "debrief_lesson"

    ack = client.post(
        "/api/handover/acknowledge", json={"shift_id": "SH-021-OPEN", "employee_id": "E04"}
    )
    assert ack.status_code == 200
    rec = ack.json()["handover"]
    assert rec["acknowledged"] is True
    assert rec["acknowledged_by"]["name"] == "Do-yun Kang"
    assert rec["acknowledged_at"]

    got = client.get("/api/handover/SH-021-OPEN").json()["handover"]
    assert got["acknowledged"] is True

    listing = client.get("/api/handover").json()
    assert listing["latest"]["shift_id"]
    assert {b["shift_id"] for b in listing["briefs"]} >= {"SH-020-CLOSE", "SH-021-CLOSE", "SH-021-OPEN"}

    # invalid requests
    assert client.post("/api/handover", json={"shift_id": "NO-SUCH"}).status_code == 404
    assert client.post(
        "/api/handover", json={"shift_id": "SH-021-OPEN", "debrief": ["a", "b", "c"]}
    ).status_code == 422
    assert client.post(
        "/api/handover/acknowledge", json={"shift_id": "SH-009-OPEN", "employee_id": "E04"}
    ).status_code == 404
    assert client.post(
        "/api/handover/acknowledge", json={"shift_id": "SH-021-OPEN", "employee_id": "E99"}
    ).status_code == 404


def test_acknowledge_an_existing_prewarmed_brief(client):
    # SH-021-CLOSE and SH-020-CLOSE briefs are prewarmed for the demo
    r = client.post(
        "/api/handover/acknowledge", json={"shift_id": "SH-021-CLOSE", "employee_id": "E09"}
    )
    assert r.status_code == 200
    assert r.json()["handover"]["acknowledged_by"]["name"] == "Hana Seo"


# --------------------------------------------------------------------------
# Gap Radar
# --------------------------------------------------------------------------
def test_gaps_probe_and_resolve_before_after(client):
    body = client.get("/api/gaps").json()
    assert body["probe_count"] == 4
    assert body["gap_count"] == 2
    assert body["resolved_count"] == 0
    assert body["selflearning"]["mode"] == "probe-fallback"
    gaps = {g["id"]: g for g in body["gaps"]}
    assert [gaps[k]["status"] for k in ("G01", "G02", "G03", "G04")] == ["open", "covered", "open", "covered"]
    assert gaps["G01"]["question"] == "Can delivery drivers use the staff restroom?"
    assert gaps["G01"]["before"]["band"] == "Low"
    assert gaps["G01"]["before"]["score"] == pytest.approx(0.36)
    assert gaps["G03"]["before"]["band"] == "Low"

    # only the manager can answer a gap
    forbidden = client.post(
        "/api/gaps/resolve", json={"gap_id": "G01", "answer": "No.", "manager_id": "E04"}
    )
    assert forbidden.status_code == 403

    answer = "No — delivery drivers cannot use the staff restroom. Direct them to the public restroom at the bus stop."
    r = client.post(
        "/api/gaps/resolve", json={"gap_id": "G01", "answer": answer, "manager_id": "E01"}
    )
    assert r.status_code == 200
    out = r.json()
    assert out["before"]["band"] == "Low"
    assert out["after"]["band"] == "High"
    assert out["after"]["score"] > out["before"]["score"]
    gap = out["gap"]
    assert gap["status"] == "resolved"
    assert gap["answer"]["text"] == answer
    assert gap["answer"]["promoted"] is True
    assert gap["answer"]["manager_name"] == "Ji-woo Han"
    assert gap["answer"]["memory_id"]
    assert out["gap_count"] == 1 and out["resolved_count"] == 1

    # state persists: the gap stays resolved and the answer became a promoted Learning
    after = client.get("/api/gaps").json()
    g1 = next(g for g in after["gaps"] if g["id"] == "G01")
    assert g1["status"] == "resolved"
    assert g1["after"]["band"] == "High"
    assert after["gap_count"] == 1

    promoted = client.get("/api/memories", params={"status": "promoted"}).json()
    assert promoted["count"] == 13
    mem = next(m for m in promoted["memories"] if m["id"] == gap["answer"]["memory_id"])
    assert mem["claim_type"] == "gap_answer"
    assert "staff restroom" in mem["text"]

    # resolving by question text works too; unknown gap -> 404; missing id/question -> 422
    r2 = client.post(
        "/api/gaps/resolve",
        json={
            "question": "Do we need to provide water bowls for delivery drivers' dogs?",
            "answer": "Yes — keep one clean water bowl by the pick-up shelf for drivers' dogs.",
            "manager_id": "E01",
        },
    ).json()
    assert r2["gap"]["id"] == "G03" and r2["after"]["band"] == "High"
    assert client.post("/api/gaps/resolve", json={"gap_id": "G99", "answer": "x"}).status_code == 404
    assert client.post("/api/gaps/resolve", json={"answer": "x"}).status_code == 422
    assert client.post("/api/gaps/resolve", json={"gap_id": "G01", "answer": "  "}).status_code == 422


# --------------------------------------------------------------------------
# memories / audit
# --------------------------------------------------------------------------
def test_memories_list_and_filters(client):
    allm = client.get("/api/memories").json()
    assert allm["count"] == 20
    assert allm["promoted"] == 12 and allm["private"] == 8
    m01 = next(m for m in allm["memories"] if m["id"] == "M01")
    assert m01["status"] == "promoted"
    assert m01["claim_type"] == "equipment_quirk"
    assert m01["author_name"] == "Ye-eun Yoon"
    assert m01["date"] == "2026-06-12" and m01["promoted_on"] == "2026-06-13"
    assert m01["source"] == "seed"
    assert allm["memories"][0]["source"] == "seed"

    assert client.get("/api/memories", params={"status": "private"}).json()["count"] == 8
    assert client.get("/api/memories", params={"status": "promoted"}).json()["count"] == 12
    assert client.get("/api/memories", params={"status": "bogus"}).status_code == 422


def test_audit_events_and_role_filter(client):
    body = client.get("/api/audit").json()
    assert body["count"] == len(body["events"])
    types = {e["type"] for e in body["events"]}
    assert {"decision", "learning", "handover"} <= types
    assert len(body["learnings"]) == 12
    assert len(body["private_memories"]) == 8
    assert len(body["decisions"]) == 10
    assert body["stats"]["handovers"] == 2
    assert body["stats"]["gaps_open"] == 2
    # sorted newest first
    ats = [e["at"] for e in body["events"]]
    assert ats == sorted(ats, reverse=True)

    # a decision asked by the new hire (Hana, E09) shows up under the new_hire filter
    client.post("/api/decide", json={"question": "Refund 28,000 won for an unopened item with receipt.", "employee_id": "E09"})
    nh = client.get("/api/audit", params={"role": "new_hire"}).json()
    assert nh["count"] >= 1
    assert all(e["role_key"] == "new_hire" for e in nh["events"])
    assert any(e["type"] == "decision" and e["employee_id"] == "E09" for e in nh["events"])

    mgr = client.get("/api/audit", params={"role": "manager"}).json()
    assert all(e["role_key"] == "manager" for e in mgr["events"])
    assert client.get("/api/audit", params={"role": "wizard"}).status_code == 422


# --------------------------------------------------------------------------
# validation + static UI
# --------------------------------------------------------------------------
def test_request_validation_errors(client):
    assert client.post("/api/ask", json={"question": "   ", "employee_id": "E09"}).status_code == 422
    assert client.post("/api/ask", json={"question": "hi", "employee_id": "E99"}).status_code == 404
    assert client.post("/api/decide", json={"question": "hi", "employee_id": "E99"}).status_code == 404
    assert client.post("/api/decide", json={}).status_code == 422
    assert client.get("/api/decisions/DEC-NOPE").status_code == 404
    assert client.get("/api/handover/SH-001-OPEN").status_code == 404


def test_static_ui_is_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    html = r.text
    for needle in ("Shiftbook", "SYNTHETIC DEMO DATA", "Shift Board", "Ask", "Recall",
                   "Decision", "Gap Radar", "Audit", "/static/styles.css", "/static/app.js"):
        assert needle in html, needle
    js = client.get("/static/app.js")
    assert js.status_code == 200 and "/api/" in js.text
    css = client.get("/static/styles.css")
    assert css.status_code == 200 and "--bg" in css.text
