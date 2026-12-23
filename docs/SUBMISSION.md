# Shiftbook — ContextCon submission write-up

> **ContextCon: Remember Everything** (HackerEarth · YugabyteDB / Meko) · **Challenge 7 — Show Your Work (Best auditability)**
> Submission deadline: **2027-01-18 16:59 KST** (2027-01-17 23:59 PT)
> This document follows the eight sections of the official ContextCon Inspiration Guide.
> All store data, people, incidents and rules are **SYNTHETIC** (fictional Mirae Café).

---

## 01 · Team details

| | |
|---|---|
| **Team name** | Shiftbook |
| **Team members** | Jin Gyu Kim (solo builder) — GitHub [@jin010511](https://github.com/jin010511) |
| **Country** | South Korea |
| **Repository** | https://github.com/jin010511/shiftbook (public, MIT) |

---

## 02 · Problem statement

### "Who decided that?": the missing explanation at shift handover

**Challenge — Show Your Work:** *Anyone should be able to answer "why did the agent do that?" in 2 minutes.*

**Problem background.** In cafés, convenience stores and bakeries, what a shift learns is left in
chats, paper notes and drawers. The night shift works out why the chiller beeps, how to reset the oven
timer, and what the manager ruled about opened-food refunds — and the morning shift starts from
scratch. When an answer is finally written down, nobody can say who decided it, on what grounds, or
whether it is still true. Staff ask the same questions every week; new hires learn the store by
trial and error.

**Why it matters.** A refund, an age check or a delivery driver entering the kitchen after 22:00 are
small decisions with real money and safety consequences. If an AI agent answers them, the answer must
be explainable to the part-time worker, the manager and an auditor — in plain language, with the
rule and the source it came from. Logs that show *what* happened but not *why* cannot be trusted,
audited or fixed.

---

## 03 · Solution summary

**Why this problem was chosen.** Shift teams already run on memory; they just have nowhere to keep
it. Meko's datapack + memory + Learnings + self-learning model fits a store naturally: one store is
one datapack, and a manager's confirmation is a promotion to shared knowledge.

**Proposed solution.** **Shiftbook** is a multi-agent memory layer for café / convenience-store shift
teams. One store is one Meko datapack. Five agents work over it:

- **Scribe** records the shift: conversations, the four-question debrief, candidate memories.
- **Recall** answers everyday questions with citations (memory / knowledge / learning / conversation),
  a confidence band and *what is missing* — and says "I don't have store context for that yet" instead
  of guessing.
- **Auditor** decides sensitive questions (refunds, delivery access, age checks) with Postgres
  `store_rules` first, then Meko evidence, and emits a Decision Card: verdict, rules that decided it,
  reasons, what would change the answer, next steps, a 6-sentence explanation, a trace and an artifact.
- **Handover** writes the next shift's Handoff Brief from undone tasks and open incidents (Postgres)
  plus context search — stored as a Meko artifact.
- **Gapkeeper** finds what the store does not know yet (Meko self-learning; deterministic probe
  fallback) and verifies the fix before/after.

A manager's approval is one click: the decision becomes a **Learning** (`memory_add` +
`memory_promote`) every shift's agent can use. Every answer and verdict carries its sources and its
trace; the audit report is generated from the same trace data.

**Expected impact.**

- A new hire's first solo shift inherits everything the last shift learned.
- Every sensitive answer names the store rule that decided it — explainable in under two minutes.
- Repeated issues stop being re-solved; the manager's rulings compound in shared memory.
- An audit report can be produced from the traces at any time, without anyone typing it.

---

## 04 · Technical approach & implementation

### Solution workflow

1. **Seed** — 21 synthetic days of Mirae Café: 9 employees, 42 shifts, 273 tasks, 30 incidents,
   12 equipment rows, 12 `store_rules`, 10 past decisions, 7 knowledge-base documents, 20 memories
   (12 promoted), 3 past handoff artifacts.
