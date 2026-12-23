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
        brief = self.handover.build_brief(shift_id, conv, gap_questions=gap_questions)
        return {"conversation_id": conv, "debrief": debrief, "handover": brief}
