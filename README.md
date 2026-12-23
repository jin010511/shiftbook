# Shiftbook — every shift inherits everything the last one learned

> Entry for **ContextCon: Remember Everything** (HackerEarth · YugabyteDB / Meko) — **Challenge 7: Show Your Work (Best auditability)**.
> All store data, people, incidents and rules are **SYNTHETIC** (fictional Mirae Café). No real brand, store or person.

Shiftbook is a multi-agent memory layer for café / convenience-store shift teams. One store is one Meko datapack; a night shift's hard-won lesson is already known to the morning shift's agent, with a source and a decision trace for every answer.

**Status (P1–P4 done):** deterministic agents + synthetic seed (P1), **FastAPI REST API + English responsive web UI** (P2–P3), **P4 measurement** — baseline vs Shiftbook benchmark, self-learning before/after numbers, trace completeness, audit report — and **100 automated tests**. The web app runs offline on an in-memory Meko double with one command — no account, key or quota needed. **Next:** English demo video (≤5:00) + slides → HackerEarth submission (due 2027-01-18 16:59 KST).

**For judges — the 2-minute path:** run the app (below) → **Decision & Explain** → pick *Opened cake box* → **Run Auditor** → read the **trace timeline** and the 6-sentence explanation → **Approve & promote to Learnings** → **Audit & Learnings** → **Download audit report (.md)**. Then **Gap Radar** → add an answer → watch Low → High. Results: [`docs/METRICS.md`](docs/METRICS.md) · Submission write-up: [`docs/SUBMISSION.md`](docs/SUBMISSION.md) · Architecture: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · Demo script: [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md). License: MIT.

![Shiftbook architecture](docs/architecture.svg)

![Shift Board — desktop](docs/screenshots/01-shift-board-1440.png)

| Ask (Recall) | Decision & Explain |
|---|---|
| ![Ask (Recall)](docs/screenshots/02-ask-recall-1440.png) | ![Decision & Explain](docs/screenshots/03-decision-explain-1440.png) |
| **Manager approval → Learning** | **Gap Radar (Low → High)** |
| ![Approved decision](docs/screenshots/04-decision-approved-1440.png) | ![Gap Radar](docs/screenshots/06-gap-radar-after-1440.png) |

Mobile (390 px): [Shift Board](docs/screenshots/08-shift-board-390.png) · [Decision](docs/screenshots/09-decision-explain-390.png) · [Gap Radar](docs/screenshots/10-gap-radar-390.png). More: [Audit & Learnings](docs/screenshots/07-audit-learnings-1440.png) · [Gap Radar before](docs/screenshots/05-gap-radar-before-1440.png).

- **Scribe** records shift notes and the 4-question debrief into Meko conversations + memories.
- **Recall** answers everyday questions with citations (memory / knowledge / conversation), a confidence band and what is missing.
- **Auditor** decides sensitive questions (refunds, delivery access, age checks) with Postgres `store_rules` + Meko evidence, emits a Decision Card and a 2-minute explanation, and stores the card as a Meko artifact.
- **Handover** writes the next-shift **Handoff Brief** from open tasks/incidents (Postgres) + context search, and stores it as an artifact.
- **Gapkeeper** finds what the store does not know yet (Meko self-learning `selflearning_*`; local fallback probe) and verifies the fix before/after.

The reasoning engines are **deterministic** (rule engine + search evidence): no paid LLM key is required; an LLM adapter is optional and only polishes wording.

---

## Quickstart — run the web app offline (recommended)

```bash
git clone https://github.com/jin010511/shiftbook.git
cd shiftbook
python3 -m pip install -r requirements.txt     # fastapi · uvicorn · pytest (+ optional psycopg)
python3 -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000
```

With no Meko credentials configured the API starts in **FakeMeko** mode: an in-memory Meko double seeded with the 20 synthetic memories and 7 KB documents, with a prewarmed gap probe and today's handoff briefs so every tab is populated on first load. The header shows `Meko: demo (FakeMeko)` and `SYNTHETIC DEMO DATA`.

CLI without a browser:

