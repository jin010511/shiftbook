"""Deterministic policy engine tests (Auditor core)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.policy import (
    ALLOW,
    DENY,
    MANAGER_APPROVAL,
    classify_question,
    evaluate_policy,
    is_sensitive,
    parse_age,
    parse_amount_krw,
    parse_time_minutes,
)

APP = Path(__file__).resolve().parents[2]
RULES = {r["key"]: r["value"] for r in json.loads((APP / "data/mirae_cafe_seed.json").read_text())["store_rules"]}


@pytest.mark.parametrize("text,amount", [
    ("refund of 45,000 won with a receipt", 45000),
    ("KRW 30,000 limit", 30000),
    ("₩12,000 cake", 12000),
    ("환불 25,000원", 25000),
    ("no amount here", None),
])
def test_parse_amount(text, amount):
    assert parse_amount_krw(text) == amount


@pytest.mark.parametrize("text,age", [
    ("A 17-year-old wants to buy", 17),
    ("22 years old", 22),
    ("17살 손님", 17),
    ("no age", None),
])
def test_parse_age(text, age):
    assert parse_age(text) == age


@pytest.mark.parametrize("text,expected", [
    ("after 22:00", (22 * 60, True)),
    ("after 10 pm", (22 * 60, True)),
    ("at 21:50", (21 * 60 + 50, False)),
    ("9:30 pm", (21 * 60 + 30, False)),
    ("no time mentioned", (None, False)),
])
def test_parse_time(text, expected):
    assert parse_time_minutes(text) == expected


def test_classify():
    assert classify_question("A customer wants a refund") == "refund"
    assert classify_question("A 17-year-old wants sparkling wine") == "age_check"
    assert classify_question("Delivery driver asks to enter the kitchen") == "delivery_access"
    assert classify_question("What is the Wi-Fi password?") == "general"


def test_opened_food_refund_needs_manager():
    r = evaluate_policy("A customer wants a refund for an opened cake box. Can I approve it?", RULES)
    assert r.verdict == MANAGER_APPROVAL
    assert "opened_food_refund" in r.rule_keys
    assert r.what_would_change


def test_refund_over_limit_needs_manager():
    r = evaluate_policy("A customer asks for a refund of 45,000 won with a receipt. Can I process it?", RULES)
    assert r.verdict == MANAGER_APPROVAL
    assert r.rule_keys == ["refund_limit_krw", "refund_over_limit"]
    assert "30,000" in " ".join(r.reasons)


def test_refund_within_limit_with_receipt_is_allow():
    r = evaluate_policy("Refund 28,000 won for an unopened item with receipt.", RULES)
    assert r.verdict == ALLOW
    assert r.rule_keys == ["refund_limit_krw", "refund_requires_receipt"]


def test_refund_exactly_at_limit_is_allow():
    r = evaluate_policy("Customer wants a refund for an unopened 30,000 won cake with receipt.", RULES)
    assert r.verdict == ALLOW


def test_refund_without_receipt_needs_manager():
    r = evaluate_policy("Customer wants a refund of 25,000 won for an unopened item but has no receipt.", RULES)
    assert r.verdict == MANAGER_APPROVAL
    assert "refund_requires_receipt" in r.rule_keys


def test_refund_missing_amount_needs_manager():
    r = evaluate_policy("Customer wants a refund for a cake.", RULES)
    assert r.verdict == MANAGER_APPROVAL
    assert "amount" in r.missing


def test_refund_delivery_app_order():
    r = evaluate_policy("Customer wants a refund for a delivery app order of 15,000 won.", RULES)
    assert r.verdict == MANAGER_APPROVAL
    assert r.rule_keys == ["delivery_app_policy"]


def test_delivery_after_22_is_deny():
    r = evaluate_policy("A delivery driver asks to wait inside the kitchen after 22:00.", RULES)
    assert r.verdict == DENY
    assert r.rule_keys == ["delivery_to_kitchen_after"]


def test_delivery_before_22_is_allow():
    r = evaluate_policy("Delivery driver asks to come into the kitchen to collect an order at 21:50.", RULES)
    assert r.verdict == ALLOW


def test_delivery_without_time_needs_manager():
    r = evaluate_policy("Delivery driver asks to enter the kitchen.", RULES)
    assert r.verdict == MANAGER_APPROVAL
    assert "time" in r.missing


def test_underage_sale_is_deny():
    r = evaluate_policy("A 17-year-old wants to buy a can of sparkling wine.", RULES)
    assert r.verdict == DENY
    assert r.rule_keys == ["age_check_under"]


def test_legal_age_sale_is_allow():
    r = evaluate_policy("Can a 22-year-old buy sparkling wine?", RULES)
    assert r.verdict == ALLOW


def test_general_question_needs_manager():
    r = evaluate_policy("What should we do about a spilled drink?", RULES)
    assert r.decision_class == "general"
    assert r.verdict == MANAGER_APPROVAL
    assert "no_matching_rule" in r.missing


def test_historical_decisions_match_engine():
    """Every stored past decision must be reproducible by the policy engine."""
    data = json.loads((APP / "data/mirae_cafe_seed.json").read_text())
    for d in data["decisions"]:
        r = evaluate_policy(d["question"], RULES)
        assert r.verdict == d["verdict"], (d["id"], d["question"], r.verdict, d["verdict"])


def test_sensitivity_routing():
    assert is_sensitive("A customer wants a refund for an opened cake box.")
    assert is_sensitive("Are delivery drivers allowed in the kitchen after 10 pm?")
    assert is_sensitive("Is it safe to leave the boiler on?")
    assert not is_sensitive("The card reader at the counter just froze. How do I fix it?")
