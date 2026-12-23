"""Shiftbook FastAPI backend — REST API + static web UI (P2–P3).

Run locally (no network, no quota):

    cd app
    python3 -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
    # open http://127.0.0.1:8000

Meko mode (``SHIFTBOOK_MEKO`` env var or ``create_app(meko_mode=...)``):

* ``fake``  — deterministic in-memory Meko double (FakeMeko): offline, no quota.
* ``auto``  — default. Uses local/cloud Meko only when ``MEKO_MODE`` + token +
  ``MEKO_DATAPACK_ID`` are configured, otherwise falls back to FakeMeko.
* ``local`` / ``cloud`` — explicit; if the endpoint cannot be reached the API
  falls back to FakeMeko and says so in ``/api/health``.

The API is the single surface the web UI (``frontend/``, plain HTML/CSS/JS,
no build step) talks to. All store data is SYNTHETIC (fictional Mirae Café).
"""
from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .agents.scribe import DEBRIEF_QUESTIONS
from .meko_fake import FakeMeko
from .meko_mcp import from_env
from .report import build_audit_markdown
from .shiftbook import Shiftbook
from .store import JsonStore

APP_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = APP_DIR / "frontend"
DATA_DIR = APP_DIR / "data"
MEMORIES_FILE = APP_DIR / "memories" / "memories.json"
GAP_FILE = DATA_DIR / "gap_questions.json"

VERSION = "0.3.0"
DATAPACK_NAME = "shiftbook-mirae (synthetic)"
KIND_ORDER = {"open": 0, "close": 1}
NEW_HIRE_DAYS = 14


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _role_key(employee: Optional[dict[str, Any]], demo_date: str) -> str:
    """Sharing role used in the UI: manager / staff / new_hire."""
    if not employee:
        return "staff"
    if employee.get("role") == "manager":
        return "manager"
    try:
        joined = date.fromisoformat(str(employee.get("joined_on", "")))
        end = date.fromisoformat(demo_date)
        if 0 <= (end - joined).days <= NEW_HIRE_DAYS:
            return "new_hire"
    except ValueError:
        pass
    return "staff"


def _norm_ts(value: Optional[str]) -> str:
    """Sortable timestamp: date-only strings are padded to midnight."""
    if not value:
        return ""
    return value if "T" in value else f"{value}T00:00:00"


# ---------------------------------------------------------------------------
# Meko client resolution (fake / local / cloud / auto-with-fallback)
# ---------------------------------------------------------------------------
def resolve_meko(requested: Optional[str] = None) -> tuple[Any, str, str, str]:
    """Return ``(meko_client, actual_mode, requested_mode, note)``."""
    req = (requested or os.environ.get("SHIFTBOOK_MEKO") or "auto").strip().lower()
    if req == "fake":
        return FakeMeko(), "fake", req, "in-memory demo double (FakeMeko) — no network, no quota"

    mode = req
    if req == "auto":
        mode = (os.environ.get("MEKO_MODE") or "local").strip().lower()
        if mode == "local":
            if not (os.environ.get("MEKO_LOCAL_TOKEN") and os.environ.get("MEKO_DATAPACK_ID")):
                return FakeMeko(), "fake", req, "auto → FakeMeko (local Meko is not configured)"
        elif mode == "cloud":
            if not (os.environ.get("MEKO_API_KEY") and os.environ.get("MEKO_DATAPACK_ID")):
                return FakeMeko(), "fake", req, "auto → FakeMeko (Meko Cloud is not configured)"
        else:
            return FakeMeko(), "fake", req, "auto → FakeMeko"

    if mode not in ("local", "cloud"):
        return FakeMeko(), "fake", req, f"unknown mode '{mode}' → FakeMeko"

    try:
        client = from_env(mode)
        # MCP initialize is not a quota-metered call; it proves the endpoint is reachable.
        client.initialize()
        note = (
            f"{mode} Meko at {client.config.url}"
            + (" · datapack " + client.config.datapack_id if client.config.datapack_id else " · no datapack pinned")
        )
        return client, mode, req, note
    except Exception as exc:  # unreachable / misconfigured → offline-safe fallback
        return FakeMeko(), "fake", req, f"{mode} Meko unavailable ({exc}) → fallback to FakeMeko"


