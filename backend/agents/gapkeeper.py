"""Gapkeeper — self-learning: what does this store not know yet?

On Meko Cloud it uses the four self-learning tools:
  selflearning_status → selflearning_shortfalls → (manager adds a memory) →
  selflearning_verify (before/after band).

On the open-source local server those tools are not registered, so the agent
also has a deterministic fallback: ask the fixed probe questions through
context_search and treat Low-band searches as gaps.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from ..meko_results import normalize_context_search


class GapkeeperAgent:
    agent_id = "gapkeeper"

    def __init__(self, meko: Any, store: Any):
        self.meko = meko
        self.store = store

    # -- Meko Cloud self-learning tools -----------------------------------
    def status(self, conversation_id: str, last: str = "14d") -> dict[str, Any]:
        try:
            raw = self.meko.call_tool(
                "selflearning_status", {"conversation_id": conversation_id, "last": last}
            )
            return {"available": True, "raw": raw}
        except Exception as exc:  # tool not registered on local OSS builds
            return {"available": False, "error": str(exc), "raw": None}

    def shortfalls(
        self, conversation_id: str, todo_id: str, last: str = "14d", page: int = 1
    ) -> dict[str, Any]:
        try:
            raw = self.meko.call_tool(
                "selflearning_shortfalls",
                {"conversation_id": conversation_id, "todo_id": todo_id, "last": last, "page": page},
            )
            return {"available": True, "raw": raw}
        except Exception as exc:
            return {"available": False, "error": str(exc), "raw": None}

    def query_log(
        self,
        conversation_id: str,
        band: str = "low",
        last: str = "7d",
        page: int = 1,
    ) -> dict[str, Any]:
        try:
            raw = self.meko.call_tool(
                "selflearning_query_log",
                {"conversation_id": conversation_id, "band": band, "last": last, "page": page},
            )
            return {"available": True, "raw": raw}
        except Exception as exc:
            return {"available": False, "error": str(exc), "raw": None}

    def verify(self, conversation_id: str, log_id: str) -> dict[str, Any]:
        try:
            raw = self.meko.call_tool(
                "selflearning_verify", {"conversation_id": conversation_id, "log_id": log_id}
            )
            return {"available": True, "raw": raw}
        except Exception as exc:
            return {"available": False, "error": str(exc), "raw": None}

    # -- local fallback ----------------------------------------------------
    def probe(
        self, questions: list[str], conversation_id: str, agent_id: Optional[str] = None
    ) -> dict[str, Any]:
        """Ask each probe question through context_search; Low band = gap."""
        gaps, answered = [], []
        for q in questions:
            raw = self.meko.context_search(
                q, agent_id=agent_id or self.agent_id, conversation_id=conversation_id, limit=5
            )
            norm = normalize_context_search(raw)
            item = {
                "question": q,
                "band": norm["band"],
                "score": norm["score"],
                "top_source": norm["citations"][0].source if norm["citations"] else None,
                "top_text": norm["citations"][0].text if norm["citations"] else None,
            }
            (gaps if norm["band"] == "Low" or not norm["citations"] else answered).append(item)
        return {
            "gaps": gaps,
            "answered": answered,
            "gap_count": len(gaps),
            "probe_count": len(questions),
        }

    # -- manager answers a gap --------------------------------------------
    def add_answer(
        self,
        conversation_id: str,
        text: str,
        manager_id: str,
        promote: bool = True,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Manager adds a one-line answer → memory_add (+ memory_promote)."""
        meta = {"type": "gap_answer", "employee": manager_id, "status": "promoted" if promote else "private"}
        if metadata:
            meta.update(metadata)
        res = self.meko.memory_add(
            text, agent_id="manager", conversation_id=conversation_id, metadata=json.dumps(meta)
        )
        memory_id = _memory_id(res)
        promoted = False
        if promote and memory_id:
            self.meko.memory_promote([memory_id], agent_id="manager", conversation_id=conversation_id)
            promoted = True
        return {"memory_id": memory_id, "promoted": promoted, "text": text}

    def verify_question(self, conversation_id: str, question: str) -> dict[str, Any]:
        """Re-run a question after the answer was added (before/after is kept by caller)."""
        raw = self.meko.context_search(
            question, agent_id=self.agent_id, conversation_id=conversation_id, limit=5
        )
        return normalize_context_search(raw)


def _memory_id(result: Any) -> str:
    if isinstance(result, dict):
        items = result.get("results") or result.get("memories") or []
        if isinstance(items, list) and items and isinstance(items[0], dict):
            return str(items[0].get("id", ""))
        for key in ("id", "memory_id"):
            if result.get(key):
                return str(result[key])
    return ""
