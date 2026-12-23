"""Audit report generator — turns audit data and decision traces into Markdown.

The ContextCon "Show Your Work" theme expects an audit report built from trace
data, not typed by hand. This module renders the same data that powers the
Audit & Learnings tab (``GET /api/audit``) plus the runtime decision cards
(their trace steps and artifact hash) into a single downloadable document:

    GET /api/audit/report              -> text/markdown (attachment)
    python -m backend.cli report --out audit-report.md
"""
from __future__ import annotations

import json
from typing import Any, Optional

SYNTHETIC_NOTICE = (
    "SYNTHETIC DEMO DATA — Mirae Café, its people, incidents and rules are "
    "fictional. No real brand, store or person."
)


def _cell(value: Any) -> str:
    """Make a value safe inside a Markdown table cell."""
    text = "" if value is None else str(value)
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").strip()


def _short(value: Any, limit: int = 110) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True) if not isinstance(value, str) else value
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _trace_rows(trace: list[dict[str, Any]]) -> list[str]:
    rows = ["| # | Agent | Tool | Result | ms |", "|---:|---|---|---|---:|"]
    for step in trace or []:
        rows.append(
            "| {seq} | {agent} | `{tool}` | `{result}` | {ms} |".format(
                seq=step.get("seq", ""),
                agent=_cell(step.get("agent")),
                tool=_cell(step.get("tool")),
                result=_cell(_short(step.get("result"))),
                ms=step.get("duration_ms", 0),
            )
        )
    return rows


