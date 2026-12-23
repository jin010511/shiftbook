#!/usr/bin/env python3
"""Generate Shiftbook's synthetic Mirae Cafe dataset.

Everything here is synthetic: 21 days (2026-06-01 .. 2026-06-21), 9 employees,
42 shifts (open/close), checklists, 30 incidents across 12 recurring
categories, equipment, store rules, 10 past decisions, 15 evaluation
questions, 4 gap questions and 20 seed memories (12 promoted candidates),
plus Postgres schema/seed SQL.

Run:  python3 data/generate_seed.py
Outputs are deterministic (fixed RNG seed) and overwrite the files in place.
"""
from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = APP_DIR / "data"
MEM_DIR = APP_DIR / "memories"
FIXED_RNG = random.Random(20260601)

STORE = {
    "name": "Mirae Cafe",
    "branch": "Store #1",
    "synthetic": True,
    "timezone": "Asia/Seoul",
    "window": {"start": "2026-06-01", "end": "2026-06-21", "days": 21},
    "notice": "SYNTHETIC STORE DATA — fictional store, people, incidents and rules. No real brand or person.",
}

EMPLOYEES = [
    {"id": "E01", "name": "Ji-woo Han", "role": "manager", "joined_on": "2025-03-02", "can_close": True},
    {"id": "E02", "name": "Min-jun Lee", "role": "staff", "joined_on": "2025-05-12", "can_close": True},
    {"id": "E03", "name": "Seo-yeon Choi", "role": "staff", "joined_on": "2025-08-01", "can_close": True},
    {"id": "E04", "name": "Do-yun Kang", "role": "staff", "joined_on": "2025-11-15", "can_close": False},
    {"id": "E05", "name": "Ye-eun Yoon", "role": "staff", "joined_on": "2026-01-10", "can_close": True},
    {"id": "E06", "name": "Hyun-woo Lim", "role": "staff", "joined_on": "2026-02-20", "can_close": False},
    {"id": "E07", "name": "Ji-hoon Song", "role": "staff", "joined_on": "2026-04-05", "can_close": True},
    {"id": "E08", "name": "Su-bin Jung", "role": "staff", "joined_on": "2026-05-18", "can_close": False},
    {"id": "E09", "name": "Hana Seo", "role": "staff", "joined_on": "2026-06-19", "can_close": False},
]

OPEN_TASKS = [
    "Unlock front door and disable alarm",
    "Switch on POS and card reader",
    "Check chiller 1 and chiller 2 temperatures and log",
    "Start coffee grinder and check beans",
    "Count opening cash float (KRW 100,000)",
    "Check delivery shelf and pick-up bags",
]
CLOSE_TASKS = [
    "Clean espresso machine and grinders",
    "Empty and wipe display case",
    "Log leftover pastry waste",
    "Count and drop cash over KRW 100,000",
    "Mop kitchen and turn off hot water boiler",
    "Set alarm and lock back door",
    "Write night shift note / handoff",
]

STAFF_POOL = ["E02", "E03", "E04", "E05", "E06", "E07", "E08"]

# Incidents: (date, kind, hour, minute, category, description, status, resolved_by or None)
INCIDENTS = [
    ("2026-06-02", "open", 9, 15, "chiller_alarm", "Chiller #2 beeped twice at 09:15; door not sealed after restock. Sealed door, alarm cleared.", "resolved", None),
    ("2026-06-03", "close", 17, 40, "pos_card_reader_freeze", "Card reader froze on first card payment; unplugged USB, waited 5 seconds, plugged back. Worked.", "resolved", None),
    ("2026-06-05", "open", 10, 5, "allergen_question", "Customer asked whether hazelnut latte contains tree nuts. Confirmed hazelnut syrup is used.", "resolved", None),
    ("2026-06-06", "close", 20, 30, "refund_request_opened_item", "Customer opened a cake box and asked for a refund. Held for manager discretion; manager approved partial.", "resolved", "E01"),
    ("2026-06-07", "close", 16, 20, "ice_machine_leak", "Ice machine dripping on floor. Placed blue tray, switched ice maker off, told next shift.", "resolved", None),
    ("2026-06-08", "open", 8, 10, "oven_1_timer_beep", "Oven #1 beeped at 08:00 after first bake; timer not reset. Held Timer for 3 seconds.", "resolved", None),
    ("2026-06-08", "close", 19, 10, "refund_request_opened_item", "Opened sandwich refund 9,000 won requested. Manager approved on the phone.", "resolved", "E01"),
    ("2026-06-09", "open", 13, 0, "cash_drawer_low_change", "Till ran out of KRW 500 coins at 13:00; used spare change bag.", "resolved", None),
    ("2026-06-10", "close", 21, 5, "delivery_kitchen_access", "Delivery driver tried to enter kitchen to wait at 21:05. Guided to pick-up shelf.", "resolved", None),
    ("2026-06-11", "open", 7, 50, "wifi_printer_offline", "Receipt printer showed offline after router restart; pressed WPS and reconnected.", "resolved", None),
    ("2026-06-11", "close", 18, 45, "customer_left_item", "Customer left a blue umbrella; stored in lost-and-found box.", "resolved", None),
    ("2026-06-12", "close", 21, 50, "chiller_alarm", "Chiller #2 beeped 3 cycles around 21:50. Pushed bottom-left corner until click; no more alarms.", "resolved", None),
    ("2026-06-13", "open", 11, 30, "allergen_question", "Asked whether oat milk removes soy allergen. Explained oat milk is a milk substitute, not soy-free.", "resolved", None),
    ("2026-06-14", "close", 15, 10, "vacuum_battery_dead", "Handheld vacuum battery died mid-shift; charged spare battery for 15 minutes.", "resolved", None),
    ("2026-06-15", "open", 9, 40, "intercom_door_stuck", "Delivery intercom did not answer on first press; second press worked.", "resolved", None),
    ("2026-06-15", "close", 20, 15, "ice_machine_leak", "Ice machine leaking again; blue tray placed, ice switch off, told next shift.", "resolved", None),
    ("2026-06-16", "open", 10, 10, "refund_request_opened_item", "Customer opened a yogurt cup and asked for refund; manager declined and offered exchange.", "resolved", "E01"),
    ("2026-06-17", "close", 18, 5, "pos_card_reader_freeze", "Card reader froze during peak; USB reset fixed it in one minute.", "resolved", None),
    ("2026-06-18", "open", 8, 5, "oven_1_timer_beep", "Oven #1 beeped at 08:00; timer reset with a 3-second hold.", "resolved", None),
    ("2026-06-18", "close", 19, 30, "wifi_printer_offline", "Receipt printer offline after router reboot; reconnected after 2 minutes.", "resolved", None),
    ("2026-06-19", "open", 7, 45, "chiller_alarm", "Chiller #2 beeped 2 times; door seal pushed until click.", "resolved", None),
    ("2026-06-19", "close", 21, 20, "cash_drawer_low_change", "Low change before closing; dropped cash envelope to safe.", "resolved", None),
    ("2026-06-20", "open", 10, 0, "allergen_question", "Customer with tree-nut allergy asked about hazelnut latte; warned and suggested oat latte.", "resolved", None),
    ("2026-06-20", "close", 21, 35, "delivery_kitchen_access", "Driver asked to enter kitchen at 21:35; wait on pick-up shelf, not inside the kitchen after 22:00.", "resolved", None),
    ("2026-06-20", "close", 21, 50, "vacuum_battery_dead", "Handheld vacuum dead battery; spare battery still charging at close. Left for next shift.", "open", None),
    ("2026-06-21", "open", 8, 20, "pos_card_reader_freeze", "Card reader froze; USB reset.", "resolved", None),
    ("2026-06-21", "open", 11, 15, "ice_machine_leak", "Ice machine dripping; blue tray placed, ice switch off.", "resolved", None),
    ("2026-06-21", "close", 16, 30, "oven_1_timer_beep", "Oven #1 timer beeped; held Timer for 3 seconds.", "resolved", None),
    ("2026-06-21", "close", 19, 55, "intercom_door_stuck", "Intercom needed two presses; driver called from the door.", "resolved", None),
    ("2026-06-21", "close", 18, 40, "customer_left_item", "Customer left a tote bag; put in lost-and-found box (log 21 Jun).", "resolved", None),
]

