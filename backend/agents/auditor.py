"""Auditor — turns a sensitive question into an explainable Decision Card.

Flow (all mirrored in the card's trace):
  1. Policy engine — Postgres ``store_rules`` (numeric hard rules)      [deterministic]
  2. context_search (Meko) — memory / knowledge / conversation evidence
  3. Verdict: ALLOW | MANAGER_APPROVAL | DENY + reasons + what would change
  4. conversation_add_message (reasoning + plan) → trace_ref
  5. track_token_usage (when the deployment has the tool)
  6. artifact_put decision-card-<id>.json
  7. decisions row saved to the store (Postgres in production, JSON in tests)
"""
from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timezone
from typing import Any, Optional

from ..meko_results import citations_to_dicts, normalize_context_search
from ..policy import PolicyResult, evaluate_policy

_CLASS_KEYWORDS = {
    "refund": "refund",
    "delivery_access": "delivery",
    "age_check": "sparkling",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


class AuditorAgent:
    agent_id = "auditor"

    def __init__(self, meko: Any, store: Any, clock: Optional[Any] = None):
        self.meko = meko
        self.store = store
        self.clock = clock or _now_iso

    # -- main flow ---------------------------------------------------------
    def handle(
        self,
        question: str,
        employee_id: str,
        conversation_id: Optional[str] = None,
        asked_at: Optional[str] = None,
        decision_id: Optional[str] = None,
        persist: bool = True,
    ) -> dict[str, Any]:
        asked_at = asked_at or self.clock()
        decision_id = decision_id or f"DEC-{asked_at[:10].replace('-', '')}-{len(self.store.decisions()) + 1:02d}"
        trace: list[dict[str, Any]] = []

        # 1 -- hard rules (Postgres store_rules) + deterministic verdict
        t0 = time.perf_counter()
        policy: PolicyResult = evaluate_policy(question, self.store.rules())
        rules_used = self._rules_used(policy)
        trace.append({
            "seq": 1, "agent": self.agent_id, "tool": "postgres.store_rules",
            "input": {"rule_keys": policy.rule_keys},
            "result": {"verdict": policy.verdict, "decision_class": policy.decision_class},
            "duration_ms": _ms(t0),
        })

        # 2 -- soft evidence (Meko context_search)
        t0 = time.perf_counter()
        if conversation_id:
            raw = self.meko.context_search(
                question, agent_id=self.agent_id, conversation_id=conversation_id, limit=8
            )
            norm = normalize_context_search(raw)
        else:
            norm = {"citations": [], "band": "Low", "score": None, "buckets": {"memory": 0, "knowledge": 0, "conversation": 0}, "missing": ["no_conversation"]}
        citations = norm["citations"][:6]
        trace.append({
            "seq": 2, "agent": self.agent_id, "tool": "context_search",
            "input": {"query": question},
            "result": {"band": norm["band"], "buckets": norm["buckets"], "top_score": norm["score"]},
            "duration_ms": _ms(t0),
        })

        # 3 -- prior similar decisions (Postgres decisions)
        keyword = _CLASS_KEYWORDS.get(policy.decision_class, "")
        prior = self.store.find_decisions(keyword, limit=3) if keyword else []
        prior_ids = [d["id"] for d in prior]

        answer = self._answer_sentence(policy, norm["band"], len(citations))
        card: dict[str, Any] = {
            "id": decision_id,
            "asked_at": asked_at,
            "employee_id": employee_id,
            "employee_name": self.store.employee_name(employee_id),
            "question": question,
            "decision_class": policy.decision_class,
            "verdict": policy.verdict,
            "answer": answer,
            "reasons": policy.reasons,
            "rule_keys": policy.rule_keys,
            "rules": rules_used,
            "what_would_change": policy.what_would_change,
            "next_steps": policy.next_steps,
            "missing": policy.missing,
            "evidence": {
                "citations": citations_to_dicts(citations),
                "band": norm["band"],
                "buckets": norm["buckets"],
                "prior_decision_ids": prior_ids,
                "policy": policy.parsed,
            },
            "trace": trace,
            "trace_ref": None,
            "artifact_hash": None,
            "resolved_at": None,
            "note": None,
            "status": "OPEN",
        }

        # 4/5 -- record the reasoning as a conversation turn (trace_ref)
        if conversation_id:
            t0 = time.perf_counter()
            plan = [f"Check store rule {k}" for k in policy.rule_keys]
            plan.append(f"Search Meko context (band {norm['band']})")
            plan.append(f"Verdict {policy.verdict}")
            res = self.meko.conversation_add_message(
                conversation_id,
                input=question,
                output=answer,
                agent_id=self.agent_id,
                reasoning="; ".join(policy.reasons),
                plan=plan,
                metadata=json.dumps({
                    "type": "decision",
                    "decision_id": decision_id,
                    "verdict": policy.verdict,
                    "rule_keys": policy.rule_keys,
                }),
                seed=f"decision-{decision_id}",
            )
            trace_ref = (res or {}).get("message_id") if isinstance(res, dict) else None
            trace.append({
                "seq": 3, "agent": self.agent_id, "tool": "conversation_add_message",
                "input": {"conversation_id": conversation_id, "seed": f"decision-{decision_id}"},
                "result": {"message_id": trace_ref},
                "duration_ms": _ms(t0),
            })
            card["trace_ref"] = trace_ref or f"trace-{decision_id}"

            # track_token_usage is Cloud-only (not registered on local OSS builds)
            t0 = time.perf_counter()
            try:
                self.meko.call_tool("track_token_usage", {
                    "conversation_id": conversation_id,
                    "name": "deterministic-policy",
                    "input_tokens": max(1, len(question) // 4),
                    "output_tokens": max(1, len(answer) // 4),
                    "total_tokens": max(1, (len(question) + len(answer)) // 4),
                    "model": "rule-engine",
                    "agent_id": self.agent_id,
                })
                token_tracked = True
            except Exception:
                token_tracked = False
            trace.append({
                "seq": 4, "agent": self.agent_id, "tool": "track_token_usage",
                "input": {"name": "deterministic-policy"},
                "result": {"tracked": token_tracked},
                "duration_ms": _ms(t0),
            })

            # 6 -- store the whole card as an artifact
            t0 = time.perf_counter()
            payload = json.dumps(card, ensure_ascii=False, indent=1).encode("utf-8")
            artifact = self.meko.artifact_put(
                f"decision-card-{decision_id}.json",
                base64.b64encode(payload).decode("ascii"),
                "application/json",
                agent_id=self.agent_id,
                conversation_id=conversation_id,
            )
            card["artifact_hash"] = artifact.get("content_hash") if isinstance(artifact, dict) else None
            trace.append({
                "seq": 5, "agent": self.agent_id, "tool": "artifact_put",
                "input": {"filename": f"decision-card-{decision_id}.json"},
                "result": {"content_hash": card["artifact_hash"]},
                "duration_ms": _ms(t0),
            })
        else:
            card["trace_ref"] = f"trace-{decision_id}"

        # 7 -- persist the decision row
        if persist:
            self.store.add_decision({
                "id": decision_id,
                "asked_at": asked_at,
                "employee_id": employee_id,
                "question": question,
                "verdict": policy.verdict,
                "rule_keys": policy.rule_keys,
                "evidence": card["evidence"],
                "trace_ref": card["trace_ref"],
                "resolved_at": None,
                "note": None,
            })
        return card

    # -- helpers -----------------------------------------------------------
    def _rules_used(self, policy: PolicyResult) -> list[dict[str, Any]]:
        out = []
        rules_by_key = {r["key"]: r for r in self.store.rules_list()}
        for key in policy.rule_keys:
            row = rules_by_key.get(key)
            if row:
                out.append({"key": key, "value": row.get("value"), "note": row.get("note")})
        return out

    @staticmethod
    def _answer_sentence(policy: PolicyResult, band: str, n_citations: int) -> str:
        head = f"Verdict: {policy.verdict}."
        reason = policy.reasons[0] if policy.reasons else ""
        tail_bits = []
        if n_citations:
            tail_bits.append(f"Checked {n_citations} source(s) in Meko memory/knowledge (confidence {band}).")
        if policy.next_steps:
            tail_bits.append(policy.next_steps[0])
        return " ".join([head, reason] + tail_bits).strip()

    # -- 2-minute explanation ---------------------------------------------
    def explain(self, card: dict[str, Any]) -> list[str]:
        """Six plain sentences so a non-engineer can explain the decision in 2 minutes."""
        rules = ", ".join(f"{r['key']} = {r['value']}" for r in card.get("rules", [])) or "no store rule matched"
        ev = card.get("evidence", {})
        cites = ev.get("citations", [])
        cite_text = "; ".join(
            f"{c.get('source')}: {c.get('title') or c.get('ref')}" for c in cites[:3]
        ) or "no matching memory or document"
        lines = [
            f"1. What was asked: {card.get('employee_name', card.get('employee_id'))} asked — \"{card.get('question')}\"",
            f"2. What we checked: Postgres store rules ({rules}) and Meko context_search (confidence {ev.get('band', 'Low')}).",
            f"3. Sources found: {cite_text}.",
            f"4. What decided it: {' '.join(card.get('reasons', []))}",
            f"5. What would change the answer: {' '.join(card.get('what_would_change', []))}",
            f"6. What to do next: {' '.join(card.get('next_steps', []))}",
        ]
        return lines

    # -- manager approval → Learnings --------------------------------------
    def manager_approve(
        self,
        decision_id: str,
        manager_id: str,
        note: str,
        conversation_id: str,
        promote: bool = True,
    ) -> dict[str, Any]:
        """Manager approves a decision card → memory_add (+ memory_promote).

        Promoting a memory is a one-way move into the datapack's shared
        knowledge (Learnings); only owners/maintainers (the manager) may do it.
        """
        employee = self.store.employee(manager_id)
        if not employee or employee.get("role") != "manager":
            raise PermissionError(f"{manager_id} is not a manager")
        decision = self.store.get_decision(decision_id)
        if decision is None:
            raise KeyError(f"unknown decision: {decision_id}")

        today = self.clock()[:10]
        text = f"Manager ruling ({today}): {decision['question']} → {decision['verdict']}."
        if note:
            text += f" {note.strip()}"

        meta = {
            "type": "manager_ruling",
            "decision_id": decision_id,
            "manager_id": manager_id,
            "date": today,
            "status": "promoted" if promote else "private",
        }
        res = self.meko.memory_add(
            text,
            agent_id="manager",
            conversation_id=conversation_id,
            metadata=json.dumps(meta),
        )
        memory_id = _extract_memory_id(res)
        promoted = False
        if promote and memory_id:
            self.meko.memory_promote([memory_id], agent_id="manager", conversation_id=conversation_id)
            promoted = True

        self.store.update_decision(decision_id, note=note, resolved_at=self.clock())
        return {
            "decision_id": decision_id,
            "memory_id": memory_id,
            "promoted": promoted,
            "learning_text": text,
        }

    # -- trace resume (re-run after a gap is filled) -----------------------
    def rerun(self, previous_card: dict[str, Any], employee_id: str, conversation_id: str) -> dict[str, Any]:
        """Re-run the same question after new context was added (trace & resume)."""
        return self.handle(
            question=previous_card["question"],
            employee_id=employee_id,
            conversation_id=conversation_id,
        )


def _extract_memory_id(result: Any) -> str:
    if isinstance(result, dict):
        items = result.get("results") or result.get("memories") or []
        if isinstance(items, list) and items and isinstance(items[0], dict):
            return str(items[0].get("id", ""))
        for key in ("id", "memory_id"):
            if result.get(key):
                return str(result[key])
    if isinstance(result, list) and result and isinstance(result[0], dict):
        return str(result[0].get("id", ""))
    return ""
