"""Recall — answers everyday questions from Meko context, with citations.

Calls used: context_search (memory + knowledge_base + conversation buckets).
Every answer card carries: citations (type, ref, date, author, status),
confidence band (High/Mid/Low) and what might be missing. No answer without a
source: when nothing is found, Recall says so instead of guessing.
"""
from __future__ import annotations

from typing import Any, Optional

from ..meko_results import Citation, normalize_context_search
from ..policy import is_sensitive as _policy_is_sensitive


def is_sensitive_question(question: str) -> bool:
    """True when the question needs the Auditor instead of the Recall chatbot."""
    return _policy_is_sensitive(question)


def _short(text: str, limit: int = 220) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


class RecallAgent:
    agent_id = "recall"

    def __init__(self, meko: Any, store: Any):
        self.meko = meko
        self.store = store

    def ask(
        self,
        question: str,
        employee_id: str,
        conversation_id: str,
        agent_id: Optional[str] = None,
        limit: int = 8,
    ) -> dict[str, Any]:
        helper = self.store.employee_name(employee_id)
        raw = self.meko.context_search(
            question,
            agent_id=agent_id or self.agent_id,
            conversation_id=conversation_id,
            limit=limit,
        )
        norm = normalize_context_search(raw)
        citations: list[Citation] = norm["citations"]
        band = norm["band"]
        missing = list(norm["missing"])
        sensitive = is_sensitive_question(question)

        if not citations:
            answer = (
                "I don't have store context for that yet. "
                "Try adding it from the Gap Radar, or ask the manager. "
                "I won't guess without a source."
            )
        else:
            top = citations[0]
            answer = _short(top.text)
            extra = []
            for c in citations[1:4]:
                if c.text.strip() != top.text.strip() and c.text.strip() not in answer:
                    extra.append(f"[{c.source}] {_short(c.text, 140)}")
            if extra:
                answer = answer + "\n" + "\n".join(extra)

        card: dict[str, Any] = {
            "agent": agent_id or self.agent_id,
            "question": question,
            "employee_id": employee_id,
            "employee_name": helper,
            "answer": answer,
            "citations": [c.to_dict() for c in citations],
            "band": band,
            "score": norm["score"],
            "buckets": norm["buckets"],
            "missing": missing,
            "sensitive": sensitive,
            "route": "recall",
            "needs_auditor": sensitive,
        }
        return card