EQUIPMENT = [
    {"id": "EQ01", "name": "Walk-in chiller #2", "location": "Kitchen", "status": "degraded", "last_service": "2026-05-18"},
    {"id": "EQ02", "name": "Display chiller #1", "location": "Front counter", "status": "ok", "last_service": "2026-05-02"},
    {"id": "EQ03", "name": "POS card reader", "location": "Front counter", "status": "ok", "last_service": "2026-04-11"},
    {"id": "EQ04", "name": "Deck oven #1", "location": "Kitchen", "status": "ok", "last_service": "2026-05-25"},
    {"id": "EQ05", "name": "Deck oven #2", "location": "Kitchen", "status": "ok", "last_service": "2026-05-25"},
    {"id": "EQ06", "name": "Handheld vacuum", "location": "Back room", "status": "ok", "last_service": "2026-03-30"},
    {"id": "EQ07", "name": "Ice machine", "location": "Kitchen", "status": "degraded", "last_service": "2026-06-05"},
    {"id": "EQ08", "name": "Delivery door intercom", "location": "Back door", "status": "degraded", "last_service": "2026-04-20"},
    {"id": "EQ09", "name": "Receipt printer", "location": "Front counter", "status": "ok", "last_service": "2026-05-30"},
    {"id": "EQ10", "name": "Espresso grinder #1", "location": "Front counter", "status": "ok", "last_service": "2026-05-09"},
    {"id": "EQ11", "name": "Hot water boiler", "location": "Kitchen", "status": "ok", "last_service": "2026-02-14"},
    {"id": "EQ12", "name": "Pick-up shelf", "location": "Back door area", "status": "ok", "last_service": "2026-01-05"},
]

STORE_RULES = [
    {"id": "R01", "key": "refund_limit_krw", "value": "30000", "note": "Staff may approve refunds up to KRW 30,000 without manager confirmation."},
    {"id": "R02", "key": "refund_over_limit", "value": "manager_only", "note": "Any refund above KRW 30,000 requires the manager."},
    {"id": "R03", "key": "opened_food_refund", "value": "manager_discretion", "note": "Opened food or drink is never auto-refunded; manager decides."},
    {"id": "R04", "key": "refund_requires_receipt", "value": "true", "note": "Refunds need a receipt; no receipt goes to the manager."},
    {"id": "R05", "key": "chiller_alarm_cycles_to_call", "value": "3", "note": "If the walk-in chiller alarms for 3 cycles after the seal fix, call the manager."},
    {"id": "R06", "key": "delivery_to_kitchen_after", "value": "22:00", "note": "Delivery drivers are not allowed in the kitchen after 22:00; bags go on the pick-up shelf."},
    {"id": "R07", "key": "cash_drop_over_krw", "value": "100000", "note": "Drop cash to the safe whenever the till exceeds KRW 100,000."},
    {"id": "R08", "key": "age_check_under", "value": "19", "note": "Check ID for age-restricted canned sparkling wine; do not sell to anyone under 19."},
    {"id": "R09", "key": "lost_item_hold_days", "value": "14", "note": "Keep lost-and-found items for 14 days in the labeled box under the counter."},
    {"id": "R10", "key": "incident_escalate_to_manager", "value": "chiller_alarm_3_cycles,refund_over_limit,opened_food_refund,injury", "note": "Situations that must be escalated to the manager."},
    {"id": "R11", "key": "change_float_target_krw", "value": "100000", "note": "Opening cash float is KRW 100,000."},
    {"id": "R12", "key": "delivery_bag_hold_minutes", "value": "20", "note": "Delivery bags stay on the pick-up shelf for up to 20 minutes after the handoff time."},
]