2. **Ask** — a staff member asks. Sensitive question? → Auditor. Everyday → Recall
   (`context_search`, citations, band, missing).
3. **Decide** — Auditor: Postgres `store_rules` → verdict → `context_search` evidence →
   Decision Card + explanation → `conversation_add_message` (trace ref) → `track_token_usage` →
   `artifact_put` (decision-card JSON, sha256) → decision row.
4. **Approve → Learning** — manager clicks Approve → `memory_add` + `memory_promote`.
5. **Re-run (trace & resume)** — the question is run again with a fresh trace after knowledge changes.
6. **Close shift → Handoff Brief** — Scribe debrief → Handover brief artifact → next shift
   acknowledges.
7. **Gap Radar** — self-learning probe → Low band = gap → manager answers one line → re-probe shows
   Low → High.
8. **Audit** — Audit & Learnings tab (role-filtered) + downloadable Markdown audit report
   (`GET /api/audit/report`).

### Key features

- **End-to-end decision traces** — every decision has ≥5 traced steps, a `trace_ref` and an artifact hash.
- **Plain-language explainer** — fixed 6-sentence template: asked → checked → sources → what decided
  it → what would change it → next step (~40 s read).
- **Audit report generator** — Markdown report built from the audit log and runtime decision traces.
- **Trace & resume** — re-run a decision after new knowledge; each run keeps its own trace.
- **Two layers of truth** — Postgres (AMP) for hard facts/rules, Meko memory/Learnings for soft lessons.
- **Role-scoped sharing** — manager (maintainer) · staff (contributor) · new hire (viewer); the API
  enforces who may promote or answer a gap.
- **Works offline** — deterministic engines, no LLM key; the whole web app runs on an in-memory Meko
  double with one command.

### Technology stack

| Layer | Stack |
|---|---|
| Frontend | Plain HTML / CSS / JavaScript (no build step), responsive 1440 px + 390 px |
| Backend | Python 3.12 · FastAPI · uvicorn · Pydantic |
| Context layer | Meko via MCP Streamable HTTP (Cloud `mcp.mekodata.ai/mcp` or open-source local Meko) — datapack, conversations, memory, Learnings, knowledge base, artifacts, decision traces, self-learning |
| Hard facts | Meko Postgres (AMP) — `employees`, `shifts`, `tasks`, `incidents`, `equipment`, `store_rules`, `decisions` |
| Reasoning | Deterministic policy engine + retrieved evidence (no LLM required; LLM adapter optional) |
| Tests / eval | pytest (100 tests) · `backend/eval_bench.py` · `backend/eval_smoke.py` |

### Meko at the core — how Shiftbook uses Meko

| Meko feature | How Shiftbook uses it |
|---|---|
| Datapack | One workspace per store (`shiftbook-mirae`) |
| Conversations | Shift logs, debriefs, decision reasoning + plan (`conversation_add_message`, agent id in metadata) |
| Memory | `memory_add` — tips, equipment quirks, manager rulings, customer patterns |
| Learnings | Manager approval → `memory_promote` → shared knowledge, searched from the knowledge bucket |
| Knowledge base | 7 synthetic documents: SOP, chiller manual, POS manual, allergen guide, refund policy, delivery partner rules, labour rules summary |
| Artifacts | Handoff Brief and Decision Card JSON with sha256 `content_hash` |
| Decision traces | Per-turn tool/input/result/duration, `trace_ref`, `track_token_usage` (Cloud), portal trace view |
| Postgres (AMP) | Hard facts and `store_rules` (thresholds, times, limits) read by the policy engine |
| Sharing & roles | Manager = maintainer · staff = contributor · new hire = viewer |
| Self-learning | `selflearning_status` / `shortfalls` / `verify` → Gap Radar (local probe fallback) |
| Trace and resume | Re-run a decision from its question with a fresh trace |

### Where Meko sits in the workflow

