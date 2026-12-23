# Architecture & methodology — Shiftbook

![Shiftbook architecture](architecture.svg)

*One store = one Meko datapack. Four agents + a Gapkeeper. Every answer and every verdict is traced.*

---

## 1. What runs where

| Layer | Component | What it does |
|---|---|---|
| **Web UI** | `frontend/` — plain HTML/CSS/JS, no build step | Five tabs: **Shift Board**, **Ask (Recall)**, **Decision & Explain**, **Gap Radar**, **Audit & Learnings**. 1440 px and 390 px layouts. `SYNTHETIC DEMO DATA` is pinned in the header. |
| **API** | `backend/api.py` — FastAPI 0.3.0 | REST + static UI. Synchronous, one per-app lock for mutations. Meko mode `fake` / `auto` / `local` / `cloud` (falls back to FakeMeko and says so in `/api/health`). |
| **Orchestrator** | `backend/shiftbook.py` | Routes a question: sensitive (refund, delivery access, age check, safety) → **Auditor**; everyday → **Recall**. Close shift → **Scribe** debrief → **Handover** brief. |
| **Agents** | `backend/agents/` | `scribe.py` · `recall.py` · `auditor.py` · `handover.py` · `gapkeeper.py` |
| **Policy engine** | `backend/policy.py` | Deterministic: reads Postgres `store_rules`, returns `ALLOW` / `MANAGER_APPROVAL` / `DENY` + reasons + "what would change the answer". Every one of the 10 historical decisions is re-derived by this engine in the tests. |
| **Meko client** | `backend/meko_mcp.py`, `backend/meko_results.py` | Minimal MCP Streamable-HTTP client (Cloud + local), one conversation per agent/shift, citation + confidence-band normalisation. |
| **Store** | `backend/store.py` | `JsonStore` (offline/tests) and `PostgresStore` (Meko AMP schema: `data/mirae_cafe_schema.sql`). |
| **Meko double** | `backend/meko_fake.py` | Deterministic in-memory Meko for offline demo and tests (same call surface: conversations, memory, promote, context_search buckets, artifacts, token usage). |
| **Evaluation** | `backend/eval_bench.py`, `backend/eval_smoke.py` | Baseline vs Shiftbook benchmark, self-learning before/after, trace completeness, explanation readability. |
| **Audit report** | `backend/report.py` | Renders the audit log + decision traces as a downloadable Markdown report (`GET /api/audit/report`, `python -m backend.cli report`). |

The reasoning engines are **deterministic** (rule engine + retrieved evidence): no paid LLM key is required. An LLM adapter is optional and would only polish wording.

---

## 2. Data & processing pipeline

1. **Seed (synthetic).** `data/generate_seed.py` produces 21 days of Mirae Café: 9 employees, 42 shifts, 273 checklist tasks, 30 incidents (12 recurring categories), 12 equipment rows, 12 `store_rules`, 10 past decisions, 15 evaluation questions and 4 gap probes. `backend/seed_meko.py` uploads 7 knowledge-base documents, adds 20 memories, promotes 12 to Learnings, and puts 3 past handoff briefs as artifacts.
2. **Ask.** A staff member asks a question. The orchestrator checks sensitivity. **Recall** calls `context_search` across memory, knowledge-base and conversation buckets and returns an answer card: answer, citations (type, date, author, status, score), a confidence band, and *what is missing*. No source → "I don't have store context for that yet. I won't guess without a source."
3. **Decide.** A sensitive question goes to the **Auditor**: (1) Postgres `store_rules` → policy verdict; (2) `context_search` → Meko evidence; (3) Decision Card with rule keys, reasons, what-would-change, next steps, citations, a 6-sentence explanation, and a **trace** (`store_rules` → `context_search` → `conversation_add_message` → `track_token_usage` → `artifact_put`); (4) `artifact_put` stores the card JSON and returns a sha256 hash; (5) the decision row is saved with its `trace_ref`.
4. **Approve → Learning.** A manager approves the card → `memory_add` + `memory_promote` → it becomes a shared Learning in the knowledge bucket. A non-manager gets `403`.
5. **Re-run (trace & resume).** The same question runs again with a fresh trace after the store's knowledge changes.
6. **Shift close → Handoff Brief.** **Scribe** asks four debrief questions and writes the conversation + a candidate memory. **Handover** reads undone tasks + open incidents (Postgres) and `context_search`, and writes `handoff-brief-<date>-<kind>.md` as an artifact. The next shift acknowledges it.
7. **Gap Radar (self-learning loop).** **Gapkeeper** probes the 4 known-unknown questions; a Low band opens a gap. The manager adds one line → `memory_add` + `memory_promote` → the probe is re-run and the band flips Low → High. On Meko Cloud the four `selflearning_*` tools are used; on local/offline builds the deterministic probe fallback runs.
8. **Audit.** `GET /api/audit` lists decisions, Learnings, private memories, handoffs, acknowledgements and gap answers with role filters. `GET /api/audit/report` renders the same data plus runtime decision traces into Markdown.

