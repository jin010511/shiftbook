"""Handover — writes the Handoff Brief that the next shift inherits.

Inputs: Postgres (undone tasks, open incidents, roster) + Meko context_search.
Output: a Markdown brief stored as a Meko artifact (artifact_put) so the next
shift's agent can retrieve it whole.
"""
from __future__ import annotations

import base64
from datetime import date
from typing import Any, Optional

from ..meko_results import Citation, citations_to_dicts, normalize_context_search

_KIND_ORDER = {"open": 0, "close": 1}
_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _pretty_date(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
        return f"{_DAYS[d.weekday()]} {d.day} {_MONTHS[d.month - 1]} {d.year}"
    except ValueError:
        return iso


class HandoverAgent:
    agent_id = "handover"

    def __init__(self, meko: Any, store: Any):
        self.meko = meko
        self.store = store

    def next_shift(self, shift_id: str) -> Optional[dict[str, Any]]:
        shifts = sorted(
            self.store.shifts(), key=lambda s: (s["work_date"], _KIND_ORDER.get(s["kind"], 9))
        )
        for i, s in enumerate(shifts):
            if s["id"] == shift_id and i + 1 < len(shifts):
                return shifts[i + 1]
        return None

    def build_brief(
        self,
        shift_id: str,
        conversation_id: str,
        gap_questions: Optional[list[str]] = None,
        agent_id: Optional[str] = None,
        limit: int = 6,
        extra_lessons: Optional[list[Any]] = None,
    ) -> dict[str, Any]:
        """Build the brief from open tasks/incidents + Meko context.

        ``extra_lessons`` lets the caller prepend lessons recorded in this
        shift's debrief (a memory that was just added and may not rank in the
        context_search query built from the open items).
        """
        shift = self.store.shift(shift_id)
        if shift is None:
            raise ValueError(f"unknown shift_id: {shift_id}")
        agent_id = agent_id or self.agent_id
        employee_name = self.store.employee_name(shift["employee_id"])
        undone = self.store.undone_tasks(shift_id)
        open_incidents = self.store.open_incidents()
        next_shift = self.next_shift(shift_id)

        query_bits = [t["label"] for t in undone] + [i["description"] for i in open_incidents]
        query = " ".join(query_bits).strip() or (
            f"open items, warnings and new lessons for the next shift after {shift['work_date']} {shift['kind']}"
        )
        raw = self.meko.context_search(
            query[:400], agent_id=agent_id, conversation_id=conversation_id, limit=limit
        )
        norm = normalize_context_search(raw)
        lessons: list[Citation] = list(norm["citations"][:3])
        if extra_lessons:
            seen = {c.text.strip() for c in lessons}
            for item in extra_lessons:
                c = item if isinstance(item, Citation) else Citation(**item)
                if c.text.strip() and c.text.strip() not in seen:
                    lessons.insert(0, c)
                    seen.add(c.text.strip())
            lessons = lessons[:4]

        brief = self.render_brief(
            shift=shift,
            employee_name=employee_name,
            undone=undone,
            open_incidents=open_incidents,
            lessons=lessons,
            gap_questions=gap_questions or [],
            next_shift=next_shift,
            next_employee_name=self.store.employee_name(next_shift["employee_id"]) if next_shift else None,
            band=norm["band"],
        )

        filename = f"handoff-brief-{shift['work_date']}-{shift['kind']}.md"
        artifact = self.meko.artifact_put(
            filename,
            base64.b64encode(brief.encode("utf-8")).decode("ascii"),
            "text/markdown",
            agent_id=agent_id,
            conversation_id=conversation_id,
        )
        return {
            "shift_id": shift_id,
            "work_date": shift["work_date"],
            "kind": shift["kind"],
            "employee_id": shift["employee_id"],
            "employee_name": employee_name,
            "undone_tasks": undone,
            "open_incidents": open_incidents,
            "lessons": citations_to_dicts(lessons),
            "gap_questions": gap_questions or [],
            "band": norm["band"],
            "filename": filename,
            "brief_markdown": brief,
            "artifact": artifact,
            "content_hash": artifact.get("content_hash") if isinstance(artifact, dict) else None,
        }

    @staticmethod
    def render_brief(
        shift: dict[str, Any],
        employee_name: str,
        undone: list[dict[str, Any]],
        open_incidents: list[dict[str, Any]],
        lessons: list[Any],
        gap_questions: list[str],
        next_shift: Optional[dict[str, Any]],
        next_employee_name: Optional[str],
        band: str = "Low",
    ) -> str:
        title = f"Handoff Brief — Mirae Café — {_pretty_date(shift['work_date'])} · {shift['kind'].upper()} ({shift['id']})"
        lines = [
            f"# {title}",
            "",
            "> SYNTHETIC STORE DATA · generated by Shiftbook Handover agent",
            f"> Prepared by: {employee_name} · Outgoing shift: {shift['work_date']} {shift['kind']}",
        ]
        if next_shift:
            lines.append(
                f"> Next shift: {next_shift['work_date']} {next_shift['kind']} · {next_employee_name} ({next_shift['id']})"
            )
        lines += ["", "## 1. Open items for the next shift", ""]
        if not undone and not open_incidents:
            lines.append("- Nothing open. Have a good shift.")
        for t in undone:
            lines.append(f"- [ ] Task not done — {t['label']} (from {shift['id']})")
        for inc in open_incidents:
            lines.append(
                f"- [ ] Incident {inc['id']} ({inc['category']}, {inc['occurred_at'][:10]}) — {inc['description']}"
            )
        lines += ["", "## 2. New lessons from this shift (memory, not yet promoted)", ""]
        if lessons:
            for c in lessons:
                if hasattr(c, "to_dict"):
                    c = c.to_dict()
                src = f"{c.get('source')} · {c.get('title') or c.get('ref')}"
                conf = f", confidence {c.get('score')}" if c.get('score') is not None else ""
                lines.append(f"- {c.get('text')}  _(source: {src}{conf})_")
        else:
            lines.append("- No new lessons recorded.")
        lines += ["", "## 3. What we still don't know (Gap Radar)", ""]
        if gap_questions:
            for q in gap_questions:
                lines.append(f"- {q}")
        else:
            lines.append("- No open gaps flagged.")
        lines += [
            "",
            "## 4. Before you start",
            "",
            "- [ ] Read section 1 and check the open items",
            "- [ ] Ask Recall: \"What happened on the last shift?\"",
            "- [ ] Tick the opening checklist (POS, chillers, float, delivery shelf)",
            "",
            "---",
            "_Every shift inherits what the last one learned._",
            "",
        ]
        return "\n".join(lines)