```bash
python3 -m backend.cli status                 # synthetic store summary
python3 -m backend.cli demo --meko fake       # 4 demo scenes against the in-memory Meko double
python3 -m backend.cli report --out audit-report.md   # Markdown audit report from the audit log + traces
python3 -m backend.eval_bench --meko fake     # baseline vs Shiftbook benchmark (15 questions + 4 gap probes)
python3 -m pytest                             # 100 tests (74 core + 18 API + 8 P4 bench/report)
```

`--meko fake` uses `backend/meko_fake.py` — a deterministic double that mirrors Meko's call surface (conversations, memory, memory_promote, context_search buckets, artifacts, token usage).

### Meko mode for the API (`SHIFTBOOK_MEKO`)

| Value | Behaviour |
|---|---|
| `fake` | Always use FakeMeko (offline, no quota). |
| `auto` (default) | Use local/cloud Meko when `MEKO_MODE` + token + `MEKO_DATAPACK_ID` are set; otherwise fall back to FakeMeko. |
| `local` / `cloud` | Explicit Meko client (`MEKO_MCP_URL`, `MEKO_API_KEY` / `MEKO_LOCAL_TOKEN`, `MEKO_DATAPACK_ID`). If the endpoint is unreachable the API falls back to FakeMeko and says so in `/api/health`. |

```bash
SHIFTBOOK_MEKO=local MEKO_MODE=local MEKO_LOCAL_TOKEN=... MEKO_DATAPACK_ID=<uuid> \
  python3 -m uvicorn backend.api:app --port 8000
```

---

## Web UI (plain HTML/CSS/JS — no build step)

`frontend/` is three static files (`index.html`, `styles.css`, `app.js`) served by FastAPI at `/` and `/static/*`. Tone: warm café operations (cream background, espresso text, sage / amber / terracotta status badges) instead of generic gradient dashboards. `SYNTHETIC DEMO DATA` is pinned in the header.

| Tab | What it shows | API it calls |
|---|---|---|
| **Shift Board** | Today's OPEN/CLOSE shifts, checklist with undone items highlighted, incidents, inherited/outgoing **Handoff Brief**, 4-question debrief form, **Acknowledge** (next shift), date picker over the 21 synthetic days | `GET /api/shifts`, `GET /api/shifts/{id}`, `POST /api/handover`, `POST /api/handover/acknowledge` |
| **Ask (Recall)** | Example questions → answer with confidence band, bucket counts, citation cards (Memory / Knowledge / Learning / Conversation, date · author · status · score) and "what is missing". Sensitive questions are routed to the Auditor and offer to open the full Decision Card. | `POST /api/ask` |
| **Decision & Explain** | Six scenarios or a custom question → **ALLOW / MANAGER_APPROVAL / DENY** card with rules table (`store_rules` key = value), reasons, what would change the answer, next steps, Meko evidence, 6-sentence explanation, trace timeline (agent · tool · result · ms, `trace_ref`, artifact hash). Manager can **Approve & promote to Learnings** (`memory_add` + `memory_promote`) or **Re-run** (trace & resume). | `POST /api/decide`, `POST /api/decide/{id}/approve`, `POST /api/decide/{id}/rerun`, `GET /api/decisions/{id}` |
| **Gap Radar** | Four probe questions with before band/score; Low-band questions are open gaps. Manager adds a one-line answer → `memory_add` + `memory_promote` → probe re-run shows **Low → High** (e.g. 0.36 → 0.90) and the open gap badge decrements. | `GET /api/gaps`, `POST /api/gaps/resolve`, `POST /api/gaps/probe` |
| **Audit & Learnings** | Promoted Learnings vs private/candidate memories, and the audit log of decisions (verdict, rule keys, trace ref, manager note), learnings, handoff briefs + acknowledgements and gap answers — filterable by role (**All / Manager / Staff / New Hire**). "Open card →" reopens any decision. **Download audit report (.md)** renders the audit log + runtime decision traces as one Markdown file. | `GET /api/audit?role=`, `GET /api/memories`, `GET /api/audit/report` |

**View as** (header) switches between Manager (Ji-woo Han), Staff (Do-yun Kang) and New Hire (Hana Seo): it sets the "Asked by" person and whether approval / gap-answer controls are enabled (the API still enforces that only the manager may promote). Layout was verified at **1440 px** and **390 px** with zero horizontal overflow and zero console errors.

---

