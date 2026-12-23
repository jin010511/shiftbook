"""P4 benchmark — keyword-notes baseline vs Shiftbook on the 15 evaluation questions.

The ContextCon "Show Your Work" theme asks for measured results, not claims.
This harness runs the same synthetic questions through two systems:

* **Baseline** — a keyword notes search a store would run today: every KB
  document block and every memory (private and promoted alike) is scored by
  question-token overlap and the top 3 blocks are returned. No confidence band,
  no gap flag, no rule lookup, no decision, no trace.
* **Shiftbook** — the real router: everyday questions go to Recall
  (context_search + citations + band), sensitive questions go to the Auditor
  (Postgres store_rules + evidence + verdict + trace + artifact). Gap probes
  go through the Gapkeeper.

It also measures the self-learning loop (probe → manager answer → re-probe),
trace completeness, explanation length (2-minute readability) and latency.

Deterministic and offline on FakeMeko; pass ``--meko local`` to run the same
questions against the open-source local Meko server (unlimited quota).

    python -m backend.eval_bench --meko fake  --out docs/results/eval_bench_fake.json
    python -m backend.eval_bench --meko local --out docs/results/eval_bench_local.json
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import time
from pathlib import Path
from typing import Any

from .eval_smoke import _check_source, _memory_fingerprints
from .meko_fake import FakeMeko, _tokens
from .shiftbook import Shiftbook
from .store import JsonStore

APP_DIR = Path(__file__).resolve().parents[1]
KB_DIR = APP_DIR / "kb"
MEMORIES_FILE = APP_DIR / "memories" / "memories.json"

# Expected policy verdicts for the four sensitive evaluation questions.
# Derived from the expected answers (Q03/Q04 "call the manager" → MANAGER_APPROVAL,
# Q05/Q11 "not allowed / do not sell" → DENY) and checked against store_rules.
EXPECTED_VERDICTS = {
    "Q03": "MANAGER_APPROVAL",
    "Q04": "MANAGER_APPROVAL",
    "Q05": "DENY",
    "Q11": "DENY",
}

# One-line manager answers used for the self-learning before/after measurement.
GAP_ANSWERS = {
    "G01": (
        "No — delivery drivers may not use the staff restroom. "
        "Ask them to use the public restroom in the arcade next door."
    ),
    "G03": (
        "Yes — leave a bowl of water by the delivery pick-up shelf "
        "for delivery drivers' dogs."
    ),
}

_WORD_RE = re.compile(r"[A-Za-z0-9가-힣][A-Za-z0-9가-힣'\-]*")


# ---------------------------------------------------------------------------
# Baseline — keyword notes search over the whole store corpus
# ---------------------------------------------------------------------------
def load_corpus(kb_dir: Path | None = None, memories_file: Path | None = None) -> list[dict[str, Any]]:
    """Every KB block + every memory (private and promoted mixed together)."""
    kb_dir = kb_dir or KB_DIR
    chunks: list[dict[str, Any]] = []
    for path in sorted(kb_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
        for block in blocks:
            chunks.append({
                "source": "knowledge", "ref": path.name, "title": path.name, "text": block,
            })
    memories = json.loads((memories_file or MEMORIES_FILE).read_text(encoding="utf-8"))["memories"]
    for m in memories:
        chunks.append({
            "source": "memory", "ref": m["id"], "title": f"Memory {m['id']}", "text": m["text"],
        })
    return chunks


def baseline_search(
    chunks: list[dict[str, Any]], question: str, top_k: int = 3
) -> list[dict[str, Any]]:
    """Plain token-overlap ranking — what a keyword notes box returns."""
    q_tokens = _tokens(question)
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, chunk in enumerate(chunks):
        if not q_tokens:
            continue
        overlap = len(q_tokens & _tokens(chunk["text"]))
        if overlap == 0:
            continue
        scored.append((overlap / len(q_tokens), idx, chunk))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [
        {**chunk, "score": round(score, 4)}
        for score, _idx, chunk in scored[:top_k]
    ]


def _baseline_expected_found(
    expected: list[dict[str, str]], results: list[dict[str, Any]]
) -> int:
    found = 0
    for e in expected:
        if any(c["ref"] == e["ref"] for c in results):
            found += 1
    return found


# ---------------------------------------------------------------------------
# Explanation readability (the "2-minute test" proxy)
# ---------------------------------------------------------------------------
def _syllables(word: str) -> int:
    groups = re.findall(r"[aeiouy]+", word.lower())
    return max(1, len(groups))


def reading_stats(explanation: list[str] | str) -> dict[str, Any]:
    """Sentence count, words and reading time at 200 wpm + Flesch reading ease."""
    sentences = [s.strip() for s in (explanation if isinstance(explanation, list) else [explanation]) if str(s).strip()]
    text = " ".join(str(s) for s in sentences)
    words = _WORD_RE.findall(text)
    n_sent = max(1, len(sentences))
    n_words = max(1, len(words))
    syllables = sum(_syllables(w) for w in words)
    flesch = 206.835 - 1.015 * (n_words / n_sent) - 84.6 * (syllables / n_words)
    return {
        "sentences": len(sentences),
        "words": len(words),
        "read_time_sec": round(len(words) / 200 * 60, 1),
        "flesch_reading_ease": round(flesch, 1),
    }


# ---------------------------------------------------------------------------
# Benchmark
# ---------------------------------------------------------------------------
def run_benchmark(
    meko: Any,
    store: JsonStore | None = None,
    *,
    employee_id: str = "E09",
    top_k: int = 3,
    limit: int = 6,
    resolve_gaps: bool = True,
) -> dict[str, Any]:
    store = store or JsonStore.load()
    sb = Shiftbook(meko, store)
    questions = json.loads((APP_DIR / "data" / "evaluation_questions.json").read_text(encoding="utf-8"))["questions"]
    gap_questions = json.loads((APP_DIR / "data" / "gap_questions.json").read_text(encoding="utf-8"))["questions"]
    chunks = load_corpus()
    mem_fp = _memory_fingerprints()

    rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    runtime_cards: list[dict[str, Any]] = []
    explanation_stats: list[dict[str, Any]] = []

    for q in questions:
        expected = [e for e in q["expected_sources"] if e["type"] in ("knowledge", "memory")]
        # --- baseline ---
        base = baseline_search(chunks, q["question"], top_k=top_k)
        base_found = _baseline_expected_found(expected, base)
        base_any = base_found >= 1
        base_all = base_found == len(expected) and len(expected) > 0

        # --- Shiftbook ---
        t0 = time.perf_counter()
        out = sb.ask(q["question"], employee_id)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
        latencies.append(elapsed_ms)
        route = out["route"]
        if route == "auditor":
            card = out["decision_card"]
            citations = (card.get("evidence") or {}).get("citations", [])
            band = (card.get("evidence") or {}).get("band")
            explanation = out.get("explanation") or []
            runtime_cards.append(card)
        else:
            card = out["answer_card"]
            citations = card.get("citations", [])
            band = card.get("band")
            explanation = None

        sb_hits = [e for e in q["expected_sources"] if _check_source(e, citations, mem_fp)]
        sb_top_cits = citations[:top_k]
        sb_top_hits = [e for e in q["expected_sources"] if _check_source(e, sb_top_cits, mem_fp)]
        sb_any_top = any(e["type"] != "rule" for e in sb_top_hits) if sb_top_hits else False
        expected_all = [e for e in q["expected_sources"] if e["type"] != "rule"]
        sb_all = all(_check_source(e, citations, mem_fp) for e in expected_all) if expected_all else False

        row: dict[str, Any] = {
            "id": q["id"],
            "question": q["question"],
            "sensitive": bool(q["sensitive"]),
            "expected_sources": [f"{e['type']}:{e['ref']}" for e in q["expected_sources"]],
            "baseline_any_expected_top3": base_any,
            "baseline_all_expected_top3": base_all,
            "baseline_top": [f"{c['source']}:{c['ref']}({c['score']})" for c in base],
            "shiftbook_route": route,
            "shiftbook_band": band,
            "shiftbook_expected_hits": len(sb_hits),
            "shiftbook_expected_total": len(expected_all),
            "shiftbook_any_expected_top3": bool(sb_any_top),
            "shiftbook_all_expected": bool(sb_all),
            "shiftbook_citations": len(citations),
            "shiftbook_top": [
                f"{c.get('source')}:{c.get('ref')}({round(c['score'], 3) if c.get('score') is not None else None})"
                for c in citations[:3]
            ],
            "latency_ms": elapsed_ms,
        }

        if q["id"] in EXPECTED_VERDICTS:
            expected_verdict = EXPECTED_VERDICTS[q["id"]]
            verdict = card.get("verdict") if route == "auditor" else None
            rule_keys = card.get("rule_keys") if route == "auditor" else []
            row["expected_verdict"] = expected_verdict
            row["shiftbook_verdict"] = verdict
            row["shiftbook_verdict_correct"] = verdict == expected_verdict
            row["shiftbook_rule_keys"] = rule_keys
            row["baseline_verdict"] = None  # baseline has no policy layer at all
            if explanation:
                explanation_stats.append(reading_stats(explanation))
        rows.append(row)

    # --- gap probes (known-unknown questions) --------------------------------
    gap_conv = sb.conversation("gapkeeper", "Shiftbook — benchmark gaps", "bench-gaps")
    probe_before = sb.gapkeeper.probe([g["question"] for g in gap_questions], gap_conv)
    readings_before = {x["question"]: x for x in probe_before["gaps"] + probe_before["answered"]}
    gap_rows = []
    for g in gap_questions:
        r = readings_before.get(g["question"], {})
        base = baseline_search(chunks, g["question"], top_k=top_k)
        gap_rows.append({
            "id": g["id"],
            "question": g["question"],
            "shiftbook_band": r.get("band") or "Low",
            "shiftbook_score": r.get("score"),
            "shiftbook_flagged_open": (r.get("band") or "Low") == "Low",
            "baseline_top": [f"{c['source']}:{c['ref']}({c['score']})" for c in base],
            "baseline_returns_a_note": bool(base),
        })

    after_rows: list[dict[str, Any]] = []
    probe_after_summary = None
    if resolve_gaps:
        for gr in gap_rows:
            if gr["shiftbook_flagged_open"] and gr["id"] in GAP_ANSWERS:
                answered = sb.gapkeeper.add_answer(gap_conv, GAP_ANSWERS[gr["id"]], "E01")
                after = sb.gapkeeper.verify_question(gap_conv, gr["question"])
                after_rows.append({
                    "id": gr["id"],
                    "question": gr["question"],
                    "before_band": gr["shiftbook_band"],
                    "before_score": gr["shiftbook_score"],
                    "answer": GAP_ANSWERS[gr["id"]],
                    "memory_id": answered.get("memory_id"),
                    "promoted": answered.get("promoted"),
                    "after_band": after["band"],
                    "after_score": after["score"],
                })
        probe_after = sb.gapkeeper.probe([g["question"] for g in gap_questions], gap_conv)
        readings_after = {x["question"]: x for x in probe_after["gaps"] + probe_after["answered"]}
        probe_after_summary = {
            "open_gaps_before": probe_before["gap_count"],
            "open_gaps_after": probe_after["gap_count"],
            "bands_after": {g["question"]: (readings_after.get(g["question"]) or {}).get("band") for g in gap_questions},
        }

    # --- trace completeness ---------------------------------------------------
    decisions = store.decisions()
    trace_ref_decisions = [d for d in decisions if d.get("trace_ref")]
    trace_complete = [
        c for c in runtime_cards
        if c.get("trace_ref") and c.get("artifact_hash") and (c.get("rule_keys") or [])
        and len(c.get("trace") or []) >= 5
    ]
    trace_steps = [len(c.get("trace") or []) for c in runtime_cards]
    tools_used = sorted({s.get("tool") for c in runtime_cards for s in (c.get("trace") or [])})
    trace_ms = [sum(int(s.get("duration_ms") or 0) for s in (c.get("trace") or [])) for c in runtime_cards]

    # --- aggregate --------------------------------------------------------------
    n = len(rows)
    sensitive_rows = [r for r in rows if r["id"] in EXPECTED_VERDICTS]
    bands: dict[str, int] = {}
    for r in rows:
        b = r.get("shiftbook_band") or "Low"
        bands[b] = bands.get(b, 0) + 1

    summary = {
        "questions": n,
        "baseline_any_expected_top3": sum(1 for r in rows if r["baseline_any_expected_top3"]),
        "baseline_all_expected_top3": sum(1 for r in rows if r["baseline_all_expected_top3"]),
        "shiftbook_any_expected_top3": sum(1 for r in rows if r["shiftbook_any_expected_top3"]),
        "shiftbook_all_expected": sum(1 for r in rows if r["shiftbook_all_expected"]),
        "shiftbook_answers_with_citation": sum(1 for r in rows if r["shiftbook_citations"] > 0),
        "shiftbook_bands": bands,
        "sensitive_questions": len(sensitive_rows),
        "shiftbook_policy_verdicts_correct": sum(1 for r in sensitive_rows if r.get("shiftbook_verdict_correct")),
        "shiftbook_policy_rules_cited": sum(1 for r in sensitive_rows if r.get("shiftbook_rule_keys")),
        "baseline_policy_verdicts": sum(1 for r in sensitive_rows if r.get("baseline_verdict")),
        "gap_probes": len(gap_rows),
        "shiftbook_gap_open_flagged": sum(1 for g in gap_rows if g["shiftbook_flagged_open"]),
        "baseline_gap_open_flagged": 0,  # baseline has no confidence / gap notion
        "decisions_total": len(decisions),
        "decisions_with_trace_ref": len(trace_ref_decisions),
        "runtime_decisions": len(runtime_cards),
        "runtime_decisions_full_trace": len(trace_complete),
        "trace_steps_median": statistics.median(trace_steps) if trace_steps else 0,
        "trace_tools": tools_used,
        "trace_internal_ms_median": statistics.median(trace_ms) if trace_ms else 0,
        "latency_ms_median": round(statistics.median(latencies), 2) if latencies else 0,
        "latency_ms_p95": round(sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)], 2) if latencies else 0,
        "explanation_sentences_mean": round(statistics.mean([e["sentences"] for e in explanation_stats]), 1) if explanation_stats else 0,
        "explanation_words_mean": round(statistics.mean([e["words"] for e in explanation_stats]), 1) if explanation_stats else 0,
        "explanation_read_time_sec_mean": round(statistics.mean([e["read_time_sec"] for e in explanation_stats]), 1) if explanation_stats else 0,
        "explanation_flesch_ease_mean": round(statistics.mean([e["flesch_reading_ease"] for e in explanation_stats]), 1) if explanation_stats else 0,
    }
    if resolve_gaps and probe_after_summary is not None:
        summary["self_learning"] = {
            "open_gaps_before": probe_after_summary["open_gaps_before"],
            "open_gaps_after": probe_after_summary["open_gaps_after"],
            "resolved": len(after_rows),
            "bands_after": probe_after_summary["bands_after"],
        }

    return {
        **summary,
        "rows": rows,
        "gap_rows": gap_rows,
        "self_learning_rows": after_rows,
        "explanation_stats": explanation_stats,
    }


def _format_summary(result: dict[str, Any]) -> str:
    keys = [
        "questions", "baseline_any_expected_top3", "shiftbook_any_expected_top3",
        "baseline_all_expected_top3", "shiftbook_all_expected", "shiftbook_answers_with_citation",
        "shiftbook_bands", "sensitive_questions", "shiftbook_policy_verdicts_correct",
        "baseline_policy_verdicts", "gap_probes", "shiftbook_gap_open_flagged", "baseline_gap_open_flagged",
        "decisions_total", "decisions_with_trace_ref", "runtime_decisions_full_trace",
        "trace_steps_median", "latency_ms_median", "explanation_sentences_mean",
        "explanation_words_mean", "explanation_read_time_sec_mean", "explanation_flesch_ease_mean",
    ]
    lines = [f"{k}: {result[k]}" for k in keys if k in result]
    if "self_learning" in result:
        lines.append(f"self_learning: {result['self_learning']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="backend.eval_bench")
    ap.add_argument("--meko", choices=["fake", "local", "cloud"], default="fake")
    ap.add_argument("--out", default="")
    ap.add_argument("--resolve-gaps", dest="resolve_gaps", action="store_true", default=None,
                    help="write manager gap answers in the self-learning loop (default: on for fake, off for local/cloud)")
    ap.add_argument("--no-resolve-gaps", dest="resolve_gaps", action="store_false",
                    help="read-only run: do not write gap answers")
    args = ap.parse_args(argv)

    if args.meko == "fake":
        meko = FakeMeko()
    elif args.meko == "local":
        from .meko_mcp import from_env

        meko = from_env("local")
    else:
        from .meko_mcp import from_env

        meko = from_env("cloud")
    resolve_gaps = (args.meko == "fake") if args.resolve_gaps is None else args.resolve_gaps

    result = run_benchmark(meko, JsonStore.load(), resolve_gaps=resolve_gaps)
    result["meko"] = args.meko
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(_format_summary(result))
    if result.get("self_learning_rows"):
        print("\nSelf-learning before → after:")
        for r in result["self_learning_rows"]:
            print(f"  {r['id']} {r['before_band']} ({r['before_score']}) → {r['after_band']} ({r['after_score']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