---

## 3. Meko at the core — how Shiftbook uses Meko

| Meko feature | How Shiftbook uses it | Where you see it |
|---|---|---|
| **Datapack** | One datapack per store (`shiftbook-mirae`) — isolation, backup and sharing unit | Header pill `shiftbook-mirae` |
| **Conversations** | Shift logs, debriefs, decision reasoning + plan via `conversation_create` / `conversation_add_message` (agent id recorded) | Citation cards (`Conversation`), trace refs |
| **Memory** | `memory_add` — tips, equipment quirks, manager rulings, customer patterns. `context_search` memory bucket | Ask citations, Private memories |
| **Learnings (`memory_promote`)** | Manager approval → shared knowledge for every shift's agent (one-way, manager only) | Decision & Explain → Approve; Audit & Learnings |
| **Knowledge base** | 7 synthetic docs: SOP, chiller manual, POS manual, allergen guide, refund policy, delivery partner rules, labour rules summary | Knowledge citations with document name + score |
| **Artifacts** | `artifact_put` — Handoff Brief and Decision Card JSON, returned with a sha256 `content_hash` | Handoff brief, decision trace (`artifact_hash`) |
| **Decision traces** | Per-turn trace: tool, input, result, duration; `trace_ref` to the conversation message; `track_token_usage` where the deployment provides it | Decision & Explain → trace timeline; audit report |
| **Postgres (Meko AMP)** | Hard facts: employees, shifts, tasks, incidents, equipment, `store_rules`, `decisions` | Shift Board; "Rules that decided it" |
| **Sharing & roles** | Manager = maintainer (promotion, gap answers) · staff = contributor · new hire = viewer; API enforces it | "View as" switch + audit role filter |
| **Self-learning** | `selflearning_status` → `shortfalls` → manager answer → `verify` (Cloud); deterministic probe fallback elsewhere | Gap Radar (Low → High) |
| **Trace and resume** | Re-run a decision after a gap is filled; the new run keeps a fresh trace | "Re-run" button on the Decision Card |

### Where Meko sits in the workflow

- **Before answering**: `context_search` scoped by the agent id and the store datapack.
- **During a decision**: Postgres rules first, Meko evidence second, then the verdict is written to a conversation turn (trace ref) and an artifact.
- **At shift handover**: open tasks (Postgres) + `context_search` lessons → artifact.
- **For gaps**: Low-band probes become Gap Radar items; manager answers are promoted to Learnings.
- **For audit**: the audit report is generated from the same decision rows and traces — not typed by hand.

---

## 4. Hard facts vs soft lessons — two layers of truth

| Layer | Store | Examples |
|---|---|---|
| **Hard facts** | Meko Postgres (AMP) `store_rules` + tables | `refund_limit_krw = 30000`, `refund_over_limit = manager_only`, `opened_food_refund = manager_discretion`, `chiller_alarm_cycles_to_call = 3`, `delivery_to_kitchen_after = 22:00`, `cash_drop_over_krw = 100000`, `age_check_under = 19` |
| **Soft lessons** | Meko memory → Learnings | "Chiller #2 beeps 3 times when the door isn't sealed — push the bottom-left corner until it clicks", "Intercom sometimes needs two presses", "Oat milk is the usual substitute" |

The Auditor always checks Postgres first and then pulls Meko evidence; every card lists the rule keys that decided it and what would change the answer.

The delivery-partner document **deliberately omits** the after-22:00 kitchen rule: that is the Gap Radar scenario, while the manager's ruling lives in memory (`M03`).

---

## 5. Trace anatomy

One decision = one trace, written by the Auditor into the conversation and stored as an artifact:

| # | Agent | Tool | Result |
|---:|---|---|---|
| 1 | auditor | `postgres.store_rules` | verdict + rule keys (`refund_limit_krw`, `opened_food_refund`) |
| 2 | auditor | `context_search` | band, bucket counts, top score, citations |
| 3 | auditor | `conversation_add_message` | `message_id` → this is the decision's `trace_ref` |
| 4 | auditor | `track_token_usage` | token cost (when the deployment has the tool; Cloud does, local 1.20261215.0 does not) |
| 5 | auditor | `artifact_put` | `decision-card-<id>.json` → sha256 `artifact_hash` |

`GET /api/audit/report` prints every runtime card with its steps, rule keys, trace ref, artifact hash and 2-minute explanation; the static rows for the 10 seed decisions carry their `trace_ref` (`trace-d01` … `trace-d10`).

---

## 6. Agents and the Meko tools they call