## API reference

OpenAPI docs: `http://127.0.0.1:8000/docs`.

| Method & path | Purpose |
|---|---|
| `GET /api/health` | Meko mode, datapack status (docs, memories promoted/private, self-learning mode), store summary, gap counts, demo date |
| `GET /api/employees` | 9 employees with sharing role key (`manager` / `staff` / `new_hire`) |
| `GET /api/shifts?work_date=YYYY-MM-DD` | 42 shifts with progress, undone count, incidents, handover status |
| `GET /api/shifts/{shift_id}` | Shift detail: checklist tasks, incidents, open incidents, next shift, inherited brief, outgoing handoff record |
| `POST /api/ask` | `{question, employee_id}` → Recall answer card (citations, band, missing, buckets) or Auditor decision card + explanation when the question is sensitive |
| `POST /api/decide` | `{question, employee_id}` → Auditor Decision Card (verdict, rule keys + rules table, reasons, what would change, next steps, evidence, trace, trace_ref, artifact hash) + 6-sentence explanation |
| `GET /api/decisions` / `GET /api/decisions/{id}` | Decision list / one card (runtime cards keep their trace; seed decisions D01–D10 are read-only views) |
| `POST /api/decide/{id}/approve` | `{manager_id, note}` → `memory_add` + `memory_promote`; 403 for non-managers, 409 if already approved |
| `POST /api/decide/{id}/rerun` | `{employee_id}` → re-run the same question with a fresh trace (trace & resume) |
| `GET /api/handover` / `GET /api/handover/{shift_id}` | Stored Handoff Brief record(s) + acknowledgement state |
| `POST /api/handover` | `{shift_id, employee_id?, debrief?, gap_questions?}` → Handover writes the brief (artifact) and optionally records the 4-question debrief + candidate memory |
| `POST /api/handover/acknowledge` | `{shift_id, employee_id}` → next shift acknowledges the brief |
| `GET /api/gaps` | Gapkeeper probes: before band/score/top hit, status (`open` / `covered` / `resolved`), manager answer, after band/score |
| `POST /api/gaps/resolve` | `{gap_id or question, answer, manager_id}` → manager answer as promoted Learning + re-run before/after scores (403 for non-managers) |
| `POST /api/gaps/probe` | Re-scan all probe questions |
| `GET /api/memories?status=promoted\|private` | Memory list (seed 20 + runtime) with claim type, author, role, dates, status |
| `GET /api/rules` / `GET /api/incidents?status=` | 12 `store_rules` / 30 incidents |
| `GET /api/audit?role=all\|manager\|staff\|new_hire` | Audit log events + learnings + private memories + decisions + stats, filtered by employee role |
| `GET /api/audit/report` | Markdown audit report (`text/markdown`, attachment) generated from the audit log + runtime decision traces: summary, decision log, traces, Learnings, handoffs, gap answers, event timeline |

The API is synchronous and guarded by a per-app lock for mutations; state lives in the process (a demo server), so one `--port 8000` server keeps approvals, gap answers and briefs for the session.

---

## Quickstart with the open-source local Meko (recommended for development)

Local Meko is Apache-2.0 and unlimited (no quota). Install and start it:

```bash
curl -fsSL https://mekodata.ai/install.sh | sh -s -- --no-service --non-interactive
export PATH="$HOME/.local/bin:$PATH"
meko start                                    # http://127.0.0.1:7777  (MCP: /mcp)
meko token                                    # local client token -> store it in your vault as MEKO_LOCAL_TOKEN
```

Create the `shiftbook-mirae` datapack and seed the synthetic context:

```bash
# 1) create the datapack (REST; keep the returned datapack_id)
curl -s -X POST http://127.0.0.1:7777/api/v1/datapacks \
  -H "Authorization: Bearer $MEKO_LOCAL_TOKEN" -H "User-Agent: shiftbook/0.1" \
  -H "Content-Type: application/json" \
  -d '{"name":"shiftbook-mirae","description":"Shiftbook - Mirae Cafe (synthetic)"}'

# 2) point Shiftbook at it
export MEKO_MODE=local
export MEKO_DATAPACK_ID=<datapack_id>

# 3) seed KB (7 docs), memories (20 add + 12 promote), past handoff artifacts (3)
python3 -m backend.seed_meko --meko local --full

# 4) run the demo scenes, the P4 benchmark and the 15-question context_search smoke
python3 -m backend.cli demo --meko local
python3 -m backend.eval_bench --meko local      # same harness as the offline one, against real local Meko
python3 -m backend.eval_smoke --meko local

# 5) or serve the API + web UI against local Meko
SHIFTBOOK_MEKO=local python3 -m uvicorn backend.api:app --port 8000
```

