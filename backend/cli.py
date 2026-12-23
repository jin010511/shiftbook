"""Shiftbook CLI — run the demo scenes without a UI.

    python -m backend.cli demo                        # offline (FakeMeko, no network, no quota)
    python -m backend.cli demo --meko local           # real local Meko (MEKO_LOCAL_TOKEN + MEKO_DATAPACK_ID)
    python -m backend.cli demo --meko local --seed    # seed KB/memories into local Meko first
    python -m backend.cli ask "The walk-in chiller is beeping three times. What should I do?" --employee E09
    python -m backend.cli report --out audit-report.md     # Markdown audit report from the audit log + traces

Environment for real Meko:
    MEKO_MODE=cloud|local  MEKO_DATAPACK_ID=<uuid>  MEKO_API_KEY / MEKO_LOCAL_TOKEN (vault secrets)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .meko_fake import FakeMeko
from .meko_mcp import MekoError, from_env
from .shiftbook import Shiftbook
from .store import JsonStore

APP_DIR = Path(__file__).resolve().parents[1]


def load_client(mode: str):
    if mode == "fake":
        return FakeMeko()
    if mode == "local":
        os.environ.setdefault("MEKO_MODE", "local")
        return from_env("local")
    if mode == "cloud":
        os.environ.setdefault("MEKO_MODE", "cloud")
        return from_env("cloud")
    raise ValueError(f"unknown meko mode: {mode}")


def cmd_ask(args) -> int:
    store = JsonStore.load()
    meko = load_client(args.meko)
    sb = Shiftbook(meko, store)
    result = sb.ask(args.question, args.employee)
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return 0


def cmd_demo(args) -> int:
    store = JsonStore.load()
    meko = load_client(args.meko)
    sb = Shiftbook(meko, store)
    out: dict = {}

    # Scene 1 — Ask (Recall)
    r1 = sb.ask("The walk-in chiller is beeping three times. What should I do?", "E09")
    card1 = r1.get("answer_card", {})
    out["scene1_recall"] = {
        "route": r1["route"],
        "band": card1.get("band"),
        "citations": [(c["source"], c["ref"], c["title"], c["score"]) for c in card1.get("citations", [])[:4]],
        "answer": (card1.get("answer") or "")[:300],
    }

    # Scene 2 — Decision & Audit
    r2 = sb.ask("A customer wants a refund for an opened cake box. Can I approve it?", "E09")
    d2 = r2.get("decision_card", {})
    out["scene2_decision"] = {
        "route": r2["route"], "verdict": d2.get("verdict"), "rule_keys": d2.get("rule_keys"),
        "trace_ref": d2.get("trace_ref"), "artifact_hash": d2.get("artifact_hash"),
        "explain": r2.get("explanation"),
    }

    # Scene 3 — Debrief → Handover
    r3 = sb.close_shift(
        "SH-021-CLOSE", "E04",
        {
            "Any problems this shift?": "Oven timer beeped at 16:30, reset with a 3-second hold.",
            "Anything new you learned?": "When the left oven tray sticks, lift the right edge first.",
            "What should the next shift know?": "Mop the kitchen was not finished; handheld vacuum battery still charging.",
            "Any tasks left undone?": "Mop kitchen and turn off hot water boiler.",
        },
        gap_questions=["Can delivery drivers use the staff restroom?", "What should we do with an unclaimed delivery order after closing?"],
    )
    out["scene3_handover"] = {
        "debrief_memory_id": r3["debrief"].get("memory_id"),
        "artifact_filename": r3["handover"]["filename"],
        "artifact_hash": r3["handover"]["content_hash"],
        "band": r3["handover"]["band"],
        "preview": r3["handover"]["brief_markdown"][:500],
    }

    # Scene 4 — Gap Radar (probe → answer → verify)
    gaps = json.loads((APP_DIR / "data" / "gap_questions.json").read_text(encoding="utf-8"))["questions"]
    gap_conv = sb.conversation("gapkeeper", "Shiftbook — Gap Radar", "gapkeeper-main")
    probe_before = sb.gapkeeper.probe([g["question"] for g in gaps], gap_conv)
    first_gap = probe_before["gaps"][0]["question"] if probe_before["gaps"] else None
    if first_gap:
        ans = sb.gapkeeper.add_answer(gap_conv, f"Rule for gap question '{first_gap}': ask the manager first; do not let delivery drivers use the staff restroom.", "E01")
        after = sb.gapkeeper.verify_question(gap_conv, first_gap)
        before_band = next(g["band"] for g in probe_before["gaps"] if g["question"] == first_gap)
        out["scene4_gap_radar"] = {
            "probe_count": probe_before["probe_count"], "gaps_before": probe_before["gap_count"],
            "first_gap": first_gap, "before_band": before_band, "after_band": after["band"],
            "after_score": after["score"], "answer_memory_id": ans["memory_id"], "promoted": ans["promoted"],
        }
    else:
        out["scene4_gap_radar"] = {"probe_count": probe_before["probe_count"], "gaps_before": 0}

    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


def cmd_status(args) -> int:
    store = JsonStore.load()
    print(json.dumps({"store": store.summary()}, ensure_ascii=False, indent=1))
    return 0


def cmd_report(args) -> int:
    """Render the Markdown audit report (same endpoint as /api/audit/report)."""
    from fastapi.testclient import TestClient

    from .api import create_app

    app = create_app(meko_mode=args.meko)
    with TestClient(app) as client:
        res = client.get("/api/audit/report")
    res.raise_for_status()
    if args.out:
        Path(args.out).write_text(res.text, encoding="utf-8")
        print(f"wrote {args.out} ({len(res.text)} chars)")
    else:
        print(res.text)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shiftbook")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_demo = sub.add_parser("demo", help="run the four demo scenes")
    p_demo.add_argument("--meko", choices=["fake", "local", "cloud"], default="fake")
    p_demo.set_defaults(func=cmd_demo)

    p_ask = sub.add_parser("ask", help="ask one question through the Shiftbook router")
    p_ask.add_argument("question")
    p_ask.add_argument("--employee", default="E09")
    p_ask.add_argument("--meko", choices=["fake", "local", "cloud"], default="fake")
    p_ask.set_defaults(func=cmd_ask)

    p_status = sub.add_parser("status", help="show the synthetic store summary")
    p_status.set_defaults(func=cmd_status)

    p_report = sub.add_parser("report", help="render the Markdown audit report from the audit log + traces")
    p_report.add_argument("--meko", choices=["fake", "local", "cloud"], default="fake")
    p_report.add_argument("--out", default="", help="write the report to this file instead of stdout")
    p_report.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except MekoError as exc:
        print(f"Meko error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
