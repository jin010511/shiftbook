"""Contract tests for the synthetic Mirae Cafe dataset (P1)."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

APP = Path(__file__).resolve().parents[2]


def load(path: str):
    return json.loads((APP / path).read_text(encoding="utf-8"))


def test_store_window_and_counts():
    data = load("data/mirae_cafe_seed.json")
    assert data["store"]["synthetic"] is True
    assert data["store"]["window"]["days"] == 21
    assert len(data["employees"]) == 9
    assert len(data["shifts"]) == 42
    assert len(data["incidents"]) == 30
    assert len(data["equipment"]) == 12
    assert len(data["store_rules"]) == 12
    assert len(data["decisions"]) == 10


def test_employees_roster():
    data = load("data/mirae_cafe_seed.json")
    emps = {e["id"]: e for e in data["employees"]}
    assert sum(1 for e in emps.values() if e["role"] == "manager") == 1
    assert sum(1 for e in emps.values() if e["role"] == "staff") == 8
    assert emps["E09"]["joined_on"] == "2026-06-19"
    assert emps["E09"]["name"] == "Hana Seo"
    assert emps["E01"]["role"] == "manager" and emps["E01"]["can_close"] is True


def test_every_day_has_open_and_close_shifts():
    data = load("data/mirae_cafe_seed.json")
    dates = sorted({s["work_date"] for s in data["shifts"]})
    assert len(dates) == 21
    assert dates[0] == "2026-06-01" and dates[-1] == "2026-06-21"
    for d in dates:
        kinds = sorted(s["kind"] for s in data["shifts"] if s["work_date"] == d)
        assert kinds == ["close", "open"], d
    ids = {s["id"] for s in data["shifts"]}
    assert "SH-021-CLOSE" in ids
    # Hana's first solo open is Jun 20
    solo = [s for s in data["shifts"] if s["work_date"] == "2026-06-20" and s["kind"] == "open"][0]
    assert solo["employee_id"] == "E09"


def test_tasks_checklist_sizes_and_last_day():
    data = load("data/mirae_cafe_seed.json")
    by_shift = Counter(t["shift_id"] for t in data["tasks"])
    assert len(by_shift) == 42
    for s in data["shifts"]:
        expected = 6 if s["kind"] == "open" else 7
        assert by_shift[s["id"]] == expected
    undone = [t for t in data["tasks"] if not t["done"] and t["shift_id"] == "SH-021-CLOSE"]
    assert [t["label"] for t in undone] == ["Mop kitchen and turn off hot water boiler"]


def test_incidents_recurring_categories():
    data = load("data/mirae_cafe_seed.json")
    cats = Counter(i["category"] for i in data["incidents"])
    assert len(cats) == 12
    assert all(n >= 2 for n in cats.values())
    assert sum(cats.values()) == 30
    statuses = Counter(i["status"] for i in data["incidents"])
    assert statuses["resolved"] + statuses["open"] == 30
    assert [i["id"] for i in data["incidents"] if i["status"] == "open"] == ["INC-25"]
    shift_ids = {s["id"] for s in data["shifts"]}
    assert all(i["shift_id"] in shift_ids for i in data["incidents"])


def test_store_rules_cover_the_demo():
    rules = {r["key"]: r["value"] for r in load("data/mirae_cafe_seed.json")["store_rules"]}
    assert rules["refund_limit_krw"] == "30000"
    assert rules["opened_food_refund"] == "manager_discretion"
    assert rules["chiller_alarm_cycles_to_call"] == "3"
    assert rules["delivery_to_kitchen_after"] == "22:00"
    assert rules["cash_drop_over_krw"] == "100000"
    assert rules["age_check_under"] == "19"


def test_evaluation_and_gap_questions():
    ev = load("data/evaluation_questions.json")
    assert ev["count"] == 15 and len(ev["questions"]) == 15
    ids = [q["id"] for q in ev["questions"]]
    assert ids == [f"Q{i:02d}" for i in range(1, 16)]
    assert all(q["expected_sources"] for q in ev["questions"])
    assert sum(1 for q in ev["questions"] if q["sensitive"]) >= 4
    gaps = load("data/gap_questions.json")
    assert gaps["count"] == 4 and len(gaps["questions"]) == 4


def test_memories_20_with_12_promoted():
    doc = load("memories/memories.json")
    assert doc["count"] == 20
    assert doc["promoted_candidates"] == 12
    assert doc["private_count"] == 8
    statuses = Counter(m["status"] for m in doc["memories"])
    assert statuses == {"promoted": 12, "private": 8}
    assert all(m["text"] for m in doc["memories"])
    assert all(m["promoted_on"] for m in doc["memories"] if m["status"] == "promoted")


def test_kb_has_seven_synthetic_documents():
    files = sorted(p.name for p in (APP / "kb").glob("*.md"))
    assert files == [
        "delivery_partner_rules.md",
        "equipment_chiller_manual.md",
        "labor_rules_summary.md",
        "menu_allergen_guide.md",
        "pos_manual.md",
        "sop_opening_closing.md",
        "store_refund_policy.md",
    ]
    for name in files:
        text = (APP / "kb" / name).read_text(encoding="utf-8")
        assert "SYNTHETIC" in text.upper(), name
    # deliberate Gap Radar design: the delivery doc omits the after-22:00 kitchen rule
    delivery = (APP / "kb" / "delivery_partner_rules.md").read_text(encoding="utf-8")
    assert "22:00" not in delivery
    assert "kitchen" not in delivery.lower()


def test_sql_schema_and_seed_files():
    schema = (APP / "data" / "mirae_cafe_schema.sql").read_text(encoding="utf-8")
    for table in ("employees", "shifts", "tasks", "incidents", "equipment", "store_rules", "decisions"):
        assert f"CREATE TABLE IF NOT EXISTS {table}" in schema
    seed = (APP / "data" / "mirae_cafe_seed.sql").read_text(encoding="utf-8")
    assert seed.count("INSERT INTO employees") == 9
    assert seed.count("INSERT INTO shifts") == 42
    assert seed.count("INSERT INTO incidents") == 30
    assert seed.count("INSERT INTO store_rules") == 12
    assert seed.count("INSERT INTO decisions") == 10
    assert "BEGIN;" in seed and "COMMIT;" in seed