- **Before answering:** `context_search` scoped by agent id and the store datapack.
- **During a decision:** Postgres rules first → Meko evidence → verdict written to a conversation turn
  and stored as an artifact.
- **At shift handover:** open tasks (Postgres) + `context_search` lessons → Handoff Brief artifact.
- **For gaps:** Low-band probes → Gap Radar → manager answer → Learning → re-probe.
- **For audit:** the report reads the decision rows and traces back out.

### Meko setup & configuration

| Setting | Value |
|---|---|
| MCP endpoint | `https://mcp.mekodata.ai/mcp` (Cloud) · `http://127.0.0.1:7777/mcp` (local) |
| Auth | `Authorization: Bearer <key>` + `User-Agent` header; key kept in the environment / secret vault, never in the repo |
| Datapack | `shiftbook-mirae` (one per store) |
| Agent ids | `scribe` · `recall` · `auditor` · `handover` · `gapkeeper` |
| Roles | Manager (maintainer) · Staff (contributor) · New Hire (viewer) |
| Trace unit | One conversation per agent/shift; Auditor decision turn carries reasoning + plan; `trace_ref` = message id |
| Tokens & latency | `track_token_usage` per Auditor turn (Cloud); per-step `duration_ms` in the trace |
| Local Meko | v1.20261215.0, Apache-2.0, unlimited — used for development and the local benchmark |

> **Cloud status (2026-12-23).** Meko Cloud account + API key are created and verified, but
> `POST /datapacks` returns HTTP 500 and the default datapack never finishes provisioning
> ([yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589), open, affecting multiple
> ContextCon teams). Shiftbook was therefore developed and measured on the open-source **local
> Meko** server and the deterministic **FakeMeko** double; `SHIFTBOOK_MEKO=cloud` is wired and ready
> once the upstream issue clears.

### Reference code

| What | Where |
|---|---|
| MCP client (Streamable HTTP, `User-Agent`, conversation helper) | `backend/meko_mcp.py` |
| Citation / band normalisation | `backend/meko_results.py` |
| Auditor (rules → evidence → trace → artifact) | `backend/agents/auditor.py` |
| Policy engine | `backend/policy.py` |
| Seed (KB upload, memory add + promote, artifacts) | `backend/seed_meko.py` |
| Audit report generator | `backend/report.py` |
| Benchmark | `backend/eval_bench.py` |

---

## 05 · Innovation

**Assumptions · Constraints · Justification**