Notes:
- Local Meko **requires a `conversation_id` on MCP calls** (trace attribution). The client wrapper opens one conversation per agent/shift (`open_conversation`).
- Local Meko's default build does **not** register the four `selflearning_*` tools (Cloud does). `GapkeeperAgent.status()` returns `available: false` there and the deterministic `probe()` fallback is used instead — the API reports this as `self-learning: probe-fallback`.
- Neither local nor Cloud exposes `amp_*` tools at this time.

## Meko Cloud status (2026-12-23)

- Account: Naver account (Free tier) — created and email-verified.
- API key: vault named secret **`MEKO_API_KEY`** (never written to this repo or `.env`).
- Free limits measured on the portal Usage page: Datapacks 0/10 · Conversation turns 0/1,000 · Workbench tokens 0/10M · KB storage 0 B/100 MB (max file 5 MB) · Memory searches 0/1,000 · KB searches 0/1,000 · Memory adds 0/10,000. Context searches (1,000) and searchable conversation turns (2,000) are not shown on the Usage page. All are **one-time allowances and do not reset**.
- **Blocker (upstream):** Meko Cloud `POST /datapacks` returns HTTP 500 `INTERNAL_ERROR` ("Could not create the datapack") and the default datapack never finishes provisioning. This is a known open issue affecting multiple ContextCon teams: [yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589); retry later.
- **Re-checked 2026-12-23 23:45 KST:** issue still **open** (last comment 2026-12-23 06:13 UTC from another ContextCon team, no maintainer reply); `GET /api/v1/datapacks/count` → `{"owned":0,"shared":0,"total":0}`. Free-tier usage meters remain at 0. Development continues on local Meko + FakeMeko.

## Environment variables

| Variable | What |
|---|---|
| `SHIFTBOOK_MEKO` | API Meko mode: `fake` · `auto` (default) · `local` · `cloud` |
| `MEKO_MODE` | Meko target for `auto`/CLI: `cloud` or `local` (default `cloud` in the CLI, `local` for auto) |
| `MEKO_MCP_URL` | MCP endpoint override (default `https://mcp.mekodata.ai/mcp` or `http://127.0.0.1:7777/mcp`) |
| `MEKO_DATAPACK_ID` | Datapack id used as the default `datapack_id` on every tool call |
| `MEKO_API_KEY` | Cloud API token — **vault named secret** (not `.env`) |
| `MEKO_LOCAL_TOKEN` | Local Meko client token — **vault named secret** (not `.env`) |
| `SHIFTBOOK_STORE` | `json` (default) or `postgres` |
| `DATABASE_URL` | Postgres DSN when `SHIFTBOOK_STORE=postgres` (Meko AMP) |

See `.env.example` (names only). `.gitignore` keeps `.env*` and local data out of git.

## Layout

