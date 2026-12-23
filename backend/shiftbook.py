"""Shiftbook orchestrator — wires the five agents together.

    question --(sensitive?)--> Auditor.handle  -> Decision Card + Explain
        |
        +--(everyday)-----> Recall.ask         -> Answer Card + citations

    shift close --> Scribe.record_debrief -> Handover.build_brief (artifact)
    gap probes  --> Gapkeeper.probe -> manager answer -> verify (before/after)
"""
from __future__ import annotations

from typing import Any, Optional

from .agents import AuditorAgent, GapkeeperAgent, HandoverAgent, RecallAgent, ScribeAgent
from .agents.recall import is_sensitive_question
from .agents.scribe import DEBRIEF_QUESTIONS


class Shiftbook:
    def __init__(self, meko: Any, store: Any):
        self.meko = meko
        self.store = store
        self.scribe = ScribeAgent(meko, store)
        self.recall = RecallAgent(meko, store)
        self.auditor = AuditorAgent(meko, store)
        self.handover = HandoverAgent(meko, store)
        self.gapkeeper = GapkeeperAgent(meko, store)
        self._conversations: dict[str, str] = {}

    # -- conversations per agent (Meko requires conversation_id) ------------
    def conversation(self, agent_id: str, title: Optional[str] = None, session_id: str = "") -> str:
        key = f"{agent_id}:{session_id or title or 'main'}"
        if key in self._conversations:
            return self._conversations[key]
        cid = self.meko.open_conversation(
            title or f"Shiftbook — {agent_id}", agent_id, session_id=session_id or key
        )
        self._conversations[key] = cid
        return cid

    # -- Ask ---------------------------------------------------------------
    def ask(
        self,
        question: str,
        employee_id: str,
        conversation_id: Optional[str] = None,
    ) -> dict[str, Any]:
        if is_sensitive_question(question):
            conv = conversation_id or self.conversation("auditor", "Shiftbook — decisions", "auditor-main")
            card = self.auditor.handle(question, employee_id, conv)
            return {
                "route": "auditor",
                "decision_card": card,
                "explanation": self.auditor.explain(card),
            }
        conv = conversation_id or self.conversation("recall", "Shiftbook — recall", "recall-main")
        card = self.recall.ask(question, employee_id, conv)
        return {"route": "recall", "answer_card": card}

    # -- Debrief → Handoff ---------------------------------------------------
    def close_shift(
        self,
        shift_id: str,
        employee_id: str,
        debrief_answers: dict[str, str] | list[str],
        conversation_id: Optional[str] = None,
        gap_questions: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        conv = conversation_id or self.scribe.start_shift_log(shift_id)
        debrief = self.scribe.record_debrief(conv, shift_id, employee_id, debrief_answers)
        # The "anything new you learned" answer is a fresh memory; make sure the
        # brief it feeds lists it even when context_search does not rank it.
        extra_lessons: list[dict[str, Any]] = []
        lesson = (debrief.get("answers") or {}).get(DEBRIEF_QUESTIONS[1], "") if debrief.get("memory_id") else ""
        if lesson:
            shift = self.store.shift(shift_id) or {}
            extra_lessons.append({
                "source": "memory",
                "ref": debrief["memory_id"],
                "title": "New lesson from this shift's debrief",
                "text": lesson,
                "score": None,
                "date": shift.get("work_date"),
                "author": employee_id,
                "status": "candidate",
            })
        brief = self.handover.build_brief(
            shift_id, conv, gap_questions=gap_questions, extra_lessons=extra_lessons
        )
        return {"conversation_id": conv, "debrief": debrief, "handover": brief}
