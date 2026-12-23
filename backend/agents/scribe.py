"""Scribe — records what a shift learned into Meko.

Calls used (all through Meko MCP):
  conversation_create        one stored conversation per shift note
  conversation_add_message   the shift note / 4-question debrief (a turn)
  memory_add                 each "new lesson" becomes a candidate memory
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

DEBRIEF_QUESTIONS = (
    "Any problems this shift?",
    "Anything new you learned?",
    "What should the next shift know?",
    "Any tasks left undone?",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class ScribeAgent:
    agent_id = "scribe"

    def __init__(self, meko: Any, store: Any):
        self.meko = meko
        self.store = store

    # -- conversations -----------------------------------------------------
    def start_shift_log(
        self,
        shift_id: str,
        conversation_id: Optional[str] = None,
        session_id: Optional[str] = None,
        title: Optional[str] = None,
    ) -> str:
        """Return the conversation id for this shift (creating it if needed)."""
        if conversation_id:
            return conversation_id
        shift = self.store.shift(shift_id)
        if shift is None:
            raise ValueError(f"unknown shift_id: {shift_id}")
        who = self.store.employee_name(shift["employee_id"])
        title = title or f"Shift log {shift['work_date']} {shift['kind'].upper()} — {who}"
        return self.meko.open_conversation(
            title,
            self.agent_id,
            session_id=session_id or f"shift-{shift_id}",
            metadata={"shift_id": shift_id, "work_date": shift["work_date"], "kind": shift["kind"]},
        )

    # -- notes -------------------------------------------------------------
    def record_note(
        self,
        conversation_id: str,
        shift_id: str,
        employee_id: str,
        note: str,
        agent_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Add one shift note turn to the shift conversation."""
        if not note or not note.strip():
            raise ValueError("note must not be empty")
        shift = self.store.shift(shift_id) or {}
        metadata = {
            "type": "shift_note",
            "shift_id": shift_id,
            "work_date": shift.get("work_date"),
            "kind": shift.get("kind"),
            "employee_id": employee_id,
            "date": shift.get("work_date") or _now_iso()[:10],
        }
        result = self.meko.conversation_add_message(
            conversation_id,
            input=note.strip(),
            output="Noted in the shift log. The next shift can search this.",
            agent_id=agent_id or self.agent_id,
            metadata=json.dumps(metadata),
            seed=f"note-{shift_id}-{employee_id}-{abs(hash(note.strip())) % 100000}",
        )
        return {
            "conversation_id": conversation_id,
            "message_id": result.get("message_id") if isinstance(result, dict) else None,
            "status": result.get("status") if isinstance(result, dict) else None,
            "shift_id": shift_id,
            "employee_id": employee_id,
        }

    # -- debrief -----------------------------------------------------------
    def record_debrief(
        self,
        conversation_id: str,
        shift_id: str,
        employee_id: str,
        answers: dict[str, str] | list[str],
        save_lesson: bool = True,
        agent_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Record the 4-question debrief as a conversation turn and (optionally)
        add the "anything new you learned" answer as a candidate memory."""
        if isinstance(answers, dict):
            answer_list = [answers.get(q, "") for q in DEBRIEF_QUESTIONS]
        else:
            answer_list = list(answers)
        if len(answer_list) != len(DEBRIEF_QUESTIONS):
            raise ValueError("debrief needs answers to all 4 questions")

        lines = [f"Q{i + 1}: {q}\nA: {a or '-'}" for i, (q, a) in enumerate(zip(DEBRIEF_QUESTIONS, answer_list))]
        prompt = "End-of-shift debrief\n" + "\n".join(lines)
        shift = self.store.shift(shift_id) or {}
        metadata = {
            "type": "debrief",
            "shift_id": shift_id,
            "work_date": shift.get("work_date"),
            "kind": shift.get("kind"),
            "employee_id": employee_id,
            "date": shift.get("work_date") or _now_iso()[:10],
        }
        msg = self.meko.conversation_add_message(
            conversation_id,
            input=prompt,
            output="Debrief recorded. Lessons added to memory as candidates for manager promotion.",
            agent_id=agent_id or self.agent_id,
            metadata=json.dumps(metadata),
            seed=f"debrief-{shift_id}",
        )

        lesson = answer_list[1].strip() if len(answer_list) > 1 else ""
        memory_id = None
        if save_lesson and lesson and lesson not in ("-", "none", "None"):
            memory_id = self.add_memory(
                conversation_id=conversation_id,
                text=lesson,
                employee_id=employee_id,
                metadata={
                    "type": "debrief_lesson",
                    "shift_id": shift_id,
                    "date": shift.get("work_date") or _now_iso()[:10],
                    "status": "candidate",
                    "employee": employee_id,
                },
            )
        return {
            "conversation_id": conversation_id,
            "message_id": msg.get("message_id") if isinstance(msg, dict) else None,
            "shift_id": shift_id,
            "employee_id": employee_id,
            "answers": dict(zip(DEBRIEF_QUESTIONS, answer_list)),
            "memory_id": memory_id,
        }

    # -- memories ----------------------------------------------------------
    def add_memory(
        self,
        conversation_id: str,
        text: str,
        employee_id: str,
        metadata: Optional[dict[str, Any]] = None,
        agent_id: Optional[str] = None,
    ) -> str:
        """Add a candidate memory and return its Meko memory id."""
        meta = {
            "author_employee_id": employee_id,
            "date": _now_iso()[:10],
            "status": "candidate",
        }
        if metadata:
            meta.update(metadata)
        result = self.meko.memory_add(
            text.strip(),
            agent_id=agent_id or self.agent_id,
            conversation_id=conversation_id,
            metadata=json.dumps(meta),
        )
        return _first_memory_id(result)


def _first_memory_id(result: Any) -> str:
    """memory_add returns {"results": [{"id": ..., "event": "ADD"}]} on Meko."""
    if isinstance(result, dict):
        items = result.get("results") or result.get("memories") or []
        if isinstance(items, list) and items:
            first = items[0]
            if isinstance(first, dict) and first.get("id"):
                return str(first["id"])
        if result.get("id"):
            return str(result["id"])
        if result.get("memory_id"):
            return str(result["memory_id"])
    if isinstance(result, list) and result and isinstance(result[0], dict):
        return str(result[0].get("id", ""))
    raise ValueError(f"could not read a memory id from memory_add result: {result!r}")