```
shiftbook/                   (repository root = the app directory)
├── data/                    synthetic Mirae Café dataset + generator + Postgres schema/seed
│   ├── generate_seed.py     deterministic generator (run to regenerate everything)
│   ├── mirae_cafe_seed.json 21 days · 9 employees · 42 shifts · 273 tasks · 30 incidents (12 recurring) · 10 decisions
│   ├── evaluation_questions.json  15 evaluation questions (with expected sources + baseline keywords)
│   ├── gap_questions.json   4 gap probes for the Gap Radar demo
│   ├── mirae_cafe_schema.sql  7 tables: employees, shifts, tasks, incidents, equipment, store_rules, decisions
│   └── mirae_cafe_seed.sql    idempotent seed (Postgres / Meko AMP)
├── kb/                      7 synthetic knowledge documents (SOP, chiller manual, POS, allergen, refund, delivery, labor)
├── memories/                20 seed memories (12 promoted candidates, 8 private) — memories.json / memories.md
├── backend/
│   ├── api.py               FastAPI app: REST API + static web UI (fake / local / cloud auto-fallback)
│   ├── meko_mcp.py          minimal MCP Streamable-HTTP client (Cloud + local), conversation helpers, envelope decoding
│   ├── meko_results.py      normalizes context_search payloads (Cloud + local) into citation cards and bands
│   ├── meko_fake.py         deterministic in-memory Meko double for tests/offline demo
│   ├── store.py             JsonStore + PostgresStore (decisions CRUD, rules, roster, tasks, incidents)
│   ├── policy.py            deterministic policy engine: ALLOW / MANAGER_APPROVAL / DENY + rules + what would change
│   ├── agents/              scribe · recall · auditor · handover · gapkeeper
│   ├── shiftbook.py         orchestrator (routes sensitive → Auditor, everyday → Recall; close shift → Handover)
│   ├── cli.py               `python -m backend.cli demo|ask|status|report`
│   ├── seed_meko.py         seed KB docs (3-step upload), memories (+promote), handoff artifacts
│   ├── eval_bench.py        P4 benchmark: baseline vs Shiftbook, self-learning, trace completeness, readability
│   ├── eval_smoke.py        15-question context_search smoke test
│   ├── report.py            Markdown audit report generator (GET /api/audit/report)
│   └── tests/               100 tests (policy, agents, MCP protocol stub, data integrity, store, FastAPI API, P4 bench/report)
├── frontend/                web UI — index.html · styles.css · app.js (vanilla JS, no build step)
├── docs/                    ARCHITECTURE.md · architecture.svg · METRICS.md · SUBMISSION.md · DEMO_SCRIPT.md
│   ├── results/             eval_bench_fake.json · eval_bench_local.json · eval_smoke_local.json
│   └── screenshots/         anonymised demo screenshots (SYNTHETIC DEMO DATA)
├── conftest.py · pytest.ini · requirements.txt
└── LICENSE (MIT) · .env.example · .gitignore
```

## Data (synthetic)