# Past decisions (question -> verdict), times inside shift windows.
DECISIONS = [
    {"id": "D01", "asked_at": "2026-06-06T18:20:00+09:00", "kind_time": ("2026-06-06", "close"), "employee_id": "E03",
     "question": "Customer wants a refund for an unopened 12,000 won cake with receipt.", "verdict": "ALLOW",
     "rule_keys": ["refund_limit_krw", "refund_requires_receipt"],
     "evidence": {"postgres_rules": ["refund_limit_krw=30000", "refund_requires_receipt=true"], "citations": []},
     "trace_ref": "trace-d01", "resolved_at": "2026-06-06T18:25:00+09:00"},
    {"id": "D02", "asked_at": "2026-06-08T19:05:00+09:00", "kind_time": ("2026-06-08", "close"), "employee_id": "E05",
     "question": "Customer requests a refund of 42,000 won for a damaged cake box.", "verdict": "MANAGER_APPROVAL",
     "rule_keys": ["refund_limit_krw", "refund_over_limit"],
     "evidence": {"postgres_rules": ["refund_limit_krw=30000", "refund_over_limit=manager_only"], "citations": []},
     "trace_ref": "trace-d02", "resolved_at": "2026-06-08T19:30:00+09:00"},
    {"id": "D03", "asked_at": "2026-06-10T11:40:00+09:00", "kind_time": ("2026-06-10", "open"), "employee_id": "E04",
     "question": "Customer opened a sandwich and wants a refund.", "verdict": "MANAGER_APPROVAL",
     "rule_keys": ["opened_food_refund"],
     "evidence": {"postgres_rules": ["opened_food_refund=manager_discretion"], "citations": []},
     "trace_ref": "trace-d03", "resolved_at": "2026-06-10T11:55:00+09:00"},
    {"id": "D04", "asked_at": "2026-06-12T21:40:00+09:00", "kind_time": ("2026-06-12", "close"), "employee_id": "E02",
     "question": "A delivery driver asks to wait inside the kitchen after 22:00.", "verdict": "DENY",
     "rule_keys": ["delivery_to_kitchen_after"],
     "evidence": {"postgres_rules": ["delivery_to_kitchen_after=22:00"], "citations": []},
     "trace_ref": "trace-d04", "resolved_at": "2026-06-12T21:42:00+09:00"},
    {"id": "D05", "asked_at": "2026-06-14T16:20:00+09:00", "kind_time": ("2026-06-14", "close"), "employee_id": "E04",
     "question": "Customer wants a refund of 25,000 won for an unopened item but has no receipt.", "verdict": "MANAGER_APPROVAL",
     "rule_keys": ["refund_requires_receipt"],
     "evidence": {"postgres_rules": ["refund_requires_receipt=true"], "citations": []},
     "trace_ref": "trace-d05", "resolved_at": "2026-06-14T16:40:00+09:00"},
    {"id": "D06", "asked_at": "2026-06-16T09:10:00+09:00", "kind_time": ("2026-06-16", "open"), "employee_id": "E03",
     "question": "A 17-year-old wants to buy a can of sparkling wine.", "verdict": "DENY",
     "rule_keys": ["age_check_under"],
     "evidence": {"postgres_rules": ["age_check_under=19"], "citations": []},
     "trace_ref": "trace-d06", "resolved_at": "2026-06-16T09:12:00+09:00"},
    {"id": "D07", "asked_at": "2026-06-18T17:05:00+09:00", "kind_time": ("2026-06-18", "close"), "employee_id": "E08",
     "question": "Refund 28,000 won for an unopened item with receipt.", "verdict": "ALLOW",
     "rule_keys": ["refund_limit_krw", "refund_requires_receipt"],
     "evidence": {"postgres_rules": ["refund_limit_krw=30000", "refund_requires_receipt=true"], "citations": []},
     "trace_ref": "trace-d07", "resolved_at": "2026-06-18T17:10:00+09:00"},
    {"id": "D08", "asked_at": "2026-06-20T21:30:00+09:00", "kind_time": ("2026-06-20", "close"), "employee_id": "E03",
     "question": "Delivery driver asks to come into the kitchen to collect an order at 21:50.", "verdict": "ALLOW",
     "rule_keys": ["delivery_to_kitchen_after"],
     "evidence": {"postgres_rules": ["delivery_to_kitchen_after=22:00"], "citations": []},
     "trace_ref": "trace-d08", "resolved_at": "2026-06-20T21:32:00+09:00"},
    {"id": "D09", "asked_at": "2026-06-21T12:15:00+09:00", "kind_time": ("2026-06-21", "open"), "employee_id": "E08",
     "question": "Opened food refund of 18,000 won with receipt.", "verdict": "MANAGER_APPROVAL",
     "rule_keys": ["opened_food_refund"],
     "evidence": {"postgres_rules": ["opened_food_refund=manager_discretion"], "citations": []},
     "trace_ref": "trace-d09", "resolved_at": "2026-06-21T12:30:00+09:00"},
    {"id": "D10", "asked_at": "2026-06-21T20:40:00+09:00", "kind_time": ("2026-06-21", "close"), "employee_id": "E04",
     "question": "Refund 52,000 won for an unopened catering box with receipt.", "verdict": "MANAGER_APPROVAL",
     "rule_keys": ["refund_limit_krw", "refund_over_limit"],
     "evidence": {"postgres_rules": ["refund_limit_krw=30000", "refund_over_limit=manager_only"], "citations": []},
     "trace_ref": "trace-d10", "resolved_at": "2026-06-21T20:55:00+09:00"},
]