| Assumptions | Constraints | Justification |
|---|---|---|
| A store's rules fit in a small, explicit rule table; hard facts belong in Postgres, lessons in Meko memory | Synthetic store data; no real brand, store or person | Two layers of truth make a verdict auditable: numbers from SQL, experience from memory |
| A manager will confirm a ruling (approval → Learning) | Meko Cloud datapack provisioning blocked upstream (#589) → local Meko + offline double | Deterministic engines mean the result is reproducible, testable and cheap — and works with no LLM key |
| A 6-sentence template is enough to explain a decision | Meko API keys are account-wide, max 10 active; free-tier limits are one-time | Every answer cites sources; no source → "I won't guess without a source" |

**What is new**

- **Shift handover as the memory unit.** Not a support ticket or a loan application: the fresh angle
  is the *time axis* — a night shift's lesson should already be known to the morning shift's agent.
- **A manager's click is a Learning.** Approval maps 1:1 to Meko `memory_promote`; the audit trail
  and the shared knowledge are the same event.
- **Gap Radar as a first-class screen.** Meko self-learning ("what does the store not know yet?")
  is a visible tab, not an API detail: Low band → gap → one-line answer → Low → High.
- **Traces as the product.** Every answer and verdict carries citations, a confidence band, a trace
  and an artifact hash; the audit report is generated from them, not written by hand.

---

## 06 · Architecture & methodology

![Architecture](architecture.svg)

Full detail: [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) · diagram: [`docs/architecture.svg`](architecture.svg)

**Data & processing pipeline.** Seed (synthetic Mirae Café) → agents over Meko (MCP) and Postgres
(SQL) → Recall answer cards / Auditor decision cards → trace + artifact → audit log → audit report.
Gapkeeper probes the known-unknowns; manager answers are promoted to Learnings and re-probed.

**Folder structure** (see `docs/ARCHITECTURE.md` § 7 for the annotated tree):

```
shiftbook/   (repository root)
├── data/         synthetic dataset, generator, Postgres schema/seed, 15 evaluation questions, 4 gap probes
├── kb/           7 synthetic knowledge documents
├── memories/     20 seed memories (12 promoted, 8 private)
├── backend/      api.py · shiftbook.py · agents/ · policy.py · store.py · meko_mcp.py · meko_fake.py
│                 seed_meko.py · eval_bench.py · eval_smoke.py · report.py · cli.py · tests/
├── frontend/     index.html · styles.css · app.js
├── docs/         ARCHITECTURE · METRICS · SUBMISSION · DEMO_SCRIPT · results/ · screenshots/
└── README.md
```

---

## 07 · Results & metrics

Full detail and methodology: [`docs/METRICS.md`](METRICS.md) · raw JSON: [`docs/results/`](results/)

| Metric | Baseline (keyword notes) | Shiftbook |
|---|---:|---:|
| Evaluation questions | 15 | 15 |
| Expected source in top-3 citations | 15 / 15 | 15 / 15 |
| All expected sources in top-3 | 12 / 15 | 15 / 15 (offline double) · 13 / 15 (local Meko) |
| Answers with confidence band + dated citations | 0 / 15 | 15 / 15 |
| Sensitive questions with a correct, rule-backed verdict | 0 / 4 | **4 / 4** |
| Known-unknown probes flagged as gaps | 0 / 4 | **2 / 4** Low probes |
| Decisions with a `trace_ref` | — | 14 / 14 |
| Runtime decision cards with a full trace | — | 4 / 4 |
| Self-learning: open gaps before → after | — | 2 → 0 (0.36 → 0.90 · 0.30 → 0.75) |
| 2-minute explanation | none | 6 sentences · ~135 words · **~40 s** read |
| Median latency per question | — | 164 ms (local Meko) · 1.2 ms (offline double) |

**Methodology.** Fixed 15-question set from the synthetic dataset with expected sources; baseline =
token-overlap keyword search over every KB block and memory, top 3; Shiftbook = the real
Recall/Auditor router. The 4 known-unknown probes come from `data/gap_questions.json`; the fresh-state
self-learning loop is measured on the deterministic FakeMeko double. Latency is wall-clock per
question in this workspace (localhost, single process). The 2-minute figure is a reading-time
estimate at 200 wpm — a human reader trial has not been run yet (see METRICS § 5).

---

## 08 · Prototype demonstration

| Field | Value |
|---|---|
| **Demo video** | _To be added before submission — 5:00 English walkthrough, script in [`docs/DEMO_SCRIPT.md`](DEMO_SCRIPT.md)_ |
| **Live demo** | Runs locally: `git clone https://github.com/jin010511/shiftbook.git && cd shiftbook && python3 -m uvicorn backend.api:app --port 8000` → `http://127.0.0.1:8000` (FakeMeko, offline). Public hosted URL: _not yet deployed_ |
| **GitHub repository** | https://github.com/jin010511/shiftbook |
| **License** | MIT (see [`LICENSE`](../LICENSE)) |
| **Source code** | Same as the GitHub repository |
| **Documentation** | [`README.md`](../README.md) · [`docs/ARCHITECTURE.md`](ARCHITECTURE.md) · [`docs/METRICS.md`](METRICS.md) · [`docs/DEMO_SCRIPT.md`](DEMO_SCRIPT.md) |
| **Presentation slides** | _To be added before submission_ |
