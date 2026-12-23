# Shiftbook — every shift inherits everything the last one learned

> Entry for **ContextCon: Remember Everything** (HackerEarth · YugabyteDB / Meko) — **Challenge 7: Show Your Work (Best auditability)**.
> All store data, people, incidents and rules are **SYNTHETIC** (fictional Mirae Café). No real brand, store or person.

Shiftbook is a multi-agent memory layer for café / convenience-store shift teams. One store is one Meko datapack; a night shift's hard-won lesson is already known to the morning shift's agent, with a source and a decision trace for every answer.

- **Scribe** records shift notes and the 4-question debrief into Meko conversations + memories.
- **Recall** answers everyday questions with citations (memory / knowledge / conversation), a confidence band and what is missing.
- **Auditor** decides sensitive questions (refunds, delivery access, age checks) with Postgres `store_rules` + Meko evidence, emits a Decision Card and a 2-minute explanation, and stores the card as a Meko artifact.
- **Handover** writes the next-shift **Handoff Brief** from open tasks/incidents (Postgres) + context search, and stores it as an artifact.
- **Gapkeeper** finds what the store does not know yet (Meko self-learning `selflearning_*`; local fallback probe) and verifies the fix before/after.

The reasoning engines are **deterministic** (rule engine + search evidence): no paid LLM key is required; an LLM adapter is optional and only polishes wording.

---

## Quickstart (offline, no network, no quota)

```bash
cd app
python3 -m backend.cli status                 # synthetic store summary
python3 -m backend.cli demo --meko fake       # 4 demo scenes against an in-memory Meko double
python3 -m pytest                             # 74 unit tests
```

`--meko fake` uses `backend/meko_fake.py` — a deterministic double that mirrors Meko's call surface (conversations, memory, memory_promote, context_search buckets, artifacts, token usage).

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

# 4) run the demo scenes and the 15-question context_search smoke
python3 -m backend.cli demo --meko local
python3 -m backend.eval_smoke --meko local
```

Notes:
- Local Meko **requires a `conversation_id` on MCP calls** (trace attribution). The client wrapper opens one conversation per agent/shift (`open_conversation`).
- Local Meko's default build does **not** register the four `selflearning_*` tools (Cloud does). `GapkeeperAgent.status()` returns `available: false` there and the deterministic `probe()` fallback is used instead.
- Neither local nor Cloud exposes `amp_*` tools at this time (see `evidence/meko-setup-notes.md`).

## Meko Cloud status (2026-12-23)

- Account: Naver account (Free tier) — created and email-verified.
- API key: vault named secret **`MEKO_API_KEY`** (never written to this repo or `.env`).
- Free limits measured on the portal Usage page: Datapacks 0/10 · Conversation turns 0/1,000 · Workbench tokens 0/10M · KB storage 0 B/100 MB (max file 5 MB) · Memory searches 0/1,000 · KB searches 0/1,000 · Memory adds 0/10,000. Context searches (1,000) and searchable conversation turns (2,000) are not shown on the Usage page. All are **one-time allowances and do not reset**.
- **Blocker (upstream):** Meko Cloud `POST /datapacks` returns HTTP 500 `INTERNAL_ERROR` ("Could not create the datapack") and the default datapack never finishes provisioning. This is a known open issue affecting multiple ContextCon teams: `yugabyte/meko#589`. Tracked in `../evidence/meko-setup-notes.md`; retry later.

## Environment variables

| Variable | What |
|---|---|
| `MEKO_MODE` | `cloud` or `local` (default `cloud`) |
| `MEKO_MCP_URL` | MCP endpoint override (default `https://mcp.mekodata.ai/mcp` or `http://127.0.0.1:7777/mcp`) |
| `MEKO_DATAPACK_ID` | Datapack id used as the default `datapack_id` on every tool call |
| `MEKO_API_KEY` | Cloud API token — **vault named secret** (not `.env`) |
| `MEKO_LOCAL_TOKEN` | Local Meko client token — **vault named secret** (not `.env`) |
| `SHIFTBOOK_STORE` | `json` (default) or `postgres` |
| `DATABASE_URL` | Postgres DSN when `SHIFTBOOK_STORE=postgres` (Meko AMP) |

See `.env.example` (names only). `.gitignore` keeps `.env*` and local data out of git.

## Layout

