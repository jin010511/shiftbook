-- Shiftbook — Mirae Cafe synthetic schema (Postgres / Meko AMP compatible)
-- SYNTHETIC STORE DATA — no real person, store or brand.

CREATE TABLE IF NOT EXISTS employees (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  role        TEXT NOT NULL CHECK (role IN ('manager', 'staff')),
  joined_on   DATE NOT NULL,
  can_close   BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS shifts (
  id           TEXT PRIMARY KEY,
  work_date    DATE NOT NULL,
  kind         TEXT NOT NULL CHECK (kind IN ('open', 'close')),
  employee_id  TEXT NOT NULL REFERENCES employees(id),
  started_at   TIMESTAMPTZ NOT NULL,
  ended_at     TIMESTAMPTZ NOT NULL,
  UNIQUE (work_date, kind)
);

CREATE TABLE IF NOT EXISTS tasks (
  id          TEXT PRIMARY KEY,
  shift_id    TEXT NOT NULL REFERENCES shifts(id) ON DELETE CASCADE,
  shift_kind  TEXT NOT NULL CHECK (shift_kind IN ('open', 'close')),
  label       TEXT NOT NULL,
  done        BOOLEAN NOT NULL DEFAULT FALSE,
  sort_order  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
  id           TEXT PRIMARY KEY,
  occurred_at  TIMESTAMPTZ NOT NULL,
  category     TEXT NOT NULL,
  description  TEXT NOT NULL,
  status       TEXT NOT NULL CHECK (status IN ('open', 'resolved')),
  resolved_by  TEXT REFERENCES employees(id),
  shift_id     TEXT NOT NULL REFERENCES shifts(id)
);

CREATE TABLE IF NOT EXISTS equipment (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  location      TEXT NOT NULL,
  status        TEXT NOT NULL,
  last_service  DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS store_rules (
  id     TEXT PRIMARY KEY,
  key    TEXT NOT NULL UNIQUE,
  value  TEXT NOT NULL,
  note   TEXT
);

CREATE TABLE IF NOT EXISTS decisions (
  id           TEXT PRIMARY KEY,
  asked_at     TIMESTAMPTZ NOT NULL,
  employee_id  TEXT NOT NULL REFERENCES employees(id),
  question     TEXT NOT NULL,
  verdict      TEXT NOT NULL CHECK (verdict IN ('ALLOW', 'MANAGER_APPROVAL', 'DENY')),
  rule_keys    JSONB NOT NULL DEFAULT '[]'::jsonb,
  evidence     JSONB NOT NULL DEFAULT '{}'::jsonb,
  trace_ref    TEXT,
  resolved_at  TIMESTAMPTZ,
  note         TEXT
);

CREATE INDEX IF NOT EXISTS idx_shifts_date ON shifts (work_date, kind);
CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents (status);
CREATE INDEX IF NOT EXISTS idx_tasks_shift ON tasks (shift_id);
