"""Shiftbook data stores.

Two interchangeable stores expose the Mirae Cafe hard-fact layer:

* ``JsonStore`` — reads ``app/data/mirae_cafe_seed.json`` into memory. Used for
  unit tests, offline demos and as the source for seeding Postgres.
* ``PostgresStore`` — the same six tables in Postgres (Meko AMP in the cloud).
  It uses ``psycopg`` when installed; the SQL lives in ``data/mirae_cafe_schema.sql``.

Big facts (roster, shifts, checklists, incidents, equipment, store rules,
decisions) live here; soft experience lives in Meko memory/knowledge.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

APP_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA_FILE = APP_DIR / "data" / "mirae_cafe_seed.json"


def _matches(decision: dict[str, Any], keyword: str) -> bool:
    k = keyword.lower().strip()
    if not k:
        return False
    hay = " ".join(
        str(decision.get(field, "")) for field in ("question", "verdict", "trace_ref", "note")
    ).lower()
    return k in hay


class JsonStore:
    """In-memory store loaded from the synthetic seed JSON."""

    def __init__(self, data: dict[str, Any]):
        self._data = data
        self._decisions: list[dict[str, Any]] = [dict(d) for d in data.get("decisions", [])]
        self._employees = {e["id"]: e for e in data.get("employees", [])}
        self._shifts = {s["id"]: s for s in data.get("shifts", [])}
        self._incidents = [dict(i) for i in data.get("incidents", [])]

    @classmethod
    def load(cls, path: str | Path | None = None) -> "JsonStore":
        p = Path(path) if path else DEFAULT_DATA_FILE
        return cls(json.loads(p.read_text(encoding="utf-8")))

    # -- employees / shifts ------------------------------------------------
    def employees(self) -> list[dict[str, Any]]:
        return list(self._employees.values())

    def employee(self, employee_id: str) -> Optional[dict[str, Any]]:
        return self._employees.get(employee_id)

    def employee_name(self, employee_id: str) -> str:
        e = self._employees.get(employee_id)
        return e["name"] if e else employee_id

    def shifts(self, work_date: Optional[str] = None) -> list[dict[str, Any]]:
        out = list(self._shifts.values())
        if work_date:
            out = [s for s in out if s["work_date"] == work_date]
        return out

    def shift(self, shift_id: str) -> Optional[dict[str, Any]]:
        return self._shifts.get(shift_id)

    def shift_for(self, work_date: str, kind: str) -> Optional[dict[str, Any]]:
        for s in self._shifts.values():
            if s["work_date"] == work_date and s["kind"] == kind:
                return s
        return None

    # -- tasks / incidents ------------------------------------------------
    def tasks_for(self, shift_id: str) -> list[dict[str, Any]]:
        rows = [t for t in self._data.get("tasks", []) if t["shift_id"] == shift_id]
        return sorted(rows, key=lambda t: t.get("sort_order", 0))

    def undone_tasks(self, shift_id: str) -> list[dict[str, Any]]:
        return [t for t in self.tasks_for(shift_id) if not t.get("done")]

    def incidents(self, status: Optional[str] = None) -> list[dict[str, Any]]:
        if status is None:
            return list(self._incidents)
        return [i for i in self._incidents if i["status"] == status]

    def open_incidents(self) -> list[dict[str, Any]]:
        return self.incidents("open")

    def incidents_for_shift(self, shift_id: str) -> list[dict[str, Any]]:
        return [i for i in self._incidents if i["shift_id"] == shift_id]

    # -- equipment / rules ------------------------------------------------
    def equipment(self) -> list[dict[str, Any]]:
        return list(self._data.get("equipment", []))

    def rules(self) -> dict[str, str]:
        return {r["key"]: r["value"] for r in self._data.get("store_rules", [])}

    def rule(self, key: str, default: Optional[str] = None) -> Optional[str]:
        return self.rules().get(key, default)

    def rules_list(self) -> list[dict[str, Any]]:
        return list(self._data.get("store_rules", []))

    # -- decisions --------------------------------------------------------
    def decisions(self) -> list[dict[str, Any]]:
        return list(self._decisions)

    def get_decision(self, decision_id: str) -> Optional[dict[str, Any]]:
        for d in self._decisions:
            if d["id"] == decision_id:
                return d
        return None

    def add_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        self._decisions.append(dict(decision))
        return decision

    def update_decision(self, decision_id: str, **fields: Any) -> Optional[dict[str, Any]]:
        for d in self._decisions:
            if d["id"] == decision_id:
                d.update(fields)
                return d
        return None

    def find_decisions(self, keyword: str, limit: int = 3) -> list[dict[str, Any]]:
        hits = [d for d in self._decisions if _matches(d, keyword)]
        return hits[-limit:]

    # -- summary ----------------------------------------------------------
    def summary(self) -> dict[str, Any]:
        return {
            "employees": len(self._employees),
            "shifts": len(self._shifts),
            "tasks": len(self._data.get("tasks", [])),
            "incidents": len(self._incidents),
            "open_incidents": len(self.open_incidents()),
            "equipment": len(self._data.get("equipment", [])),
            "store_rules": len(self._data.get("store_rules", [])),
            "decisions": len(self._decisions),
        }


class PostgresStore(JsonStore):
    """Postgres-backed store (Meko AMP or any Postgres 14+).

    Define the schema with ``data/mirae_cafe_schema.sql`` and load
    ``data/mirae_cafe_seed.sql`` first. ``psycopg`` (v3) is imported lazily so
    the rest of Shiftbook keeps working without it.
    """

    def __init__(self, dsn: Optional[str] = None, connect: bool = True):
        self.dsn = dsn or os.environ.get("DATABASE_URL", "")
        if not self.dsn:
            raise ValueError("DATABASE_URL (or dsn) is required for PostgresStore")
        if connect:
            try:
                import psycopg  # type: ignore
                from psycopg.rows import dict_row  # type: ignore
            except ImportError as exc:  # pragma: no cover - optional dependency
                raise ImportError(
                    "PostgresStore needs psycopg: pip install 'psycopg[binary]'"
                ) from exc
            self._conn = psycopg.connect(self.dsn, row_factory=dict_row)

    # For a live Postgres we read straight from the tables each call instead
    # of keeping the JSON snapshot.
    def _q(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:  # pragma: no cover
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            if cur.description is None:
                return []
            return list(cur.fetchall())

    def _x(self, sql: str, params: tuple = ()) -> None:  # pragma: no cover
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
        self._conn.commit()

    def employees(self) -> list[dict[str, Any]]:  # pragma: no cover
        return self._q("SELECT id, name, role, joined_on::text AS joined_on, can_close FROM employees ORDER BY id")

    def employee(self, employee_id: str) -> Optional[dict[str, Any]]:  # pragma: no cover
        rows = self._q("SELECT id, name, role, joined_on::text AS joined_on, can_close FROM employees WHERE id=%s", (employee_id,))
        return rows[0] if rows else None

    def shift(self, shift_id: str) -> Optional[dict[str, Any]]:  # pragma: no cover
        rows = self._q(
            "SELECT id, work_date::text AS work_date, kind, employee_id, started_at::text AS started_at, ended_at::text AS ended_at FROM shifts WHERE id=%s",
            (shift_id,),
        )
        return rows[0] if rows else None

    def shift_for(self, work_date: str, kind: str) -> Optional[dict[str, Any]]:  # pragma: no cover
        rows = self._q(
            "SELECT id, work_date::text AS work_date, kind, employee_id, started_at::text AS started_at, ended_at::text AS ended_at FROM shifts WHERE work_date=%s AND kind=%s",
            (work_date, kind),
        )
        return rows[0] if rows else None

    def shifts(self, work_date: Optional[str] = None) -> list[dict[str, Any]]:  # pragma: no cover
        base = "SELECT id, work_date::text AS work_date, kind, employee_id, started_at::text AS started_at, ended_at::text AS ended_at FROM shifts"
        if work_date:
            return self._q(base + " WHERE work_date=%s ORDER BY started_at", (work_date,))
        return self._q(base + " ORDER BY started_at")

    def tasks_for(self, shift_id: str) -> list[dict[str, Any]]:  # pragma: no cover
        return self._q("SELECT id, shift_id, shift_kind, label, done, sort_order FROM tasks WHERE shift_id=%s ORDER BY sort_order", (shift_id,))

    def incidents(self, status: Optional[str] = None) -> list[dict[str, Any]]:  # pragma: no cover
        base = "SELECT id, occurred_at::text AS occurred_at, category, description, status, resolved_by, shift_id FROM incidents"
        if status:
            return self._q(base + " WHERE status=%s ORDER BY occurred_at", (status,))
        return self._q(base + " ORDER BY occurred_at")

    def equipment(self) -> list[dict[str, Any]]:  # pragma: no cover
        return self._q("SELECT id, name, location, status, last_service::text AS last_service FROM equipment ORDER BY id")

    def rules_list(self) -> list[dict[str, Any]]:  # pragma: no cover
        return self._q("SELECT id, key, value, note FROM store_rules ORDER BY id")

    def rules(self) -> dict[str, str]:  # pragma: no cover
        return {r["key"]: r["value"] for r in self.rules_list()}

    def decisions(self) -> list[dict[str, Any]]:  # pragma: no cover
        return self._q(
            "SELECT id, asked_at::text AS asked_at, employee_id, question, verdict, rule_keys, evidence, trace_ref, resolved_at::text AS resolved_at, note FROM decisions ORDER BY asked_at"
        )

    def get_decision(self, decision_id: str) -> Optional[dict[str, Any]]:  # pragma: no cover
        rows = self._q(
            "SELECT id, asked_at::text AS asked_at, employee_id, question, verdict, rule_keys, evidence, trace_ref, resolved_at::text AS resolved_at, note FROM decisions WHERE id=%s",
            (decision_id,),
        )
        return rows[0] if rows else None

    def add_decision(self, decision: dict[str, Any]) -> dict[str, Any]:  # pragma: no cover
        self._x(
            "INSERT INTO decisions (id, asked_at, employee_id, question, verdict, rule_keys, evidence, trace_ref, resolved_at, note) "
            "VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s)",
            (
                decision["id"], decision["asked_at"], decision["employee_id"], decision["question"],
                decision["verdict"], json.dumps(decision.get("rule_keys", [])),
                json.dumps(decision.get("evidence", {})), decision.get("trace_ref"),
                decision.get("resolved_at"), decision.get("note"),
            ),
        )
        return decision

    def update_decision(self, decision_id: str, **fields: Any) -> Optional[dict[str, Any]]:  # pragma: no cover
        allowed = {"note", "verdict", "resolved_at", "trace_ref", "evidence"}
        sets, params = [], []
        for k, v in fields.items():
            if k not in allowed:
                continue
            if k == "evidence":
                sets.append("evidence=%s::jsonb")
                params.append(json.dumps(v))
            else:
                sets.append(f"{k}=%s")
                params.append(v)
        if sets:
            params.append(decision_id)
            self._x(f"UPDATE decisions SET {', '.join(sets)} WHERE id=%s", tuple(params))
        return self.get_decision(decision_id)


def open_store(kind: Optional[str] = None, **kw: Any):
    """Factory: ``json`` (default) or ``postgres`` (DATABASE_URL)."""
    kind = (kind or os.environ.get("SHIFTBOOK_STORE", "json")).lower()
    if kind in ("json", "memory", "sqlite"):
        return JsonStore.load(kw.get("path"))
    if kind == "postgres":
        return PostgresStore(kw.get("dsn"))
    raise ValueError(f"unknown store kind: {kind}")