```
app/
├── data/                    synthetic Mirae Café dataset + generator + Postgres schema/seed
│   ├── generate_seed.py     deterministic generator (run to regenerate everything)
│   ├── mirae_cafe_seed.json 21 days · 9 employees · 42 shifts · 273 tasks · 30 incidents (12 recurring) · 10 decisions
│   ├── evaluation_questions.json  15 evaluation questions (with expected sources)
│   ├── gap_questions.json   4 gap probes for the Gap Radar demo
│   ├── mirae_cafe_schema.sql  7 tables: employees, shifts, tasks, incidents, equipment, store_rules, decisions
│   └── mirae_cafe_seed.sql    idempotent seed (Postgres / Meko AMP)
├── kb/                      7 synthetic knowledge documents (SOP, chiller manual, POS, allergen, refund, delivery, labor)
├── memories/                20 seed memories (12 promoted candidates, 8 private) — memories.json / memories.md
├── backend/
│   ├── meko_mcp.py          minimal MCP Streamable-HTTP client (Cloud + local), conversation helpers, envelope decoding
│   ├── meko_results.py      normalizes context_search payloads (Cloud + local) into citation cards and bands
│   ├── meko_fake.py         deterministic in-memory Meko double for tests/offline demo
│   ├── store.py             JsonStore + PostgresStore (decisions CRUD, rules, roster, tasks, incidents)
│   ├── policy.py            deterministic policy engine: ALLOW / MANAGER_APPROVAL / DENY + rules + what would change
│   ├── agents/              scribe · recall · auditor · handover · gapkeeper
│   ├── shiftbook.py         orchestrator (routes sensitive → Auditor, everyday → Recall; close shift → Handover)
│   ├── cli.py               `python -m backend.cli demo|ask|status`
│   ├── seed_meko.py         seed KB docs (3-step upload), memories (+promote), handoff artifacts
│   ├── eval_smoke.py        15-question context_search smoke test
│   └── tests/               74 tests (policy, agents, MCP protocol stub, data integrity, store)
├── conftest.py · pytest.ini
├── requirements.txt
└── .env.example · .gitignore
```

## Data (synthetic)

- **Mirae Café** — 21 days (2026-06-01 .. 2026-06-21), 9 employees (manager Ji-woo Han + 8 staff; new hire Hana Seo starts 2026-06-19), 42 shifts (open 07:00–14:00 · close 14:00–22:00), 273 checklist tasks (6 open / 7 close per shift), 30 incidents across **12 recurring categories**, 12 equipment rows, 12 store rules, 10 past decisions, 15 evaluation questions, 4 gap questions, 20 seed memories (12 promoted candidates).
- Every KB document and the dataset carry a `SYNTHETIC` notice.
- The delivery partner rules document **deliberately omits** the after-22:00 kitchen rule: that is the Gap Radar scenario, while the manager ruling lives in memory (M03).

## Agents and Meko tools

| Agent | Meko calls | Other facts |
|---|---|---|
| Scribe | `conversation_create`, `conversation_add_message`, `memory_add` | shift id / metadata in conversation and memory metadata |
| Recall | `context_search` (memory + knowledge_base + conversation buckets) | answers only with citations; Low band → says "I don't have context for that yet" |
| Auditor | `context_search`, `conversation_add_message` (reasoning + plan), `track_token_usage` (Cloud), `artifact_put` | policy engine reads Postgres `store_rules` + `decisions`; Manager approve → `memory_add` + `memory_promote` |
| Handover | `context_search`, `artifact_put` | reads undone tasks + open incidents from Postgres; brief filename `handoff-brief-<date>-<kind>.md` |
| Gapkeeper | `selflearning_status` → `selflearning_shortfalls` → `selflearning_verify` (Cloud); local `probe` fallback | manager answer → `memory_add` + `memory_promote` |

## Decisions follow two layers of facts

- **Hard facts (Postgres / Meko AMP)**: amounts, thresholds, times, roster, checklists, incidents, past decisions.
- **Soft lessons (Meko memory → Learnings)**: practical tips, equipment quirks, manager rulings, customer patterns.

The Auditor always checks Postgres rules first, then pulls Meko context as evidence; every card lists the rule keys that decided it and "what would change the answer".

## Tests

```bash
cd app
python3 -m pytest
# 74 passed
```

Coverage: policy parse/verdicts (every historical decision is re-derived by the engine), sensitivity routing, Recall citations, Auditor card + trace + artifact + promote, Scribe debrief, Handover brief, Gapkeeper probe/answer, Meko MCP protocol stub (SSE initialize, session header, double-wrapped `{"result": "..."}` payloads), data integrity, store CRUD.

## Known limitations (P1)

- **Meko Cloud datapack provisioning is blocked upstream** (`yugabyte/meko#589`): everything was verified against the open-source local Meko server instead.
- `PostgresStore` is written against the Postgres schema but was not executed here (no Postgres server in this environment); `JsonStore` carries the same data and is what the tests exercise. AMP tools are absent from Meko Cloud's MCP tool list (also reported in #589).
- No LLM required: answers are deterministic templates from retrieved citations and rule text. An LLM adapter can be added later for phrasing only.
- UI (P2–P3), measurement (P4), video/presentation (P5) and submission (P6) are next.