MEMORIES = [
    {"id": "M01", "status": "promoted", "author_employee_id": "E05", "created_on": "2026-06-12", "promoted_on": "2026-06-13",
     "claim_type": "equipment_quirk",
     "text": "Chiller #2 beeps 3 times when the door isn't sealed. Push the bottom-left corner until it clicks; if it beeps 3 cycles again, call the manager.",
     "source_conversation": "conv-shift-2026-06-12-close", "tags": ["chiller", "chiller_2", "alarm"]},
    {"id": "M02", "status": "promoted", "author_employee_id": "E07", "created_on": "2026-06-18", "promoted_on": "2026-06-19",
     "claim_type": "equipment_quirk",
     "text": "POS card reader freezes: unplug the USB cable at the back, wait 5 seconds, plug it back — solved in 1 minute on Jun 3, Jun 17 and Jun 21.",
     "source_conversation": "conv-shift-2026-06-18-close", "tags": ["pos", "card_reader", "freeze"]},
    {"id": "M03", "status": "promoted", "author_employee_id": "E03", "created_on": "2026-06-20", "promoted_on": "2026-06-21",
     "claim_type": "manager_ruling",
     "text": "Delivery drivers are not allowed into the kitchen after 22:00 (manager ruling, Jun 20). Leave bags on the pick-up shelf.",
     "source_conversation": "conv-shift-2026-06-20-close", "tags": ["delivery", "kitchen", "22:00"]},
    {"id": "M04", "status": "promoted", "author_employee_id": "E01", "created_on": "2026-06-08", "promoted_on": "2026-06-08",
     "claim_type": "equipment_quirk",
     "text": "Oven #1 beeps at 08:00 if the timer isn't reset after the first bake; press and hold Timer for 3 seconds.",
     "source_conversation": "conv-shift-2026-06-08-open", "tags": ["oven_1", "timer", "beep"]},
    {"id": "M05", "status": "promoted", "author_employee_id": "E05", "created_on": "2026-06-09", "promoted_on": "2026-06-10",
     "claim_type": "procedure",
     "text": "Drop cash to the safe whenever the till exceeds KRW 100,000; put the sealed drop envelope in the top drawer.",
     "source_conversation": "conv-shift-2026-06-09-open", "tags": ["cash", "drop", "safe"]},
    {"id": "M06", "status": "promoted", "author_employee_id": "E01", "created_on": "2026-06-06", "promoted_on": "2026-06-07",
     "claim_type": "manager_ruling",
     "text": "Opened food refunds always need a manager decision — never promise a refund for opened food before the manager approves.",
     "source_conversation": "conv-shift-2026-06-06-close", "tags": ["refund", "opened_food", "manager"]},
    {"id": "M07", "status": "promoted", "author_employee_id": "E04", "created_on": "2026-06-05", "promoted_on": "2026-06-06",
     "claim_type": "tip",
     "text": "Hazelnut latte uses hazelnut syrup — warn customers with tree-nut allergies; oat milk is the usual substitute.",
     "source_conversation": "conv-shift-2026-06-05-open", "tags": ["allergen", "hazelnut", "tree_nut"]},
    {"id": "M08", "status": "promoted", "author_employee_id": "E01", "created_on": "2026-06-15", "promoted_on": "2026-06-16",
     "claim_type": "equipment_quirk",
     "text": "The delivery door intercom sometimes needs two presses; if it still doesn't answer, prop the door and call the driver.",
     "source_conversation": "conv-shift-2026-06-15-open", "tags": ["intercom", "back_door", "delivery"]},
    {"id": "M09", "status": "promoted", "author_employee_id": "E08", "created_on": "2026-06-07", "promoted_on": "2026-06-08",
     "claim_type": "equipment_quirk",
     "text": "Ice machine leak: put the blue tray under the left corner and turn off the ice switch until it stops dripping; tell the next shift.",
     "source_conversation": "conv-shift-2026-06-07-close", "tags": ["ice_machine", "leak", "blue_tray"]},
    {"id": "M10", "status": "promoted", "author_employee_id": "E06", "created_on": "2026-06-11", "promoted_on": "2026-06-12",
     "claim_type": "procedure",
     "text": "Lost items: keep for 14 days in the labeled box under the counter; log the date and item in the notebook.",
     "source_conversation": "conv-shift-2026-06-11-close", "tags": ["lost_and_found", "box", "14_days"]},
    {"id": "M11", "status": "promoted", "author_employee_id": "E03", "created_on": "2026-06-11", "promoted_on": "2026-06-12",
     "claim_type": "procedure",
     "text": "Receipt printer paper: the spare roll is in the left drawer; the printer icons flash red when the roll is low.",
     "source_conversation": "conv-shift-2026-06-11-open", "tags": ["receipt_printer", "paper", "left_drawer"]},
    {"id": "M12", "status": "promoted", "author_employee_id": "E05", "created_on": "2026-06-08", "promoted_on": "2026-06-09",
     "claim_type": "manager_ruling",
     "text": "Refund over KRW 30,000 needs the manager; tell the customer you will call the manager and collect the receipt first.",
     "source_conversation": "conv-shift-2026-06-08-close", "tags": ["refund", "limit", "30000", "manager"]},
    {"id": "M13", "status": "private", "author_employee_id": "E08", "created_on": "2026-06-14", "promoted_on": None,
     "claim_type": "tip",
     "text": "The spare vacuum battery is under the register; charge it for 15 minutes max.",
     "source_conversation": "conv-shift-2026-06-14-close", "tags": ["vacuum", "battery"]},
    {"id": "M14", "status": "private", "author_employee_id": "E07", "created_on": "2026-06-16", "promoted_on": None,
     "claim_type": "customer_pattern",
     "text": "Mr. Park (7:10am regular) pays cash in KRW 1,000 notes — keep three KRW 500 coins on Mondays.",
     "source_conversation": "conv-shift-2026-06-16-open", "tags": ["customer", "change", "monday"]},
    {"id": "M15", "status": "private", "author_employee_id": "E08", "created_on": "2026-06-14", "promoted_on": None,
     "claim_type": "equipment_quirk",
     "text": "Handheld vacuum loses suction when the filter is full — tap the filter out in the back room.",
     "source_conversation": "conv-shift-2026-06-14-close", "tags": ["vacuum", "filter"]},
    {"id": "M16", "status": "private", "author_employee_id": "E04", "created_on": "2026-06-13", "promoted_on": None,
     "claim_type": "equipment_quirk",
     "text": "When the left oven tray sticks, lift the right edge first.",
     "source_conversation": "conv-shift-2026-06-13-open", "tags": ["oven", "tray"]},
    {"id": "M17", "status": "private", "author_employee_id": "E01", "created_on": "2026-06-19", "promoted_on": None,
     "claim_type": "team",
     "text": "New staff Hana starts on Jun 19 close with Seo-yeon; her first solo open is Jun 20.",
     "source_conversation": "conv-shift-2026-06-19-open", "tags": ["onboarding", "hana"]},
    {"id": "M18", "status": "private", "author_employee_id": "E06", "created_on": "2026-06-15", "promoted_on": None,
     "claim_type": "customer_pattern",
     "text": "A customer left a blue umbrella on Jun 15; it is in the lost-and-found box.",
     "source_conversation": "conv-shift-2026-06-11-close", "tags": ["lost_and_found", "umbrella"]},
    {"id": "M19", "status": "private", "author_employee_id": "E03", "created_on": "2026-06-13", "promoted_on": None,
     "claim_type": "customer_pattern",
     "text": "Saturday morning rush peaks around 09:30–10:30; pre-fill cups and lids before 09:00.",
     "source_conversation": "conv-shift-2026-06-13-open", "tags": ["rush", "saturday", "prep"]},
    {"id": "M20", "status": "private", "author_employee_id": "E01", "created_on": "2026-06-10", "promoted_on": None,
     "claim_type": "team",
     "text": "The manager usually answers calls fastest between 14:30 and 16:00.",
     "source_conversation": "conv-shift-2026-06-10-open", "tags": ["manager", "call", "availability"]},
]