def build_audit_markdown(
    audit: dict[str, Any],
    *,
    meta: Optional[dict[str, Any]] = None,
    cards: Optional[list[dict[str, Any]]] = None,
) -> str:
    """Render the audit payload + runtime decision cards as Markdown."""
    meta = meta or {}
    cards = cards or []
    cards_by_id = {c.get("id"): c for c in cards if c.get("id")}
    stats = audit.get("stats") or {}
    decisions = audit.get("decisions") or []
    learnings = audit.get("learnings") or []
    private_memories = audit.get("private_memories") or []
    events = audit.get("events") or []
    role_counts = audit.get("role_counts") or {}

    traced = sum(1 for d in decisions if d.get("trace_ref"))
    full_trace = sum(
        1 for c in cards
        if c.get("trace_ref") and c.get("artifact_hash") and c.get("rule_keys") and len(c.get("trace") or []) >= 5
    )

    lines: list[str] = []
    lines.append("# Shiftbook — Audit Report")
    lines.append("")
    lines.append(
        "> Generated {at} · Shiftbook {version} · Meko mode: {mode} · datapack `{datapack}` · demo date {demo}".format(
            at=meta.get("generated_at", ""),
            version=meta.get("version", ""),
            mode=meta.get("meko_mode", ""),
            datapack=meta.get("datapack", "shiftbook-mirae (synthetic)"),
            demo=meta.get("demo_date", ""),
        )
    )
    lines.append(f"> {SYNTHETIC_NOTICE}")
    lines.append("")
    lines.append(
        "This report is generated from the store's audit log and decision traces. "
        "Every verdict lists the store rules that decided it, the Meko evidence it used "
        "and the `trace_ref` that links the decision back to its conversation turn and "
        "decision-card artifact."
    )
    lines.append("")

    # 1 — summary -------------------------------------------------------------
    lines.append("## 1. Summary")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---:|")
    lines.append(f"| Decisions in the log | {stats.get('decisions', len(decisions))} |")
    lines.append(f"| Decisions with a trace reference | {traced} / {len(decisions)} |")
    lines.append(f"| Runtime decision cards with a full trace (≥5 steps, trace ref, artifact hash, rule keys) | {full_trace} / {len(cards)} |")
    lines.append(f"| Decisions approved by the manager | {stats.get('decisions_approved', 0)} |")
    lines.append(f"| Promoted Learnings | {stats.get('learnings', len(learnings))} |")
    lines.append(f"| Private memories (not shared) | {stats.get('memories_private', len(private_memories))} |")
    lines.append(f"| Handoff briefs generated | {stats.get('handovers', 0)} |")
    lines.append(f"| Handoff briefs acknowledged by the next shift | {stats.get('handovers_acknowledged', 0)} |")
    lines.append(f"| Gaps open / resolved | {stats.get('gaps_open', 0)} / {stats.get('gaps_resolved', 0)} |")
    lines.append(f"| Audit events (total) | {audit.get('count', len(events))} |")
    lines.append("")
    lines.append(
        "Events by role: manager {m} · staff {s} · new hire {n}".format(
            m=role_counts.get("manager", 0),
            s=role_counts.get("staff", 0),
            n=role_counts.get("new_hire", 0),
        )
    )
    lines.append("")

    # 2 — decision log --------------------------------------------------------
    lines.append("## 2. Decision log")
    lines.append("")
    if decisions:
        lines.append("| ID | Asked at | Asked by | Verdict | Rules that decided it | Trace ref | Status | Note |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for d in decisions:
            rule_keys = d.get("rule_keys") or []
            status = "approved" if d.get("resolved_at") else "open"
            lines.append(
                "| {id} | {at} | {who} | **{verdict}** | {rules} | `{ref}` | {status} | {note} |".format(
                    id=_cell(d.get("id")),
                    at=_cell(d.get("asked_at")),
                    who=_cell(d.get("employee_name") or d.get("employee_id")),
                    verdict=_cell(d.get("verdict")),
                    rules=_cell(", ".join(f"`{k}`" for k in rule_keys) or "—"),
                    ref=_cell(d.get("trace_ref") or "—"),
                    status=status,
                    note=_cell(d.get("note") or ""),
                )
            )
    else:
        lines.append("_No decisions recorded._")
    lines.append("")

    # 3 — decision traces (runtime cards) -------------------------------------
    lines.append("## 3. Decision traces (runtime cards)")
    lines.append("")
    if cards:
        for card in cards:
            lines.append(
                "### {id} — {verdict} — {question}".format(
                    id=card.get("id", ""),
                    verdict=card.get("verdict", ""),
                    question=_cell(card.get("question", "")),
                )
            )
            lines.append("")
            lines.append(
                "- Asked by **{who}** at {at}".format(
                    who=card.get("employee_name") or card.get("employee_id", ""),
                    at=card.get("asked_at", ""),
                )
            )
            rules = card.get("rules") or []
            rule_text = ", ".join(
                "`{k}` = `{v}`".format(k=r.get("key"), v=r.get("value")) for r in rules
            ) or ", ".join(f"`{k}`" for k in (card.get("rule_keys") or [])) or "—"
            lines.append(f"- Rules that decided it: {rule_text}")
            lines.append(
                "- Trace ref `{ref}` · artifact `{art}` · {n} steps".format(
                    ref=card.get("trace_ref") or "—",
                    art=(card.get("artifact_hash") or "—")[:16] + ("…" if card.get("artifact_hash") else ""),
                    n=len(card.get("trace") or []),
                )
            )
            lines.append("")
            lines.extend(_trace_rows(card.get("trace") or []))
            lines.append("")
            explanation = card.get("explanation")
            if explanation:
                lines.append("**2-minute explanation**")
                lines.append("")
                for sentence in explanation:
                    lines.append(f"- {_cell(sentence)}")
                lines.append("")
    else:
        lines.append("_No runtime decision cards yet — run a decision from the Decision & Explain tab._")
    lines.append("")

    # 4 — learnings -------------------------------------------------------------
    lines.append("## 4. Promoted Learnings (shared knowledge)")
    lines.append("")
    if learnings:
        lines.append("| Date | Author | Type | Learning |")
        lines.append("|---|---|---|---|")
        for m in learnings:
            lines.append(
                "| {date} | {author} | {ctype} | {text} |".format(
                    date=_cell(m.get("promoted_on") or m.get("date") or ""),
                    author=_cell(m.get("author_name") or m.get("author_id") or ""),
                    ctype=_cell(m.get("claim_type") or ""),
                    text=_cell(m.get("text") or ""),
                )
            )
    else:
        lines.append("_No promoted Learnings yet._")
    lines.append("")

    # 5 — private memories --------------------------------------------------------
    lines.append("## 5. Private memories (not shared)")
    lines.append("")
    if private_memories:
        lines.append("| Date | Author | Type | Text |")
        lines.append("|---|---|---|---|")
        for m in private_memories:
            lines.append(
                "| {date} | {author} | {ctype} | {text} |".format(
                    date=_cell(m.get("date") or ""),
                    author=_cell(m.get("author_name") or m.get("author_id") or ""),
                    ctype=_cell(m.get("claim_type") or ""),
                    text=_cell(m.get("text") or ""),
                )
            )
    else:
        lines.append("_No private memories._")
    lines.append("")

    # 6 — handoff briefs ------------------------------------------------------------
    handovers = [e for e in events if e.get("type") in ("handover", "handover_ack")]
    lines.append("## 6. Handoff briefs")
    lines.append("")
    if handovers:
        lines.append("| At | Shift | Event | Detail |")
        lines.append("|---|---|---|---|")
        for e in sorted(handovers, key=lambda x: x.get("at") or ""):
            lines.append(
                "| {at} | {sid} | {title} | {text} |".format(
                    at=_cell(e.get("at") or ""),
                    sid=_cell(e.get("id") or ""),
                    title=_cell(e.get("title") or ""),
                    text=_cell(e.get("text") or e.get("content_hash") or ""),
                )
            )
    else:
        lines.append("_No handoff briefs generated in this session._")
    lines.append("")

    # 7 — gap answers ---------------------------------------------------------------
    gap_events = [e for e in events if e.get("type") == "gap_resolved"]
    lines.append("## 7. Gap answers (self-learning loop)")
    lines.append("")
    if gap_events:
        lines.append("| Gap | Question | Manager answer | Before | After |")
        lines.append("|---|---|---|---|---|")
        for e in gap_events:
            before = e.get("before") or {}
            after = e.get("after") or {}
            lines.append(
                "| {gid} | {q} | {text} | {bb} ({bs}) | {ab} ({asc}) |".format(
                    gid=_cell(e.get("gap_id") or e.get("id")),
                    q=_cell((e.get("title") or "").replace("Gap answered — ", "")),
                    text=_cell(e.get("text") or ""),
                    bb=_cell(before.get("band")),
                    bs=_cell(round(before["score"], 3) if isinstance(before.get("score"), (int, float)) else before.get("score")),
                    ab=_cell(after.get("band")),
                    asc=_cell(round(after["score"], 3) if isinstance(after.get("score"), (int, float)) else after.get("score")),
                )
            )
    else:
        lines.append("_No gaps answered in this session._")
    lines.append("")

    # 8 — audit events ---------------------------------------------------------------
    lines.append("## 8. Audit event timeline")
    lines.append("")
    if events:
        lines.append("| At | Type | Who | Title |")
        lines.append("|---|---|---|---|")
        for e in events:
            lines.append(
                "| {at} | {t} | {who} | {title} |".format(
                    at=_cell(e.get("at") or ""),
                    t=_cell(e.get("type") or ""),
                    who=_cell(e.get("employee_name") or e.get("employee_id") or ""),
                    title=_cell(e.get("title") or ""),
                )
            )
    else:
        lines.append("_No audit events._")
    lines.append("")
    lines.append("---")
    lines.append("_Generated by Shiftbook — every line above comes from the store's postgres rules, Meko evidence and decision traces._")
    lines.append("")
    return "\n".join(lines)
