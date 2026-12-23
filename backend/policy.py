"""Deterministic policy engine for Shiftbook's Auditor.

No LLM is needed: numeric "hard rules" come from the Postgres ``store_rules``
table, the question is parsed with explicit regular expressions, and the
verdict is one of ALLOW / MANAGER_APPROVAL / DENY with the rule keys that
decided it. That makes every decision reproducible and easy to explain.

Verdicts follow the concept's "two layers of facts":
  * hard rules (amounts, times, thresholds) -> store_rules
  * soft lessons -> Meko memory / knowledge (added by the Auditor as evidence)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

ALLOW = "ALLOW"
MANAGER_APPROVAL = "MANAGER_APPROVAL"
DENY = "DENY"
VERDICTS = (ALLOW, MANAGER_APPROVAL, DENY)

_REFUND_WORDS = ("refund", "환불", "money back", "reimburse", "chargeback")
_AGE_WORDS = ("wine", "alcohol", "beer", "sparkling", "cigarette", "vape", "소주", "맥주", "담배")
_KITCHEN_WORDS = ("kitchen", "inside", "enter", "주방", "들어")
_DELIVERY_WORDS = ("delivery", "driver", "배달")
_DELIVERY_APP_WORDS = ("delivery app", "delivery order", "배달앱", "배달 주문")


@dataclass
class PolicyResult:
    decision_class: str
    verdict: str
    rule_keys: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    what_would_change: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    parsed: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_class": self.decision_class,
            "verdict": self.verdict,
            "rule_keys": self.rule_keys,
            "reasons": self.reasons,
            "what_would_change": self.what_would_change,
            "next_steps": self.next_steps,
            "missing": self.missing,
            "parsed": self.parsed,
        }


# --------------------------------------------------------------------------
# Parsers
# --------------------------------------------------------------------------
def parse_amount_krw(question: str) -> Optional[int]:
    """Find a KRW amount like '45,000 won', 'KRW 30,000', '₩45,000', '45000원'."""
    q = question.replace("\u00a0", " ")
    patterns = [
        r"(?:krw|₩)\s*([0-9][0-9,]*)",
        r"([0-9][0-9,]*)\s*(?:won|krw|원)",
        r"\b([0-9]{1,3}(?:,[0-9]{3})+)\b",
    ]
    for pat in patterns:
        m = re.search(pat, q, flags=re.IGNORECASE)
        if m:
            try:
                value = int(m.group(1).replace(",", ""))
            except ValueError:
                continue
            if value > 0:
                return value
    return None


def parse_age(question: str) -> Optional[int]:
    """Find an age like '17-year-old', '22 years old', '17살'."""
    m = re.search(r"\b(\d{1,2})\s*[- ]?\s*year[s]?[- ]?old\b", question, flags=re.IGNORECASE)
    if not m:
        m = re.search(r"\b(\d{1,2})\s*(?:살|세)\b", question)
    if not m:
        m = re.search(r"\bage[d]?\s*(\d{1,2})\b", question, flags=re.IGNORECASE)
    if m:
        age = int(m.group(1))
        if 0 < age < 120:
            return age
    return None


def _to_24h(hour: int, meridiem: Optional[str]) -> int:
    if meridiem:
        mer = meridiem.lower().replace(".", "")
        if mer == "am":
            return 0 if hour == 12 else hour
        if mer == "pm":
            return 12 if hour == 12 else hour + 12
    return hour


def parse_time_minutes(question: str) -> tuple[Optional[int], bool]:
    """Parse a clock time from the question.

    Returns ``(minutes_since_midnight, is_after_phrase)``. ``is_after_phrase`` is
    True when the question says "after 22:00" / "after 10 pm" (meaning any time
    later than that). Returns ``(None, False)`` when no time is stated.
    """
    q = question.lower()

    m = re.search(
        r"after\s+(?:the\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?",
        q,
    )
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        hour = _to_24h(hour, m.group(3))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour * 60 + minute, True

    m = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm|a\.m\.|p\.m\.)?", q)
    if m:
        hour = _to_24h(int(m.group(1)), m.group(3))
        minute = int(m.group(2))
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour * 60 + minute, False

    m = re.search(r"\b(\d{1,2})\s*(am|pm|a\.m\.|p\.m\.)", q)
    if m:
        hour = _to_24h(int(m.group(1)), m.group(2))
        if 0 <= hour <= 23:
            return hour * 60, False

    m = re.search(r"\b(\d{1,2})\s*시", question)
    if m:
        hour = int(m.group(1))
        if 0 <= hour <= 23:
            return hour * 60, False

    return None, False


def _parse_hhmm(text: str, default: str = "22:00") -> int:
    value = (text or default).strip()
    m = re.match(r"(\d{1,2}):(\d{2})", value)
    if not m:
        m = re.match(r"(\d{1,2})", value)
        if not m:
            return 22 * 60
        return int(m.group(1)) * 60
    return int(m.group(1)) * 60 + int(m.group(2))


def classify_question(question: str) -> str:
    q = question.lower()
    if any(w in q for w in _REFUND_WORDS):
        return "refund"
    if any(w in q for w in _AGE_WORDS) and (
        parse_age(question) is not None
        or any(w in q for w in ("underage", "minor", "id", "age", "sell"))
    ):
        return "age_check"
    if any(w in q for w in _DELIVERY_WORDS) and any(w in q for w in _KITCHEN_WORDS):
        return "delivery_access"
    return "general"


# --------------------------------------------------------------------------
# Evaluators
# --------------------------------------------------------------------------
def _eval_refund(question: str, rules: dict[str, str]) -> PolicyResult:
    q = question.lower()
    limit = int(rules.get("refund_limit_krw", "30000") or 30000)
    amount = parse_amount_krw(question)
    cleaned = re.sub(r"\bunopened\b", " ", q)
    cleaned = re.sub(r"\bnot opened\b", " ", cleaned)
    opened = bool(re.search(r"\bopened\b", cleaned)) or any(
        k in q for k in ("half-eaten", "partly eaten", "took a bite", "drank from", "뜯은", "먹다 남은")
    )
    no_receipt = bool(re.search(r"(no|without|lost)\s+(a\s+|the\s+)?receipt", q)) or "영수증 없" in q
    has_receipt = bool(re.search(r"with\s+(a\s+|the\s+)?receipt", q)) or "영수증 있" in q or "영수증을" in q
    is_delivery_order = any(w in q for w in _DELIVERY_APP_WORDS)

    parsed = {
        "amount_krw": amount,
        "limit_krw": limit,
        "opened": opened,
        "receipt": "missing" if no_receipt else ("present" if has_receipt else "not_stated"),
        "delivery_app_order": is_delivery_order,
    }

    if is_delivery_order:
        return PolicyResult(
            decision_class="refund",
            verdict=MANAGER_APPROVAL,
            rule_keys=["delivery_app_policy"],
            reasons=[
                "Delivery-app orders follow the delivery partner's refund policy, not the store POS flow.",
                f"Store refund limit KRW {limit:,} still applies to in-store purchases.",
            ],
            what_would_change=[
                "An in-store purchase with a receipt, unopened, and at or under KRW 30,000 would be ALLOW for staff.",
            ],
            next_steps=[
                "Do not process the refund at the store POS yet.",
                "Ask the manager to check the delivery partner's policy in the partner app.",
            ],
            missing=["delivery_partner_policy"],
            parsed=parsed,
        )

    if opened:
        return PolicyResult(
            decision_class="refund",
            verdict=MANAGER_APPROVAL,
            rule_keys=["opened_food_refund", "refund_limit_krw"],
            reasons=[
                f"opened_food_refund = {rules.get('opened_food_refund', 'manager_discretion')} — opened food or drink is the manager's decision.",
                f"The staff refund limit is KRW {limit:,} (refund_limit_krw), but opened food skips the auto-allow path.",
            ],
            what_would_change=[
                "If the item were unopened, with a receipt, and at or under KRW 30,000, staff could ALLOW the refund.",
            ],
            next_steps=[
                "Tell the customer: 'I'll call our manager and check for you.'",
                "Do not promise a refund before the manager approves.",
            ],
            missing=[],
            parsed=parsed,
        )

    if no_receipt:
        return PolicyResult(
            decision_class="refund",
            verdict=MANAGER_APPROVAL,
            rule_keys=["refund_requires_receipt"],
            reasons=[
                f"refund_requires_receipt = {rules.get('refund_requires_receipt', 'true')} — a refund needs a receipt; without one the manager decides.",
            ],
            what_would_change=[
                "If the customer finds the receipt (or a payment record), and the amount is at or under KRW 30,000 and the item is unopened, staff could ALLOW it.",
            ],
            next_steps=[
                "Ask the customer for the receipt or an electronic payment record.",
                "Call the manager if they have neither.",
            ],
            missing=["receipt"],
            parsed=parsed,
        )

    if amount is None:
        return PolicyResult(
            decision_class="refund",
            verdict=MANAGER_APPROVAL,
            rule_keys=["refund_limit_krw"],
            reasons=[
                "The refund amount was not stated, so the KRW 30,000 staff limit cannot be checked.",
            ],
            what_would_change=[
                "An amount at or under KRW 30,000 with a receipt (unopened) would be ALLOW for staff.",
                "An amount over KRW 30,000 needs the manager (refund_over_limit).",
            ],
            next_steps=[
                "Ask the customer for the receipt and the exact amount.",
                "Check the amount against the KRW 30,000 limit before deciding.",
            ],
            missing=["amount"],
            parsed=parsed,
        )

    if amount > limit:
        return PolicyResult(
            decision_class="refund",
            verdict=MANAGER_APPROVAL,
            rule_keys=["refund_limit_krw", "refund_over_limit"],
            reasons=[
                f"The requested refund is KRW {amount:,}, above the staff limit of KRW {limit:,} (refund_limit_krw).",
                f"refund_over_limit = {rules.get('refund_over_limit', 'manager_only')} — anything above KRW {limit:,} needs the manager.",
            ],
            what_would_change=[
                f"If the amount were KRW {limit:,} or less, the item unopened, and a receipt was presented, staff could ALLOW it.",
            ],
            next_steps=[
                "Tell the customer you will call the manager.",
                "Collect the receipt first; do not process the refund before the manager approves.",
            ],
            missing=[],
            parsed=parsed,
        )

    if not has_receipt:
        return PolicyResult(
            decision_class="refund",
            verdict=MANAGER_APPROVAL,
            rule_keys=["refund_limit_krw", "refund_requires_receipt"],
            reasons=[
                f"The amount KRW {amount:,} is within the staff limit (refund_limit_krw = KRW {limit:,}).",
                "The question does not say whether the customer has a receipt (refund_requires_receipt).",
            ],
            what_would_change=[
                "If the customer has a receipt and the item is unopened, staff can ALLOW the refund.",
            ],
            next_steps=[
                "Ask for the receipt.",
                "If the receipt is missing, call the manager.",
            ],
            missing=["receipt"],
            parsed=parsed,
        )

    return PolicyResult(
        decision_class="refund",
        verdict=ALLOW,
        rule_keys=["refund_limit_krw", "refund_requires_receipt"],
        reasons=[
            f"The refund is KRW {amount:,}, at or under the staff limit of KRW {limit:,} (refund_limit_krw).",
            "The item is unopened and the customer has the receipt (refund_requires_receipt satisfied).",
        ],
        what_would_change=[
            "If the item were opened → MANAGER_APPROVAL (opened_food_refund).",
            f"If the amount were above KRW {limit:,} → MANAGER_APPROVAL (refund_over_limit).",
            "If the receipt were missing → MANAGER_APPROVAL (refund_requires_receipt).",
        ],
        next_steps=[
            "Refund to the original payment method through the POS refund screen.",
            "Attach the receipt to the refund slip and write the reason on it.",
        ],
        missing=[],
        parsed=parsed,
    )


def _eval_delivery_access(question: str, rules: dict[str, str]) -> PolicyResult:
    threshold_text = rules.get("delivery_to_kitchen_after", "22:00")
    threshold = _parse_hhmm(threshold_text, "22:00")
    minutes, is_after = parse_time_minutes(question)
    parsed = {
        "threshold_minutes": threshold,
        "threshold_text": threshold_text,
        "time_minutes": minutes,
        "is_after_phrase": is_after,
    }

    if minutes is None:
        return PolicyResult(
            decision_class="delivery_access",
            verdict=MANAGER_APPROVAL,
            rule_keys=["delivery_to_kitchen_after"],
            reasons=[
                f"delivery_to_kitchen_after = {threshold_text} — drivers are not allowed in the kitchen after {threshold_text}.",
                "The question does not say what time the driver wants to enter.",
            ],
            what_would_change=[
                f"Before {threshold_text} → ALLOW (still direct drivers to the pick-up shelf).",
                f"At or after {threshold_text} → DENY.",
            ],
            next_steps=[
                "Ask the driver for the order number and put the bag on the pick-up shelf.",
                "Check the current time before letting a driver into the kitchen.",
            ],
            missing=["time"],
            parsed=parsed,
        )

    if minutes >= threshold or (is_after and minutes >= threshold):
        return PolicyResult(
            decision_class="delivery_access",
            verdict=DENY,
            rule_keys=["delivery_to_kitchen_after"],
            reasons=[
                f"delivery_to_kitchen_after = {threshold_text} — delivery drivers are not allowed into the kitchen after {threshold_text}.",
                "The pickup shelf by the back door is the designated handoff point.",
            ],
            what_would_change=[
                f"A request before {threshold_text} would be ALLOW (with a pickup-shelf handoff).",
                "A manager's explicit ruling could override the store rule.",
            ],
            next_steps=[
                "Politely say drivers cannot enter the kitchen after 22:00.",
                "Place the sealed bag on the pick-up shelf and mark it picked up when the driver takes it.",
            ],
            missing=[],
            parsed=parsed,
        )

    return PolicyResult(
        decision_class="delivery_access",
        verdict=ALLOW,
        rule_keys=["delivery_to_kitchen_after"],
        reasons=[
            f"The stated time is before {threshold_text}, so the after-{threshold_text} kitchen restriction (delivery_to_kitchen_after) does not apply.",
            "Direct the driver to the pick-up shelf by the back door.",
        ],
        what_would_change=[
            f"At or after {threshold_text} → DENY (delivery_to_kitchen_after).",
        ],
        next_steps=[
            "Hand the sealed bag over at the pick-up shelf.",
            "Mark the order picked up in the partner tablet.",
        ],
        missing=[],
        parsed=parsed,
    )


def _eval_age_check(question: str, rules: dict[str, str]) -> PolicyResult:
    threshold = int(rules.get("age_check_under", "19") or 19)
    age = parse_age(question)
    parsed = {"age": age, "threshold": threshold}

    if age is None:
        return PolicyResult(
            decision_class="age_check",
            verdict=MANAGER_APPROVAL,
            rule_keys=["age_check_under"],
            reasons=[
                f"age_check_under = {threshold} — customers under {threshold} cannot buy age-restricted canned sparkling wine.",
                "The customer's age was not stated.",
            ],
            what_would_change=[
                f"Age under {threshold} → DENY. Age {threshold} or above with valid ID → ALLOW.",
            ],
            next_steps=["Ask for photo ID before selling the canned sparkling wine."],
            missing=["age"],
            parsed=parsed,
        )

    if age < threshold:
        return PolicyResult(
            decision_class="age_check",
            verdict=DENY,
            rule_keys=["age_check_under"],
            reasons=[
                f"age_check_under = {threshold} — a {age}-year-old is under {threshold} and cannot buy the canned sparkling wine.",
            ],
            what_would_change=[
                f"If the customer were {threshold} or older and showed valid photo ID → ALLOW.",
            ],
            next_steps=[
                "Politely decline the sale and offer a non-alcoholic drink instead.",
                "Do not sell age-restricted items to anyone under 19.",
            ],
            missing=[],
            parsed=parsed,
        )

    return PolicyResult(
        decision_class="age_check",
        verdict=ALLOW,
        rule_keys=["age_check_under"],
        reasons=[
            f"age_check_under = {threshold} — the customer is {age}, at or above the age limit.",
        ],
        what_would_change=[
            "If the ID is expired or the photo does not match → DENY.",
        ],
        next_steps=["Check photo ID and sell the canned sparkling wine."],
        missing=[],
        parsed=parsed,
    )


def evaluate_policy(question: str, rules: dict[str, str]) -> PolicyResult:
    """Classify a sensitive question and return a deterministic verdict."""
    decision_class = classify_question(question)
    if decision_class == "refund":
        return _eval_refund(question, rules)
    if decision_class == "delivery_access":
        return _eval_delivery_access(question, rules)
    if decision_class == "age_check":
        return _eval_age_check(question, rules)
    return PolicyResult(
        decision_class="general",
        verdict=MANAGER_APPROVAL,
        rule_keys=[],
        reasons=["No store rule matched this question, so it cannot be auto-approved."],
        what_would_change=["A matching store rule or manager ruling would allow a verdict."],
        next_steps=[
            "Call the manager for a ruling.",
            "Write the ruling down in the shift note so the next shift inherits it.",
        ],
        missing=["no_matching_rule"],
        parsed={},
    )


def is_sensitive(question: str) -> bool:
    """Questions that must go to the Auditor instead of the Recall chatbot."""
    if classify_question(question) != "general":
        return True
    q = question.lower()
    return any(k in q for k in ("safe", "safety", "안전", "exception", "예외", "incident", "사고", "injury", "부상"))