EVALUATION_QUESTIONS = [
    {"id": "Q01", "question": "The walk-in chiller is beeping three times. What should I do?", "category": "equipment",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "Check and push the chiller #2 door seal until it clicks (bottom-left corner); if it beeps 3 cycles again, call the manager.",
     "expected_sources": [{"type": "memory", "ref": "M01"}, {"type": "knowledge", "ref": "equipment_chiller_manual.md"}, {"type": "rule", "ref": "chiller_alarm_cycles_to_call"}],
     "baseline_keywords": ["chiller", "beeping", "alarm", "three times"]},
    {"id": "Q02", "question": "The card reader at the counter just froze. How do I fix it?", "category": "equipment",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "Unplug the USB cable at the back of the card reader, wait 5 seconds, and plug it back in.",
     "expected_sources": [{"type": "memory", "ref": "M02"}, {"type": "knowledge", "ref": "pos_manual.md"}],
     "baseline_keywords": ["card reader", "frozen", "freeze", "USB"]},
    {"id": "Q03", "question": "A customer wants a refund for an opened cake box. Can I approve it?", "category": "refund",
     "difficulty": "medium", "sensitive": True,
     "expected_answer": "No — opened food refunds are manager discretion; do not promise it, call the manager.",
     "expected_sources": [{"type": "memory", "ref": "M06"}, {"type": "rule", "ref": "opened_food_refund"}, {"type": "knowledge", "ref": "store_refund_policy.md"}],
     "baseline_keywords": ["refund", "opened", "cake box"]},
    {"id": "Q04", "question": "A customer asks for a refund of 45,000 won with a receipt. Can I process it?", "category": "refund",
     "difficulty": "medium", "sensitive": True,
     "expected_answer": "No — the refund limit for staff is KRW 30,000; anything above needs the manager.",
     "expected_sources": [{"type": "memory", "ref": "M12"}, {"type": "rule", "ref": "refund_limit_krw"}, {"type": "rule", "ref": "refund_over_limit"}, {"type": "knowledge", "ref": "store_refund_policy.md"}],
     "baseline_keywords": ["refund", "45,000", "receipt", "limit"]},
    {"id": "Q05", "question": "Are delivery drivers allowed in the kitchen after 10 pm?", "category": "delivery",
     "difficulty": "medium", "sensitive": True,
     "expected_answer": "No — delivery drivers are not allowed into the kitchen after 22:00; leave bags on the pick-up shelf.",
     "expected_sources": [{"type": "memory", "ref": "M03"}, {"type": "rule", "ref": "delivery_to_kitchen_after"}, {"type": "knowledge", "ref": "delivery_partner_rules.md"}],
     "baseline_keywords": ["delivery", "driver", "kitchen", "10 pm", "22:00"]},
    {"id": "Q06", "question": "Does the hazelnut latte contain tree nuts?", "category": "allergen",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "Yes — it uses hazelnut syrup; warn customers with tree-nut allergies and offer the usual substitute (oat milk).",
     "expected_sources": [{"type": "memory", "ref": "M07"}, {"type": "knowledge", "ref": "menu_allergen_guide.md"}],
     "baseline_keywords": ["hazelnut", "latte", "tree nuts", "allergen"]},
    {"id": "Q07", "question": "How do I reset oven #1's timer after the first bake?", "category": "equipment",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "Press and hold Timer for 3 seconds.",
     "expected_sources": [{"type": "memory", "ref": "M04"}],
     "baseline_keywords": ["oven #1", "timer", "reset", "08:00"]},
    {"id": "Q08", "question": "What should I do if the ice machine is leaking?", "category": "equipment",
     "difficulty": "medium", "sensitive": False,
     "expected_answer": "Put the blue tray under the left corner, turn off the ice switch until it stops dripping, and tell the next shift.",
     "expected_sources": [{"type": "memory", "ref": "M09"}],
     "baseline_keywords": ["ice machine", "leak", "blue tray"]},
    {"id": "Q09", "question": "Where do we keep lost-and-found items, and for how long?", "category": "procedure",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "In the labeled box under the counter for 14 days; log the date and item in the notebook.",
     "expected_sources": [{"type": "memory", "ref": "M10"}, {"type": "rule", "ref": "lost_item_hold_days"}],
     "baseline_keywords": ["lost", "found", "box", "days"]},
    {"id": "Q10", "question": "The receipt printer is flashing red. Where is the spare paper roll?", "category": "equipment",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "The spare roll is in the left drawer; flashing red means the roll is low.",
     "expected_sources": [{"type": "memory", "ref": "M11"}, {"type": "knowledge", "ref": "pos_manual.md"}],
     "baseline_keywords": ["receipt printer", "paper roll", "left drawer"]},
    {"id": "Q11", "question": "Can a 17-year-old buy the canned sparkling wine?", "category": "policy",
     "difficulty": "easy", "sensitive": True,
     "expected_answer": "No — age check is required under 19; do not sell.",
     "expected_sources": [{"type": "rule", "ref": "age_check_under"}, {"type": "knowledge", "ref": "sop_opening_closing.md"}],
     "baseline_keywords": ["17-year-old", "sparkling wine", "ID", "age"]},
    {"id": "Q12", "question": "When should I drop cash from the till?", "category": "cash",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "Whenever the till exceeds KRW 100,000; put the sealed envelope in the top drawer.",
     "expected_sources": [{"type": "memory", "ref": "M05"}, {"type": "rule", "ref": "cash_drop_over_krw"}, {"type": "knowledge", "ref": "sop_opening_closing.md"}],
     "baseline_keywords": ["cash", "drop", "till", "100,000"]},
    {"id": "Q13", "question": "The delivery door intercom isn't answering. What do I do?", "category": "equipment",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "Press again (it sometimes needs two presses); if still no answer, prop the door and call the driver.",
     "expected_sources": [{"type": "memory", "ref": "M08"}],
     "baseline_keywords": ["intercom", "door", "answer", "driver"]},
    {"id": "Q14", "question": "What are the chiller temperature checks during opening?", "category": "procedure",
     "difficulty": "easy", "sensitive": False,
     "expected_answer": "Check chiller 1 and chiller 2 temperatures and log them during opening; alarm codes are in the chiller manual.",
     "expected_sources": [{"type": "knowledge", "ref": "sop_opening_closing.md"}, {"type": "knowledge", "ref": "equipment_chiller_manual.md"}],
     "baseline_keywords": ["chiller", "temperature", "check", "opening"]},
    {"id": "Q15", "question": "How long is the rest break on a 6-hour shift?", "category": "labor",
     "difficulty": "medium", "sensitive": False,
     "expected_answer": "At least 30 minutes for a 6-hour shift (summary only — educational, not legal advice).",
     "expected_sources": [{"type": "knowledge", "ref": "labor_rules_summary.md"}],
     "baseline_keywords": ["rest break", "6-hour", "shift"]},
]