- **Mirae Café** — 21 days (2026-06-01 .. 2026-06-21), 9 employees (manager Ji-woo Han + 8 staff; new hire Hana Seo starts 2026-06-19), 42 shifts (open 07:00–14:00 · close 14:00–22:00), 273 checklist tasks (6 open / 7 close per shift), 30 incidents across **12 recurring categories**, 12 equipment rows, 12 store rules, 10 past decisions, 15 evaluation questions, 4 gap questions, 20 seed memories (12 promoted candidates).
- Every KB document and the dataset carry a `SYNTHETIC` notice.
- The delivery partner rules document **deliberately omits** the after-22:00 kitchen rule: that is the Gap Radar scenario, while the manager ruling lives in memory (M03).
- Gap probe on the demo double: 2 open gaps (G01 staff restroom, G03 water bowls for drivers' dogs) and 2 questions that already have weak (Mid) context.

## Agents and Meko tools

| Agent | Meko calls | Other facts |
|---|---|---|
| Scribe | `conversation_create`, `conversation_add_message`, `memory_add` | shift id / metadata in conversation and memory metadata |
| Recall | `context_search` (memory + knowledge_base + conversation buckets) | answers only with citations; Low band → says "I don't have context for that yet" |
| Auditor | `context_search`, `conversation_add_message` (reasoning + plan), `track_token_usage` (Cloud), `artifact_put` | policy engine reads Postgres `store_rules` + `decisions`; Manager approve → `memory_add` + `memory_promote` |
| Handover | `context_search`, `artifact_put` | reads undone tasks + open incidents from Postgres; brief filename `handoff-brief-<date>-<kind>.md`; a debrief lesson from the same shift is always listed in section 2 |
| Gapkeeper | `selflearning_status` → `selflearning_shortfalls` → `selflearning_verify` (Cloud); local `probe` fallback | manager answer → `memory_add` + `memory_promote` |

## Decisions follow two layers of facts

- **Hard facts (Postgres / Meko AMP)**: amounts, thresholds, times, roster, checklists, incidents, past decisions.
- **Soft lessons (Meko memory → Learnings)**: practical tips, equipment quirks, manager rulings, customer patterns.

The Auditor always checks Postgres rules first, then pulls Meko context as evidence; every card lists the rule keys that decided it and "what would change the answer".

## Results & metrics (P4)

Full tables, methodology and limitations: [`docs/METRICS.md`](docs/METRICS.md) · raw JSON: [`docs/results/`](docs/results/).

| Metric (15 evaluation questions · 4 sensitive · 4 gap probes) | Baseline keyword notes | Shiftbook (local Meko 1.20261215.0) | Shiftbook (offline double) |
|---|---:|---:|---:|
| Expected source in top-3 citations | 15 / 15 | 15 / 15 | 15 / 15 |
| All expected sources in top-3 | 12 / 15 | 13 / 15 | 15 / 15 |
| Answers with a confidence band + dated citations | 0 / 15 | 15 / 15 | 15 / 15 |
| Sensitive questions with a correct, rule-backed verdict | 0 / 4 | **4 / 4** | **4 / 4** |
| Known-unknown probes flagged as gaps | 0 / 4 | — (already answered in the dev datapack) | **2 / 4** |
| Decisions with a `trace_ref` | — | 14 / 14 | 14 / 14 |
| Runtime decision cards with a full trace | — | 4 / 4 | 4 / 4 |
| Self-learning: open gaps before → after | — | — | 2 → 0 (0.36 → 0.90 · 0.30 → 0.75) |
| 2-minute explanation (6 sentences) | none | ~40 s read · Flesch 43 | ~41 s read · Flesch 45 |
| Median latency per question | — | 164 ms | 1.2 ms |

Keywords: keyword baseline is decent at simple retrieval when the corpus contains the answer (we report 15/15 honestly); what it cannot do is decide — no rule layer, no verdict, no confidence band, no gap detection, no trace, no explanation.

## Tests

```bash
python3 -m pytest
# 100 passed
```

Coverage: policy parse/verdicts (every historical decision is re-derived by the engine), sensitivity routing, Recall citations, Auditor card + trace + artifact + promote, Scribe debrief, Handover brief, Gapkeeper probe/answer, Meko MCP protocol stub (SSE initialize, session header, double-wrapped `{"result": "..."}` payloads), data integrity, store CRUD, **18 API tests** (`backend/tests/test_api.py`): health/mode fallback, shifts + detail, ask routing (Recall + all verdicts), decide/trace/persist, manager approve (+403/409), re-run, handover + debrief + acknowledge, gap probe/resolve before→after, memories, audit role filters, validation errors and static UI serving; and **8 P4 tests** (`backend/tests/test_bench_report.py`): baseline search, reading stats, benchmark metrics (citations, verdicts, gaps, self-learning before→after, trace completeness), audit report endpoint + runtime decision trace in the report.

The web UI was additionally walked through end-to-end with Playwright against `uvicorn` at **1440 px** and **390 px**: 48 checks passed (all four tabs, ask → auditor → approve → Learnings, risk card DENY + re-run, gap Low → High 0.36 → 0.90, role filter, audit → open card), 0 console errors, 0 page errors, 0 failed requests, 0 horizontal overflow.

## Known limitations and what is next

- **Meko Cloud datapack provisioning is blocked upstream** ([yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589)): everything was verified against the open-source local Meko server and the in-memory demo double instead.
- `PostgresStore` is written against the Postgres schema but was not executed here (no Postgres server in this environment); `JsonStore` carries the same data and is what the tests exercise. AMP tools are absent from Meko Cloud's MCP tool list (also reported in #589).
- No LLM required: answers are deterministic templates from retrieved citations and rule text. An LLM adapter can be added later for phrasing only.
- API session state (approvals, gap answers, runtime decisions/briefs) is in-process and resets when the server restarts.
- **Honest measurement notes:** the 2-minute explanation figure is a reading-time estimate (200 wpm), not a human reader trial; the baseline is keyword search, not a semantic RAG baseline; latency numbers are localhost. See [`docs/METRICS.md`](docs/METRICS.md) § 5.
- **Next:** P5 — English demo video (≤5:00, script in [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md)) + presentation deck + public demo hosting; P6 — HackerEarth submission (due 2027-01-18 16:59 KST).

## License

MIT — see [`LICENSE`](LICENSE). All data is synthetic.
