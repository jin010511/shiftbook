"""P1 context_search smoke test with the 15 evaluation questions.

Runs each question through Recall (context_search only — no conversations or
memories are written) and checks whether an expected source appears in the
returned citations. Designed for the local open-source Meko server; on Cloud
it would consume 15 context searches of the one-time Free allowance.

    python -m backend.eval_smoke --meko local
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from .meko_mcp import from_env
from .shiftbook import Shiftbook
from .store import JsonStore

APP_DIR = Path(__file__).resolve().parents[1]


def _norm(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9가-힣 ]+", " ", text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _memory_fingerprints(limit_words: int = 5) -> dict[str, str]:
    doc = json.loads((APP_DIR / "memories" / "memories.json").read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for m in doc["memories"]:
        words = _norm(m["text"]).split()
        out[m["id"]] = " ".join(words[:limit_words])
    return out


def _check_source(expected: dict[str, str], citations: list[dict[str, Any]], mem_fp: dict[str, str]) -> bool:
    if expected["type"] == "knowledge":
        wanted = expected["ref"].lower().replace(".md", "")
        for c in citations:
            title = (c.get("title") or "").lower()
            if wanted in title:
                return True
        return False
    if expected["type"] == "memory":
        fp = mem_fp.get(expected["ref"], "")
        for c in citations:
            if fp and fp in _norm(c.get("text", "")):
                return True
        return False
    if expected["type"] == "rule":
        # rules are checked by the Auditor's policy engine, not by context_search
        return True
    return False


def run_eval(meko, store: JsonStore, limit: int = 6) -> dict[str, Any]:
    sb = Shiftbook(meko, store)
    conv = sb.conversation("recall", "Shiftbook — eval smoke", "eval-smoke")
    questions = json.loads((APP_DIR / "data" / "evaluation_questions.json").read_text(encoding="utf-8"))["questions"]
    mem_fp = _memory_fingerprints()
    rows = []
    for q in questions:
        card = sb.recall.ask(q["question"], "E09", conv, limit=limit)
        cits = card["citations"]
        hits = [e for e in q["expected_sources"] if _check_source(e, cits, mem_fp)]
        rows.append({
            "id": q["id"],
            "question": q["question"],
            "band": card["band"],
            "score": card["score"],
            "top": [(c["source"], c["title"], round(c["score"], 3) if c["score"] is not None else None) for c in cits[:3]],
            "expected_hits": len(hits),
            "expected_total": len([e for e in q["expected_sources"] if e["type"] != "rule"]),
        })
    source_hits = sum(1 for r in rows if r["expected_hits"] >= 1)
    full_hits = sum(1 for r in rows if r["expected_hits"] >= r["expected_total"] and r["expected_total"] > 0)
    bands = {}
    for r in rows:
        bands[r["band"]] = bands.get(r["band"], 0) + 1
    return {
        "questions": len(rows),
        "any_expected_source_hit": source_hits,
        "all_expected_sources_hit": full_hits,
        "bands": bands,
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="backend.eval_smoke")
    ap.add_argument("--meko", choices=["local", "cloud", "fake"], default="local")
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    if args.meko == "fake":
        from .meko_fake import FakeMeko

        meko = FakeMeko()
    else:
        meko = from_env(args.meko)
    result = run_eval(meko, JsonStore.load())
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps({k: result[k] for k in ("questions", "any_expected_source_hit", "all_expected_sources_hit", "bands")}, ensure_ascii=False))
    for r in result["rows"]:
        print(f"{r['id']} [{r['band']:<4}] hits {r['expected_hits']}/{r['expected_total']}  top={r['top'][:2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