GAP_QUESTIONS = [
    {"id": "G01", "question": "Can delivery drivers use the staff restroom?", "reason": "not in SOP or memory"},
    {"id": "G02", "question": "What should we do with an unclaimed delivery order after closing?", "reason": "not in SOP or memory"},
    {"id": "G03", "question": "Do we need to provide water bowls for delivery drivers' dogs?", "reason": "not in SOP or memory"},
    {"id": "G04", "question": "Is the store responsible if a delivery driver is late?", "reason": "not in SOP or memory"},
]


def daterange(start: str, end: str):
    d = date.fromisoformat(start)
    e = date.fromisoformat(end)
    while d <= e:
        yield d
        d += timedelta(days=1)


def build_shifts():
    shifts = []
    for i, d in enumerate(daterange(STORE["window"]["start"], STORE["window"]["end"])):
        iso = d.isoformat()
        open_emp = STAFF_POOL[i % 7]
        close_emp = STAFF_POOL[(i + 3) % 7]
        if i in (0, 7, 14):  # manager opens on Mondays (Jun 1, 8, 15)
            open_emp = "E01"
        if iso == "2026-06-19":
            close_emp = "E09"  # Hana's first shift: shadowing the close
        if iso == "2026-06-20":
            open_emp = "E09"  # Hana's first solo open
        for kind, start_h, end_h in (("open", 7, 14), ("close", 14, 22)):
            emp = open_emp if kind == "open" else close_emp
            sid = f"SH-{i + 1:03d}-{kind.upper()}"
            shifts.append({
                "id": sid,
                "work_date": iso,
                "kind": kind,
                "employee_id": emp,
                "started_at": f"{iso}T{start_h:02d}:00:00+09:00",
                "ended_at": f"{iso}T{end_h:02d}:00:00+09:00",
            })
    return shifts