| Agent | Meko calls | Other facts |
|---|---|---|
| **Scribe** | `conversation_create`, `conversation_add_message`, `memory_add` | shift id / metadata in the conversation and memory metadata; 4-question debrief |
| **Recall** | `context_search` (memory + knowledge_base + conversation buckets) | answers only with citations; Low band → shows what is missing |
| **Auditor** | `context_search`, `conversation_add_message` (reasoning + plan), `track_token_usage` (Cloud), `artifact_put` | policy engine reads Postgres `store_rules` + `decisions`; manager approve → `memory_add` + `memory_promote` |
| **Handover** | `context_search`, `artifact_put` | reads undone tasks + open incidents; brief filename `handoff-brief-<date>-<kind>.md`; a debrief lesson from the same shift is always listed |
| **Gapkeeper** | `selflearning_status` → `selflearning_shortfalls` → `selflearning_verify` (Cloud); local `probe` fallback | manager answer → `memory_add` + `memory_promote` |

---

## 7. Folder structure

```
shiftbook/   (repository root)
├── data/                     synthetic Mirae Café dataset + generator + Postgres schema/seed
│   ├── generate_seed.py
│   ├── mirae_cafe_seed.json  21 days · 9 employees · 42 shifts · 273 tasks · 30 incidents · 10 decisions
│   ├── evaluation_questions.json   15 evaluation questions (expected sources + baseline keywords)
│   ├── gap_questions.json          4 gap probes (known-unknowns)
│   ├── mirae_cafe_schema.sql       7 tables
│   └── mirae_cafe_seed.sql         idempotent seed (Postgres / Meko AMP)
├── kb/                       7 synthetic knowledge documents
├── memories/                 20 seed memories (12 promoted, 8 private)
├── backend/
│   ├── api.py                FastAPI REST API + static web UI (fake / auto / local / cloud)
│   ├── shiftbook.py          orchestrator
│   ├── agents/               scribe · recall · auditor · handover · gapkeeper
│   ├── policy.py             deterministic policy engine
│   ├── store.py              JsonStore + PostgresStore
│   ├── meko_mcp.py           MCP Streamable-HTTP client
│   ├── meko_results.py       context_search → citation cards + confidence bands
│   ├── meko_fake.py          deterministic in-memory Meko double
│   ├── seed_meko.py          seed KB, memories (+promote), handoff artifacts
│   ├── eval_bench.py         P4 benchmark: baseline vs Shiftbook, self-learning, trace, readability
│   ├── eval_smoke.py         15-question context_search smoke
│   ├── report.py             Markdown audit report generator
│   ├── cli.py                demo | ask | status | report
│   └── tests/                100 tests
├── frontend/                 index.html · styles.css · app.js (vanilla JS, no build step)
├── docs/                     ARCHITECTURE · METRICS · SUBMISSION · DEMO_SCRIPT · results/ · screenshots/
├── conftest.py · pytest.ini · requirements.txt · .env.example · .gitignore · LICENSE
└── README.md
```

---

## 8. Data (synthetic)

- **Mirae Café** — 21 days (2026-06-01 … 2026-06-21), 9 employees (manager Ji-woo Han + 8 staff; new hire Hana Seo starts 2026-06-19), 42 shifts (open 07:00–14:00 · close 14:00–22:00), 273 checklist tasks, 30 incidents across 12 recurring categories, 12 equipment rows, 12 store rules, 10 past decisions, 15 evaluation questions, 4 gap questions, 20 seed memories (12 promoted).
- Every KB document and the dataset carry a `SYNTHETIC` notice. No real brand, store or person.

---

## 9. Mermaid source (for editors that render Mermaid)

```mermaid
flowchart TB
  UI["Web UI — Shift Board · Ask (Recall) · Decision & Explain · Gap Radar · Audit & Learnings"]
  API["FastAPI backend — api.py + Shiftbook orchestrator"]
  subgraph AG["Agents (deterministic)"]
    S[Scribe] --- H[Handover] --- R[Recall] --- A[Auditor] --- G[Gapkeeper]
  end
  POL["Policy engine — store_rules → ALLOW / MANAGER_APPROVAL / DENY"]
  subgraph MK["Meko datapack — shiftbook-mirae"]
    CV[Conversations]
    MEM[Memory → Learnings]
    KB[Knowledge base · 7 docs]
    ART[Artifacts · brief · decision card]
    TR[Decision traces · context_search]
    SL[Self-learning · Gap Radar]
  end
  subgraph PG["Meko Postgres (AMP)"]
    T1[employees · shifts · tasks]
    T2[incidents · equipment]
    T3[store_rules]
    T4[decisions · trace_ref]
  end
  RPT["GET /api/audit/report → Markdown audit report"]

  UI -->|HTTP JSON| API --> AG
  A --> POL
  AG -->|MCP Streamable HTTP| MK
  AG -->|SQL| PG
  T4 --> RPT
  TR --> RPT
  ART --> RPT
```