# ---------------------------------------------------------------------------
# State: one Shiftbook orchestrator + API-side session state
# ---------------------------------------------------------------------------
class AppState:
    def __init__(self, meko: Any, store: Any, meko_mode: str, requested: str, note: str):
        self.meko = meko
        self.store = store
        self.meko_mode = meko_mode
        self.meko_requested = requested
        self.meko_note = note
        self.sb = Shiftbook(meko, store)
        self.lock = threading.RLock()

        self.demo_date: str = max((s["work_date"] for s in store.shifts()), default="2026-06-21")
        self._seed_meta: dict[str, dict[str, Any]] = {}
        try:
            doc = json.loads(MEMORIES_FILE.read_text(encoding="utf-8"))
            self._seed_meta = {m["id"]: m for m in doc.get("memories", [])}
        except (OSError, ValueError):
            pass

        # Session state
        self.decision_cards: dict[str, dict[str, Any]] = {}
        self.runtime_decision_ids: set[str] = set()
        self.handovers: dict[str, dict[str, Any]] = {}
        self.handover_order: list[str] = []
        self.runtime_memories: list[dict[str, Any]] = []  # for real Meko (no memory listing tool)
        self.gaps: list[dict[str, Any]] = []
        self.gap_probed = False
        self.gap_conv: Optional[str] = None
        self.selflearning_available: Optional[bool] = None
        self.prewarm_error: Optional[str] = None
        self.started_at = _now_iso()

    # -- employees / roles --------------------------------------------------
    def employee(self, employee_id: str) -> dict[str, Any]:
        emp = self.store.employee(employee_id)
        if emp is None:
            raise HTTPException(status_code=404, detail=f"unknown employee: {employee_id}")
        return emp

    def employee_public(self, employee_id: str) -> dict[str, Any]:
        emp = self.store.employee(employee_id)
        if emp is None:
            return {"id": employee_id, "name": employee_id, "role": "staff", "role_key": "staff"}
        return {
            "id": emp["id"],
            "name": emp["name"],
            "role": emp.get("role", "staff"),
            "role_key": _role_key(emp, self.demo_date),
            "joined_on": emp.get("joined_on"),
            "can_close": emp.get("can_close", False),
        }

    # -- shifts -------------------------------------------------------------
    def next_shift(self, shift_id: str) -> Optional[dict[str, Any]]:
        shifts = sorted(
            self.store.shifts(), key=lambda s: (s["work_date"], KIND_ORDER.get(s["kind"], 9))
        )
        for i, s in enumerate(shifts):
            if s["id"] == shift_id and i + 1 < len(shifts):
                nxt = shifts[i + 1]
                return {
                    "id": nxt["id"],
                    "work_date": nxt["work_date"],
                    "kind": nxt["kind"],
                    "employee_id": nxt["employee_id"],
                    "employee_name": self.store.employee_name(nxt["employee_id"]),
                }
        return None

    def handover_summary(self, shift_id: str) -> dict[str, Any]:
        rec = self.handovers.get(shift_id)
        if not rec:
            return {"generated": False, "acknowledged": False}
        return {
            "generated": True,
            "filename": rec["filename"],
            "content_hash": rec["content_hash"],
            "generated_at": rec["generated_at"],
            "acknowledged": rec["acknowledged"],
            "acknowledged_by": rec.get("acknowledged_by"),
            "acknowledged_at": rec.get("acknowledged_at"),
        }

    def shift_item(self, s: dict[str, Any]) -> dict[str, Any]:
        tasks = self.store.tasks_for(s["id"])
        incidents = self.store.incidents_for_shift(s["id"])
        emp = self.store.employee(s["employee_id"]) or {}
        return {
            "id": s["id"],
            "work_date": s["work_date"],
            "kind": s["kind"],
            "employee_id": s["employee_id"],
            "employee_name": emp.get("name", s["employee_id"]),
            "employee_role_key": _role_key(emp, self.demo_date),
            "started_at": s.get("started_at"),
            "ended_at": s.get("ended_at"),
            "tasks_total": len(tasks),
            "tasks_done": sum(1 for t in tasks if t.get("done")),
            "tasks_undone": sum(1 for t in tasks if not t.get("done")),
            "incidents_total": len(incidents),
            "incidents_open": sum(1 for i in incidents if i.get("status") == "open"),
            "handover": self.handover_summary(s["id"]),
        }

    def shift_detail(self, shift_id: str) -> dict[str, Any]:
        s = self.store.shift(shift_id)
        if s is None:
            raise HTTPException(status_code=404, detail=f"unknown shift: {shift_id}")
        tasks = self.store.tasks_for(shift_id)
        incidents = self.store.incidents_for_shift(shift_id)
        emp = self.store.employee(s["employee_id"]) or {}
        item = self.shift_item(s)
        nxt = self.next_shift(shift_id)
        # Inherited brief: the previous shift's handover whose next shift is this one.
        inherited = None
        for other_id in self.handover_order:
            rec = self.handovers.get(other_id)
            if rec and (rec.get("next_shift") or {}).get("id") == shift_id:
                inherited = {
                    "from_shift_id": other_id,
                    "filename": rec["filename"],
                    "content_hash": rec["content_hash"],
                    "acknowledged": rec["acknowledged"],
                    "acknowledged_by": rec.get("acknowledged_by"),
                    "acknowledged_at": rec.get("acknowledged_at"),
                }
        return {
            "shift": {**item, "employee": self.employee_public(s["employee_id"])},
            "employee": self.employee_public(s["employee_id"]),
            "tasks": tasks,
            "undone_tasks": [t for t in tasks if not t.get("done")],
            "incidents": self._incident_items(incidents),
            "open_incidents": self._incident_items(self.store.open_incidents()),
            "next_shift": nxt,
            "inherited_handover": inherited,
            "handover": self.handovers.get(shift_id),
            "handover_summary": self.handover_summary(shift_id),
        }

    def _incident_items(self, incidents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for inc in incidents:
            out.append({
                **inc,
                "resolved_by_name": self.store.employee_name(inc["resolved_by"]) if inc.get("resolved_by") else None,
            })
        return out

    # -- memories -----------------------------------------------------------
    def _normalize_memory(self, raw: dict[str, Any]) -> dict[str, Any]:
        meta = dict(raw.get("metadata") or {})
        sid = str(raw.get("id", ""))
        seed = self._seed_meta.get(sid, {})
        author_id = (
            meta.get("author")
            or meta.get("employee")
            or meta.get("author_employee_id")
            or meta.get("manager_id")
            or (raw.get("agent_id") if str(raw.get("agent_id", "")).startswith("E") else None)
        )
        emp = self.store.employee(author_id) if isinstance(author_id, str) and author_id else None
        status = raw.get("status") or meta.get("status") or "private"
        created = seed.get("created_on") or meta.get("date") or (raw.get("created_at") or "")[:10]
        promoted_on = seed.get("promoted_on") or (meta.get("date") if status == "promoted" else None)
        author_name = emp["name"] if emp else (
            "Manager" if meta.get("manager_id") or meta.get("type") == "manager_ruling" else str(meta.get("employee") or "Shiftbook")
        )
        if author_name.startswith("E") and len(author_name) <= 3:
            author_name = self.store.employee_name(author_name)
        return {
            "id": sid,
            "text": raw.get("memory") or raw.get("text") or "",
            "status": status,
            "claim_type": meta.get("claim_type") or meta.get("type") or ("seed" if sid in self._seed_meta else "learning"),
            "author_id": author_id,
            "author_name": author_name,
            "author_role_key": _role_key(emp, self.demo_date) if emp else "assistant",
            "date": created,
            "promoted_on": promoted_on,
            "tags": seed.get("tags", []),
            "source": "seed" if sid in self._seed_meta else "runtime",
            "decision_id": meta.get("decision_id"),
            "gap_id": meta.get("gap_id"),
        }

    def all_memories(self) -> list[dict[str, Any]]:
        if isinstance(self.meko, FakeMeko):
            return [self._normalize_memory(m) for m in self.meko.memories]
        # Real Meko has no memory-listing tool: seed file + memories created this session.
        out = []
        for sid, m in self._seed_meta.items():
            out.append(self._normalize_memory({
                "id": sid, "memory": m["text"], "status": m["status"],
                "metadata": {
                    "date": m.get("created_on"), "author": m.get("author_employee_id"),
                    "claim_type": m.get("claim_type"), "status": m["status"],
                },
                "created_at": m.get("created_on"),
            }))
        out.extend(self.runtime_memories)
        return out

    def track_runtime_memory(self, memory_id: str, text: str, status: str, meta: dict[str, Any]) -> None:
        if isinstance(self.meko, FakeMeko) or not memory_id:
            return
        self.runtime_memories.append(self._normalize_memory({
            "id": memory_id, "memory": text, "status": status, "metadata": meta,
            "created_at": _now_iso(),
        }))

    # -- decisions ----------------------------------------------------------
    def _auditor_conv(self) -> str:
        return self.sb.conversation("auditor", "Shiftbook — decisions", "auditor-main")

    def stash_card(self, card: dict[str, Any]) -> dict[str, Any]:
        self.decision_cards[card["id"]] = card
        self.runtime_decision_ids.add(card["id"])
        return card

    def decision_view(self, decision_id: str) -> Optional[dict[str, Any]]:
        if decision_id in self.decision_cards:
            return self.decision_cards[decision_id]
        row = self.store.get_decision(decision_id)
        if row is None:
            return None
        rules_by_key = {r["key"]: r for r in self.store.rules_list()}
        emp = self.store.employee(row.get("employee_id")) or {}
        evidence = row.get("evidence") or {}
        if isinstance(evidence, str):
            try:
                evidence = json.loads(evidence)
            except ValueError:
                evidence = {}
        return {
            "id": row["id"],
            "asked_at": row.get("asked_at"),
            "employee_id": row.get("employee_id"),
            "employee_name": emp.get("name", row.get("employee_id")),
            "question": row.get("question"),
            "verdict": row.get("verdict"),
            "rule_keys": row.get("rule_keys") or [],
            "rules": [
                {"key": k, "value": rules_by_key[k]["value"], "note": rules_by_key[k].get("note")}
                for k in (row.get("rule_keys") or []) if k in rules_by_key
            ],
            "reasons": evidence.get("reasons", []),
            "what_would_change": evidence.get("what_would_change", []),
            "next_steps": evidence.get("next_steps", []),
            "missing": [],
            "evidence": {
                "citations": evidence.get("citations", []),
                "band": evidence.get("band"),
                "buckets": evidence.get("buckets", {}),
                "prior_decision_ids": evidence.get("prior_decision_ids", []),
                "policy": None,
            },
            "trace": [],
            "trace_ref": row.get("trace_ref"),
            "artifact_hash": None,
            "resolved_at": row.get("resolved_at"),
            "note": row.get("note"),
            "status": "RESOLVED" if row.get("resolved_at") else "OPEN",
            "source": "seed",
            "explanation": None,
        }

    # -- gaps (Gap Radar) ---------------------------------------------------
    def ensure_gaps(self) -> None:
        if self.gap_probed:
            return
        questions = json.loads(GAP_FILE.read_text(encoding="utf-8")).get("questions", [])
        conv = self.sb.conversation("gapkeeper", "Shiftbook — Gap Radar", "gapkeeper-main")
        self.gap_conv = conv
        self.selflearning_available = self.sb.gapkeeper.status(conv).get("available", False)
        probe = self.sb.gapkeeper.probe([g["question"] for g in questions], conv)
        readings = {x["question"]: x for x in probe["gaps"] + probe["answered"]}
        previous = {g["id"]: g for g in self.gaps}
        gaps: list[dict[str, Any]] = []
        for g in questions:
            reading = readings.get(g["question"], {"band": "Low", "score": None, "top_source": None, "top_text": None})
            before = {
                "band": reading.get("band", "Low"),
                "score": reading.get("score"),
                "top_source": reading.get("top_source"),
                "top_text": reading.get("top_text"),
            }
            entry = previous.get(g["id"]) or {
                "id": g["id"],
                "question": g["question"],
                "reason": g.get("reason", ""),
                "answer": None,
                "after": None,
            }
            entry["before"] = before
            entry["current"] = dict(before)
            if entry.get("answer"):
                entry["status"] = "resolved"
            elif before["band"] == "Low" or not before["top_source"]:
                entry["status"] = "open"
            else:
                entry["status"] = "covered"
            gaps.append(entry)
        self.gaps = gaps
        self.gap_probed = True

    def gap_items(self) -> list[dict[str, Any]]:
        self.ensure_gaps()
        return self.gaps

    # -- handovers ----------------------------------------------------------
    def create_handover(
        self,
        shift_id: str,
        employee_id: Optional[str] = None,
        debrief: Optional[dict[str, str] | list[str]] = None,
        gap_questions: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        shift = self.store.shift(shift_id)
        if shift is None:
            raise HTTPException(status_code=404, detail=f"unknown shift: {shift_id}")
        employee_id = employee_id or shift["employee_id"]
        self.employee(employee_id)

        if gap_questions is None and (self.gap_probed or self.meko_mode == "fake"):
            self.ensure_gaps()
            gap_questions = [g["question"] for g in self.gaps if g["status"] == "open"]
        gap_questions = [str(q).strip() for q in (gap_questions or []) if str(q).strip()]

        conv = self.sb.scribe.start_shift_log(shift_id)
        debrief_out = None
        if debrief:
            if isinstance(debrief, dict):
                answers = {q: str(debrief.get(q) or "").strip() for q in DEBRIEF_QUESTIONS}
            else:
                answers = [str(a or "").strip() for a in debrief]
            out = self.sb.close_shift(
                shift_id, employee_id, answers, conversation_id=conv, gap_questions=gap_questions
            )
            debrief_out = out["debrief"]
            brief = out["handover"]
            memory_id = debrief_out.get("memory_id")
            if memory_id:
                self.track_runtime_memory(
                    memory_id,
                    answers[1] if isinstance(answers, list) else answers.get(DEBRIEF_QUESTIONS[1], ""),
                    "private",
                    {"type": "debrief_lesson", "shift_id": shift_id, "date": shift["work_date"],
                     "employee": employee_id, "status": "candidate"},
                )
        else:
            brief = self.sb.handover.build_brief(shift_id, conv, gap_questions=gap_questions)

        next_shift = self.next_shift(shift_id)
        previous = self.handovers.get(shift_id)
        if previous is None:
            self.handover_order.append(shift_id)
        record: dict[str, Any] = {
            "shift_id": shift_id,
            "work_date": shift["work_date"],
            "kind": shift["kind"],
            "employee_id": employee_id,
            "employee_name": self.store.employee_name(employee_id),
            "filename": brief["filename"],
            "content_hash": brief.get("content_hash"),
            "band": brief.get("band"),
            "brief_markdown": brief["brief_markdown"],
            "undone_tasks": brief.get("undone_tasks", []),
            "open_incidents": brief.get("open_incidents", []),
            "lessons": brief.get("lessons", []),
            "gap_questions": brief.get("gap_questions", []),
            "next_shift": next_shift,
            "debrief": debrief_out,
            "generated_at": _now_iso(),
            "acknowledged": False,
            "acknowledged_by": None,
            "acknowledged_at": None,
        }
        self.handovers[shift_id] = record
        return record

    def acknowledge_handover(self, shift_id: str, employee_id: str) -> dict[str, Any]:
        rec = self.handovers.get(shift_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"no handoff brief yet for {shift_id}")
        emp = self.employee(employee_id)
        if rec.get("acknowledged"):
            return rec
        rec["acknowledged"] = True
        rec["acknowledged_by"] = {
            "id": emp["id"],
            "name": emp["name"],
            "role_key": _role_key(emp, self.demo_date),
        }
        rec["acknowledged_at"] = _now_iso()
        return rec

    # -- audit --------------------------------------------------------------
    def audit_events(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        # decisions
        for row in self.store.decisions():
            emp = self.store.employee(row.get("employee_id")) or {}
            events.append({
                "type": "decision",
                "id": row["id"],
                "at": row.get("asked_at") or "",
                "employee_id": row.get("employee_id"),
                "employee_name": emp.get("name", row.get("employee_id")),
                "role_key": _role_key(emp, self.demo_date),
                "title": f"Decision{'' if not row.get('resolved_at') else ' (approved)'} — {row.get('verdict')}",
                "question": row.get("question"),
                "verdict": row.get("verdict"),
                "rule_keys": row.get("rule_keys") or [],
                "trace_ref": row.get("trace_ref"),
                "note": row.get("note"),
                "resolved_at": row.get("resolved_at"),
                "source": "runtime" if row["id"] in self.runtime_decision_ids else "seed",
            })
        # memories created at runtime (candidates / learnings)
        for mem in self.all_memories():
            if mem["source"] == "runtime" and mem["status"] != "promoted":
                events.append({
                    "type": "memory",
                    "id": mem["id"],
                    "at": mem.get("date") or "",
                    "employee_id": mem.get("author_id"),
                    "employee_name": mem.get("author_name"),
                    "role_key": mem.get("author_role_key", "staff"),
                    "title": f"Memory ({mem['claim_type']}) — not yet promoted",
                    "text": mem["text"],
                })
            if mem["status"] == "promoted":
                events.append({
                    "type": "learning",
                    "id": mem["id"],
                    "at": mem.get("promoted_on") or mem.get("date") or "",
                    "employee_id": mem.get("author_id"),
                    "employee_name": mem.get("author_name"),
                    "role_key": mem.get("author_role_key", "staff"),
                    "title": f"Learning promoted — {mem['claim_type']}",
                    "text": mem["text"],
                    "claim_type": mem.get("claim_type"),
                })
        # handovers
        for shift_id in self.handover_order:
            rec = self.handovers.get(shift_id)
            if not rec:
                continue
            events.append({
                "type": "handover",
                "id": shift_id,
                "at": rec.get("generated_at") or "",
                "employee_id": rec.get("employee_id"),
                "employee_name": rec.get("employee_name"),
                "role_key": _role_key(self.store.employee(rec.get("employee_id")), self.demo_date),
                "title": f"Handoff brief generated — {rec['filename']}",
                "text": ", ".join(
                    [f"{len(rec.get('undone_tasks', []))} open task(s)"]
                    + [f"{len(rec.get('open_incidents', []))} open incident(s)"]
                    + ([f"{len(rec.get('gap_questions', []))} gap(s)"] if rec.get("gap_questions") else [])
                ),
                "content_hash": rec.get("content_hash"),
            })
            if rec.get("acknowledged"):
                who = rec.get("acknowledged_by") or {}
                events.append({
                    "type": "handover_ack",
                    "id": shift_id,
                    "at": rec.get("acknowledged_at") or "",
                    "employee_id": who.get("id"),
                    "employee_name": who.get("name"),
                    "role_key": who.get("role_key", "staff"),
                    "title": f"Handoff brief acknowledged — {rec['filename']}",
                    "text": f"Acknowledged by {who.get('name')}",
                })
        # gaps
        for gap in self.gaps:
            if gap.get("answer"):
                ans = gap["answer"]
                events.append({
                    "type": "gap_resolved",
                    "id": gap["id"],
                    "at": ans.get("at") or "",
                    "employee_id": ans.get("manager_id"),
                    "employee_name": ans.get("manager_name"),
                    "role_key": "manager",
                    "title": f"Gap answered — {gap['question']}",
                    "text": ans.get("text"),
                    "before": {"band": gap["before"].get("band"), "score": gap["before"].get("score")},
                    "after": {"band": (gap.get("after") or {}).get("band"), "score": (gap.get("after") or {}).get("score")},
                    "gap_id": gap["id"],
                })
        events.sort(key=lambda e: (_norm_ts(e.get("at")), 0 if e["type"] == "handover" else 1), reverse=True)
        return events

    # -- prewarm (demo double only) ------------------------------------------
    def prewarm(self) -> None:
        try:
            self.ensure_gaps()
            for shift_id in ("SH-020-CLOSE", "SH-021-CLOSE"):
                if self.store.shift(shift_id):
                    self.create_handover(shift_id)
        except Exception as exc:  # never let demo prewarm break the API
            self.prewarm_error = str(exc)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)
    employee_id: str = Field(default="E09", max_length=16)


class DecideRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)
    employee_id: str = Field(default="E09", max_length=16)


class ApproveRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    manager_id: str = Field(default="E01", max_length=16)
    note: str = Field(default="", max_length=1000)


class RerunRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    employee_id: str = Field(default="E09", max_length=16)


class HandoverRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    shift_id: str = Field(min_length=1, max_length=32)
    employee_id: Optional[str] = Field(default=None, max_length=16)
    debrief: Optional[dict[str, str] | list[str]] = None
    gap_questions: Optional[list[str]] = None


class AcknowledgeRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    shift_id: str = Field(min_length=1, max_length=32)
    employee_id: str = Field(min_length=1, max_length=16)


class GapResolveRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    gap_id: Optional[str] = Field(default=None, max_length=16)
    question: Optional[str] = Field(default=None, max_length=500)
    answer: str = Field(min_length=1, max_length=1000)
    manager_id: str = Field(default="E01", max_length=16)


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------
def create_app(
    meko_mode: Optional[str] = None,
    meko: Any = None,
    store: Any = None,
    prewarm: Optional[bool] = None,
) -> FastAPI:
    if meko is not None:
        client, actual, requested, note = meko, "fake", (meko_mode or "injected"), "injected Meko client (test)"
    else:
        client, actual, requested, note = resolve_meko(meko_mode)
    st = store if store is not None else JsonStore.load()
    state = AppState(client, st, actual, requested, note)

    if prewarm is None:
        prewarm = actual == "fake"
    if prewarm:
        state.prewarm()

    app = FastAPI(
        title="Shiftbook API",
        version=VERSION,
        description=(
            "Multi-agent shift handover memory for Mirae Café (SYNTHETIC DEMO DATA). "
            "4 agents + Gapkeeper over Meko datapack + Postgres store_rules."
        ),
    )
    app.state.shiftbook = state

    # -- health -------------------------------------------------------------
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        memories = state.all_memories()
        if isinstance(state.meko, FakeMeko):
            kb_docs = len(state.meko.documents)
            datapack_id = None
        else:
            kb_docs = len(list((APP_DIR / "kb").glob("*.md")))
            datapack_id = getattr(state.meko.config, "datapack_id", None)
        open_gaps = sum(1 for g in state.gaps if g["status"] == "open") if state.gap_probed else None
        return {
            "status": "ok",
            "version": VERSION,
            "synthetic": True,
            "demo_date": state.demo_date,
            "server_time": _now_iso(),
            "meko_mode": state.meko_mode,
            "meko_requested": state.meko_requested,
            "meko_note": state.meko_note,
            "datapack": {
                "name": DATAPACK_NAME,
                "id": datapack_id,
                "mode": state.meko_mode,
                "status": "in-memory demo double (FakeMeko)" if state.meko_mode == "fake" else f"{state.meko_mode} Meko",
                "knowledge_documents": kb_docs,
                "memories_total": len(memories),
                "memories_promoted": sum(1 for m in memories if m["status"] == "promoted"),
                "memories_private": sum(1 for m in memories if m["status"] != "promoted"),
                "selflearning": "available" if state.selflearning_available else "probe-fallback",
            },
            "store": state.store.summary(),
            "gaps": {
                "probed": state.gap_probed,
                "open": open_gaps,
                "probe_count": len(state.gaps) if state.gap_probed else None,
            },
            "prewarm_error": state.prewarm_error,
        }

    # -- reference data -----------------------------------------------------
    @app.get("/api/employees")
    def employees() -> dict[str, Any]:
        out = [state.employee_public(e["id"]) for e in state.store.employees()]
        out.sort(key=lambda e: e["id"])
        return {"count": len(out), "employees": out}

    @app.get("/api/rules")
    def rules() -> dict[str, Any]:
        rows = state.store.rules_list()
        return {
            "store": "Mirae Café (synthetic)",
            "count": len(rows),
            "rules": rows,
        }

    @app.get("/api/incidents")
    def incidents(status: Optional[str] = None) -> dict[str, Any]:
        if status not in (None, "", "open", "resolved"):
            raise HTTPException(status_code=422, detail="status must be open or resolved")
        rows = state.store.incidents(status or None)
        rows = sorted(rows, key=lambda i: i.get("occurred_at") or "", reverse=True)
        items = []
        for inc in state._incident_items(rows):
            shift = state.store.shift(inc["shift_id"]) if inc.get("shift_id") else None
            items.append({**inc, "shift_kind": shift["kind"] if shift else None})
        return {"count": len(items), "incidents": items}

    # -- shifts -------------------------------------------------------------
    @app.get("/api/shifts")
    def shifts(work_date: Optional[str] = None) -> dict[str, Any]:
        rows = state.store.shifts(work_date or None)
        rows = sorted(rows, key=lambda s: (s["work_date"], KIND_ORDER.get(s["kind"], 9)))
        items = [state.shift_item(s) for s in rows]
        dates = sorted({s["work_date"] for s in state.store.shifts()})
        return {
            "count": len(items),
            "demo_date": state.demo_date,
            "work_dates": dates,
            "shifts": items,
        }

    @app.get("/api/shifts/{shift_id}")
    def shift_detail(shift_id: str) -> dict[str, Any]:
        return state.shift_detail(shift_id)

    # -- Ask (Recall / Auditor routing) --------------------------------------
    @app.post("/api/ask")
    def ask(req: AskRequest) -> dict[str, Any]:
        state.employee(req.employee_id)
        with state.lock:
            out = state.sb.ask(req.question, req.employee_id)
            card = out.get("decision_card")
            if card is not None:
                state.stash_card(card)
        return {
            "route": out["route"],
            "employee": state.employee_public(req.employee_id),
            "answer_card": out.get("answer_card"),
            "decision_card": out.get("decision_card"),
            "explanation": out.get("explanation"),
        }

    # -- Decision & Explain (Auditor) ----------------------------------------
    @app.post("/api/decide")
    def decide(req: DecideRequest) -> dict[str, Any]:
        state.employee(req.employee_id)
        with state.lock:
            conv = state._auditor_conv()
            card = state.sb.auditor.handle(req.question, req.employee_id, conv)
            state.stash_card(card)
            explanation = state.sb.auditor.explain(card)
        return {
            "route": "auditor",
            "employee": state.employee_public(req.employee_id),
            "decision_card": card,
            "explanation": explanation,
        }

    @app.get("/api/decisions")
    def decisions() -> dict[str, Any]:
        rows = state.store.decisions()
        items = []
        for row in rows:
            emp = state.store.employee(row.get("employee_id")) or {}
            items.append({
                "id": row["id"],
                "asked_at": row.get("asked_at"),
                "employee_id": row.get("employee_id"),
                "employee_name": emp.get("name", row.get("employee_id")),
                "question": row.get("question"),
                "verdict": row.get("verdict"),
                "rule_keys": row.get("rule_keys") or [],
                "trace_ref": row.get("trace_ref"),
                "resolved_at": row.get("resolved_at"),
                "note": row.get("note"),
                "has_card": row["id"] in state.decision_cards,
            })
        items.sort(key=lambda d: _norm_ts(d.get("asked_at")), reverse=True)
        return {"count": len(items), "decisions": items}

    @app.get("/api/decisions/{decision_id}")
    def decision_detail(decision_id: str) -> dict[str, Any]:
        view = state.decision_view(decision_id)
        if view is None:
            raise HTTPException(status_code=404, detail=f"unknown decision: {decision_id}")
        explanation = view.get("explanation")
        if explanation is None and view.get("source") != "seed":
            explanation = state.sb.auditor.explain(view)
        return {"decision_card": view, "explanation": explanation}

    @app.post("/api/decide/{decision_id}/approve")
    def approve_decision(decision_id: str, req: ApproveRequest) -> dict[str, Any]:
        emp = state.employee(req.manager_id)
        if emp.get("role") != "manager":
            raise HTTPException(
                status_code=403,
                detail=f"{emp.get('name')} is not a manager — only the manager can promote a ruling to Learnings",
            )
        with state.lock:
            row = state.store.get_decision(decision_id)
            if row is None:
                raise HTTPException(status_code=404, detail=f"unknown decision: {decision_id}")
            if row.get("resolved_at"):
                raise HTTPException(status_code=409, detail=f"decision already approved: {decision_id}")
            conv = state._auditor_conv()
            try:
                res = state.sb.auditor.manager_approve(decision_id, req.manager_id, req.note, conv)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc))
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc).strip("'"))
            mem_id = res.get("memory_id") or ""
            today = _now_iso()[:10]
            text = res.get("learning_text") or ""
            meta = {"type": "manager_ruling", "decision_id": decision_id, "manager_id": req.manager_id,
                    "date": today, "status": "promoted" if res.get("promoted") else "private"}
            state.track_runtime_memory(mem_id, text, "promoted" if res.get("promoted") else "private", meta)
            card = state.decision_cards.get(decision_id)
            if card is not None:
                card["resolved_at"] = state.store.get_decision(decision_id).get("resolved_at")
                card["note"] = req.note
                card["status"] = "RESOLVED"
            updated = state.decision_view(decision_id)
        return {
            "decision_id": decision_id,
            "manager": state.employee_public(req.manager_id),
            "memory_id": mem_id,
            "promoted": res.get("promoted", False),
            "learning_text": text,
            "decision": updated,
        }

    @app.post("/api/decide/{decision_id}/rerun")
    def rerun_decision(decision_id: str, req: RerunRequest) -> dict[str, Any]:
        state.employee(req.employee_id)
        with state.lock:
            previous = state.decision_view(decision_id)
            if previous is None:
                raise HTTPException(status_code=404, detail=f"unknown decision: {decision_id}")
            conv = state._auditor_conv()
            card = state.sb.auditor.rerun(previous, req.employee_id, conv)
            state.stash_card(card)
            explanation = state.sb.auditor.explain(card)
        return {
            "previous_decision_id": decision_id,
            "route": "auditor",
            "decision_card": card,
            "explanation": explanation,
        }

    # -- Handover -----------------------------------------------------------
    @app.get("/api/handover")
    def handover_list() -> dict[str, Any]:
        briefs = []
        for shift_id in state.handover_order:
            rec = state.handovers.get(shift_id)
            if not rec:
                continue
            briefs.append({
                "shift_id": shift_id,
                "work_date": rec.get("work_date"),
                "kind": rec.get("kind"),
                "filename": rec.get("filename"),
                "content_hash": rec.get("content_hash"),
                "employee_name": rec.get("employee_name"),
                "generated_at": rec.get("generated_at"),
                "acknowledged": rec.get("acknowledged", False),
                "acknowledged_by": rec.get("acknowledged_by"),
                "acknowledged_at": rec.get("acknowledged_at"),
                "next_shift": rec.get("next_shift"),
            })
        latest = state.handovers.get(state.handover_order[-1]) if state.handover_order else None
        return {"latest": latest, "briefs": briefs}

    @app.get("/api/handover/{shift_id}")
    def handover_get(shift_id: str) -> dict[str, Any]:
        rec = state.handovers.get(shift_id)
        if rec is None:
            raise HTTPException(status_code=404, detail=f"no handoff brief yet for {shift_id}")
        return {"handover": rec}

    @app.post("/api/handover")
    def handover_create(req: HandoverRequest) -> dict[str, Any]:
        if req.employee_id:
            state.employee(req.employee_id)
        debrief = req.debrief
        if isinstance(debrief, list) and len(debrief) != len(DEBRIEF_QUESTIONS):
            raise HTTPException(status_code=422, detail="debrief list needs exactly 4 answers")
        if isinstance(debrief, dict) and not any(str(v or "").strip() for v in debrief.values()):
            debrief = None
        with state.lock:
            rec = state.create_handover(
                req.shift_id, req.employee_id, debrief=debrief, gap_questions=req.gap_questions
            )
        return {"handover": rec, "acknowledged": rec["acknowledged"]}

    @app.post("/api/handover/acknowledge")
    def handover_acknowledge(req: AcknowledgeRequest) -> dict[str, Any]:
        with state.lock:
            rec = state.acknowledge_handover(req.shift_id, req.employee_id)
        return {"handover": rec, "acknowledged": True}

    # -- Gap Radar ----------------------------------------------------------
    @app.get("/api/gaps")
    def gaps() -> dict[str, Any]:
        with state.lock:
            items = state.gap_items()
        return {
            "selflearning": {
                "available": bool(state.selflearning_available),
                "mode": "meko self-learning" if state.selflearning_available else "probe-fallback",
                "note": (
                    "Meko selflearning_* tools are active."
                    if state.selflearning_available
                    else "selflearning_* tools are not registered on this Meko build; "
                         "Gapkeeper probes context_search and treats Low bands as gaps."
                ),
            },
            "probe_count": len(items),
            "gap_count": sum(1 for g in items if g["status"] == "open"),
            "covered_count": sum(1 for g in items if g["status"] == "covered"),
            "resolved_count": sum(1 for g in items if g["status"] == "resolved"),
            "gaps": items,
        }

    @app.post("/api/gaps/probe")
    def gaps_probe() -> dict[str, Any]:
        with state.lock:
            state.gap_probed = False
            probe_before = {g["id"]: dict(g["current"]) for g in state.gaps}
            state.ensure_gaps()
            for gap in state.gaps:
                if gap.get("answer"):
                    continue
                gap["before"] = probe_before.get(gap["id"], gap["before"])
            items = state.gaps
        return {
            "probe_count": len(items),
            "gap_count": sum(1 for g in items if g["status"] == "open"),
            "resolved_count": sum(1 for g in items if g["status"] == "resolved"),
            "gaps": items,
        }

    @app.post("/api/gaps/resolve")
    def gaps_resolve(req: GapResolveRequest) -> dict[str, Any]:
        emp = state.employee(req.manager_id)
        if emp.get("role") != "manager":
            raise HTTPException(
                status_code=403,
                detail=f"{emp.get('name')} is not a manager — only the manager can answer a gap",
            )
        if not req.gap_id and not req.question:
            raise HTTPException(status_code=422, detail="gap_id or question is required")
        with state.lock:
            items = state.gap_items()
            gap = None
            if req.gap_id:
                gap = next((g for g in items if g["id"] == req.gap_id), None)
            if gap is None and req.question:
                q = req.question.strip().lower().rstrip("?")
                gap = next((g for g in items if g["question"].strip().lower().rstrip("?") == q), None)
            if gap is None:
                raise HTTPException(
                    status_code=404, detail=f"unknown gap: {req.gap_id or req.question}"
                )
            # Keep the question keywords in the stored memory so context_search can match it.
            answer = req.answer.strip()
            memory_text = answer
            if gap["question"].rstrip("?").lower() not in answer.lower():
                memory_text = f"{answer} — answer to: {gap['question']}"
            conv = state.gap_conv or state.sb.conversation(
                "gapkeeper", "Shiftbook — Gap Radar", "gapkeeper-main"
            )
            state.gap_conv = conv
            res = state.sb.gapkeeper.add_answer(
                conv, memory_text, req.manager_id,
                metadata={"gap_id": gap["id"], "question": gap["question"]},
            )
            after = state.sb.gapkeeper.verify_question(conv, gap["question"])
            gap["answer"] = {
                "text": answer,
                "memory_text": memory_text,
                "memory_id": res.get("memory_id"),
                "manager_id": req.manager_id,
                "manager_name": emp["name"],
                "promoted": res.get("promoted", False),
                "at": _now_iso(),
            }
            gap["after"] = {
                "band": after.get("band", "Low"),
                "score": after.get("score"),
                "top_source": after["citations"][0].source if after.get("citations") else None,
                "top_text": after["citations"][0].text if after.get("citations") else None,
            }
            gap["current"] = dict(gap["after"])
            gap["status"] = "resolved"
            state.track_runtime_memory(
                res.get("memory_id") or "", memory_text,
                "promoted" if res.get("promoted") else "private",
                {"type": "gap_answer", "gap_id": gap["id"], "employee": req.manager_id,
                 "question": gap["question"], "date": _now_iso()[:10],
                 "status": "promoted" if res.get("promoted") else "private"},
            )
            items = state.gaps
        return {
            "gap": gap,
            "before": gap["before"],
            "after": gap["after"],
            "probe_count": len(items),
            "gap_count": sum(1 for g in items if g["status"] == "open"),
            "resolved_count": sum(1 for g in items if g["status"] == "resolved"),
        }

    # -- memories / audit ---------------------------------------------------
    @app.get("/api/memories")
    def memories(status: Optional[str] = Query(default=None)) -> dict[str, Any]:
        if status not in (None, "", "all", "promoted", "private"):
            raise HTTPException(status_code=422, detail="status must be promoted, private or all")
        rows = state.all_memories()
        if status in ("promoted", "private"):
            rows = [m for m in rows if (m["status"] == "promoted") == (status == "promoted")]
        order = {"runtime": 0, "seed": 1}
        rows = sorted(rows, key=lambda m: (order.get(m["source"], 9), m.get("date") or "", m["id"]))
        return {
            "count": len(rows),
            "promoted": sum(1 for m in rows if m["status"] == "promoted"),
            "private": sum(1 for m in rows if m["status"] != "promoted"),
            "memories": rows,
        }

    @app.get("/api/audit")
    def audit(role: Optional[str] = None) -> dict[str, Any]:
        if role not in (None, "", "all", "manager", "staff", "new_hire"):
            raise HTTPException(status_code=422, detail="role must be all, manager, staff or new_hire")
        events = state.audit_events()
        role_counts = {
            "all": len(events),
            "manager": sum(1 for e in events if e.get("role_key") == "manager"),
            "staff": sum(1 for e in events if e.get("role_key") == "staff"),
            "new_hire": sum(1 for e in events if e.get("role_key") == "new_hire"),
        }
        if role and role != "all":
            events = [e for e in events if e.get("role_key") == role]
        mems = state.all_memories()
        decisions = []
        for row in state.store.decisions():
            emp = state.store.employee(row.get("employee_id")) or {}
            decisions.append({
                "id": row["id"], "asked_at": row.get("asked_at"),
                "employee_id": row.get("employee_id"), "employee_name": emp.get("name", row.get("employee_id")),
                "question": row.get("question"), "verdict": row.get("verdict"),
                "rule_keys": row.get("rule_keys") or [], "trace_ref": row.get("trace_ref"),
                "resolved_at": row.get("resolved_at"), "note": row.get("note"),
                "has_card": row["id"] in state.decision_cards,
            })
        decisions.sort(key=lambda d: _norm_ts(d.get("asked_at")), reverse=True)
        return {
            "role_filter": role or "all",
            "role_counts": role_counts,
            "events": events,
            "count": len(events),
            "learnings": [m for m in mems if m["status"] == "promoted"],
            "private_memories": [m for m in mems if m["status"] != "promoted"],
            "decisions": decisions,
            "stats": {
                "decisions": len(decisions),
                "decisions_approved": sum(1 for d in decisions if d.get("resolved_at")),
                "learnings": sum(1 for m in mems if m["status"] == "promoted"),
                "memories_private": sum(1 for m in mems if m["status"] != "promoted"),
                "handovers": len(state.handovers),
                "handovers_acknowledged": sum(1 for h in state.handovers.values() if h.get("acknowledged")),
                "gaps_open": sum(1 for g in state.gaps if g["status"] == "open"),
                "gaps_resolved": sum(1 for g in state.gaps if g["status"] == "resolved"),
            },
        }

    @app.get("/api/audit/report")
    def audit_report() -> Response:
        """Markdown audit report generated from the audit log + decision traces."""
        payload = audit(None)
        cards: list[dict[str, Any]] = []
        for d in payload["decisions"]:
            card = state.decision_cards.get(d["id"])
            if card is not None:
                try:
                    explanation = state.sb.auditor.explain(card)
                except Exception:
                    explanation = None
                cards.append({**card, "explanation": explanation})
        cards.sort(key=lambda c: _norm_ts(c.get("asked_at")), reverse=True)
        md = build_audit_markdown(
            payload,
            meta={
                "generated_at": _now_iso(),
                "version": VERSION,
                "meko_mode": state.meko_mode,
                "datapack": DATAPACK_NAME,
                "demo_date": state.demo_date,
            },
            cards=cards,
        )
        return Response(
            content=md,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="shiftbook-audit-report.md"'},
        )

    # -- static web UI ------------------------------------------------------
    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "index.html")

    return app


app = create_app()