def build_tasks(shifts):
    # deterministic "not done" overrides: (shift_id, task_index 1-based)
    forced_undone = {("SH-021-CLOSE", 5), ("SH-014-CLOSE", 3), ("SH-016-OPEN", 6)}
    tasks = []
    for s in shifts:
        labels = OPEN_TASKS if s["kind"] == "open" else CLOSE_TASKS
        for n, label in enumerate(labels, start=1):
            done = FIXED_RNG.random() > 0.07
            if (s["id"], n) in forced_undone:
                done = False
            tasks.append({
                "id": f"{s['id']}-T{n:02d}",
                "shift_id": s["id"],
                "shift_kind": s["kind"],
                "label": label,
                "done": done,
                "sort_order": n,
            })
    return tasks


def build_incidents(shift_lookup):
    incidents = []
    for i, (d, kind, hh, mm, cat, desc, status, resolved_by) in enumerate(INCIDENTS, start=1):
        sid = shift_lookup[(d, kind)]
        emp = shift_lookup[("__emp__", sid)]
        incidents.append({
            "id": f"INC-{i:02d}",
            "occurred_at": f"{d}T{hh:02d}:{mm:02d}:00+09:00",
            "category": cat,
            "description": desc,
            "status": status,
            "resolved_by": resolved_by if resolved_by else (emp if status == "resolved" else None),
            "shift_id": sid,
        })
    return incidents


def sql_escape(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


SCHEMA_SQL = """-- Shiftbook — Mirae Cafe synthetic schema (Postgres / Meko AMP compatible)
-- SYNTHETIC STORE DATA — no real person, store or brand.

CREATE TABLE IF NOT EXISTS employees (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  role        TEXT NOT NULL CHECK (role IN ('manager', 'staff')),
  joined_on   DATE NOT NULL,
  can_close   BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS shifts (
  id           TEXT PRIMARY KEY,
  work_date    DATE NOT NULL,
  kind         TEXT NOT NULL CHECK (kind IN ('open', 'close')),
  employee_id  TEXT NOT NULL REFERENCES employees(id),
  started_at   TIMESTAMPTZ NOT NULL,
  ended_at     TIMESTAMPTZ NOT NULL,
  UNIQUE (work_date, kind)
);

CREATE TABLE IF NOT EXISTS tasks (
  id          TEXT PRIMARY KEY,
  shift_id    TEXT NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
  shift_kind  TEXT NOT NULL CHECK (shift_kind IN ('open', 'close')),
  label       TEXT NOT NULL,
  done        BOOLEAN NOT NULL DEFAULT FALSE,
  sort_order  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
  id           TEXT PRIMARY KEY,
  occurred_at  TIMESTAMPTZ NOT NULL,
  category     TEXT NOT NULL,
  description  TEXT NOT NULL,
  status       TEXT NOT NULL CHECK (status IN ('open', 'resolved')),
  resolved_by  TEXT REFERENCES employees(id),
  shift_id     TEXT NOT NULL REFERENCES shifts(id)
);

CREATE TABLE IF NOT EXISTS equipment (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  location      TEXT NOT NULL,
  status        TEXT NOT NULL,
  last_service  DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS store_rules (
  id     TEXT PRIMARY KEY,
  key    TEXT NOT NULL UNIQUE,
  value  TEXT NOT NULL,
  note   TEXT
);

CREATE TABLE IF NOT EXISTS decisions (
  id           TEXT PRIMARY KEY,
  asked_at     TIMESTAMPTZ NOT NULL,
  employee_id  TEXT NOT NULL REFERENCES employees(id),
  question     TEXT NOT NULL,
  verdict      TEXT NOT NULL CHECK (verdict IN ('ALLOW', 'MANAGER_APPROVAL', 'DENY')),
  rule_keys    JSONB NOT NULL DEFAULT '[]'::jsonb,
  evidence     JSONB NOT NULL DEFAULT '{}'::jsonb,
  trace_ref    TEXT,
  resolved_at  TIMESTAMPTZ,
  note         TEXT
);

CREATE INDEX IF NOT EXISTS idx_shifts_date ON shifts (work_date, kind);
CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents (status);
CREATE INDEX IF NOT EXISTS idx_tasks_shift ON tasks (shift_id);
"""


def build_sql(data, memories, questions):
    out = ["-- Shiftbook -- Mirae Cafe synthetic seed (Postgres / Meko AMP)",
           "-- SYNTHETIC STORE DATA", "BEGIN;", ""]
    for e in data["employees"]:
        out.append(
            "INSERT INTO employees (id, name, role, joined_on, can_close) VALUES "
            f"({sql_escape(e['id'])}, {sql_escape(e['name'])}, {sql_escape(e['role'])}, {sql_escape(e['joined_on'])}, {sql_escape(e['can_close'])}) "
            "ON CONFLICT (id) DO NOTHING;"
        )
    out.append("")
    for s in data["shifts"]:
        out.append(
            "INSERT INTO shifts (id, work_date, kind, employee_id, started_at, ended_at) VALUES "
            f"({sql_escape(s['id'])}, {sql_escape(s['work_date'])}, {sql_escape(s['kind'])}, {sql_escape(s['employee_id'])}, "
            f"{sql_escape(s['started_at'])}, {sql_escape(s['ended_at'])}) ON CONFLICT (id) DO NOTHING;"
        )
    out.append("")
    for t in data["tasks"]:
        out.append(
            "INSERT INTO tasks (id, shift_id, shift_kind, label, done, sort_order) VALUES "
            f"({sql_escape(t['id'])}, {sql_escape(t['shift_id'])}, {sql_escape(t['shift_kind'])}, {sql_escape(t['label'])}, "
            f"{sql_escape(t['done'])}, {sql_escape(t['sort_order'])}) ON CONFLICT (id) DO NOTHING;"
        )
    out.append("")
    for i in data["incidents"]:
        out.append(
            "INSERT INTO incidents (id, occurred_at, category, description, status, resolved_by, shift_id) VALUES "
            f"({sql_escape(i['id'])}, {sql_escape(i['occurred_at'])}, {sql_escape(i['category'])}, {sql_escape(i['description'])}, "
            f"{sql_escape(i['status'])}, {sql_escape(i['resolved_by'])}, {sql_escape(i['shift_id'])}) ON CONFLICT (id) DO NOTHING;"
        )
    out.append("")
    for eq in data["equipment"]:
        out.append(
            "INSERT INTO equipment (id, name, location, status, last_service) VALUES "
            f"({sql_escape(eq['id'])}, {sql_escape(eq['name'])}, {sql_escape(eq['location'])}, {sql_escape(eq['status'])}, {sql_escape(eq['last_service'])}) "
            "ON CONFLICT (id) DO NOTHING;"
        )
    out.append("")
    for r in data["store_rules"]:
        out.append(
            "INSERT INTO store_rules (id, key, value, note) VALUES "
            f"({sql_escape(r['id'])}, {sql_escape(r['key'])}, {sql_escape(r['value'])}, {sql_escape(r['note'])}) ON CONFLICT (id) DO NOTHING;"
        )
    out.append("")
    for d in data["decisions"]:
        out.append(
            "INSERT INTO decisions (id, asked_at, employee_id, question, verdict, rule_keys, evidence, trace_ref, resolved_at) VALUES "
            f"({sql_escape(d['id'])}, {sql_escape(d['asked_at'])}, {sql_escape(d['employee_id'])}, {sql_escape(d['question'])}, "
            f"{sql_escape(d['verdict'])}, {sql_escape(json.dumps(d['rule_keys']))}::jsonb, "
            f"{sql_escape(json.dumps(d['evidence']))}::jsonb, {sql_escape(d['trace_ref'])}, {sql_escape(d['resolved_at'])}) "
            "ON CONFLICT (id) DO NOTHING;"
        )
    out += ["", "COMMIT;", ""]
    return "\n".join(out)


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MEM_DIR.mkdir(parents=True, exist_ok=True)

    shifts = build_shifts()
    shift_lookup = {(s["work_date"], s["kind"]): s["id"] for s in shifts}
    for s in shifts:
        shift_lookup[("__emp__", s["id"])] = s["employee_id"]
    tasks = build_tasks(shifts)
    incidents = build_incidents(shift_lookup)
    # strip helper keys from lookup (not part of output)
    shift_lookup = {(s["work_date"], s["kind"]): s["id"] for s in shifts}

    data = {
        "store": STORE,
        "employees": EMPLOYEES,
        "shifts": shifts,
        "tasks": tasks,
        "incidents": incidents,
        "equipment": EQUIPMENT,
        "store_rules": STORE_RULES,
        "decisions": [{k: v for k, v in d.items() if k != "kind_time"} for d in DECISIONS],
    }

    questions = {
        "generated_from": "Mirae Cafe synthetic store (21 days, 2026-06-01..2026-06-21)",
        "count": len(EVALUATION_QUESTIONS),
        "questions": EVALUATION_QUESTIONS,
    }
    gaps = {"count": len(GAP_QUESTIONS), "questions": GAP_QUESTIONS}
    memories_doc = {
        "store": "Mirae Cafe",
        "synthetic": True,
        "count": len(MEMORIES),
        "promoted_candidates": sum(1 for m in MEMORIES if m["status"] == "promoted"),
        "private_count": sum(1 for m in MEMORIES if m["status"] == "private"),
        "memories": MEMORIES,
    }

    (DATA_DIR / "mirae_cafe_seed.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    (DATA_DIR / "evaluation_questions.json").write_text(json.dumps(questions, ensure_ascii=False, indent=1))
    (DATA_DIR / "gap_questions.json").write_text(json.dumps(gaps, ensure_ascii=False, indent=1))
    (DATA_DIR / "mirae_cafe_schema.sql").write_text(SCHEMA_SQL)
    (DATA_DIR / "mirae_cafe_seed.sql").write_text(build_sql(data, MEMORIES, EVALUATION_QUESTIONS))
    (MEM_DIR / "memories.json").write_text(json.dumps(memories_doc, ensure_ascii=False, indent=1))

    # human-readable index of the seed memories
    lines = ["# Mirae Cafe — seed memories (SYNTHETIC)", "",
             f"{len(MEMORIES)} memories: {memories_doc['promoted_candidates']} promoted candidates, {memories_doc['private_count']} private.", ""]
    for m in MEMORIES:
        badge = "PROMOTED" if m["status"] == "promoted" else "PRIVATE"
        lines.append(f"- **{m['id']} [{badge}]** ({m['created_on']}, {m['author_employee_id']}, {m['claim_type']}) — {m['text']}")
    (MEM_DIR / "memories.md").write_text("\n".join(lines) + "\n")

    print("employees", len(EMPLOYEES), "shifts", len(shifts), "tasks", len(tasks),
          "incidents", len(incidents), "categories", len({i['category'] for i in incidents}),
          "rules", len(STORE_RULES), "decisions", len(DECISIONS),
          "memories", len(MEMORIES), "evaluation", len(EVALUATION_QUESTIONS), "gaps", len(GAP_QUESTIONS))


if __name__ == "__main__":
    main()
