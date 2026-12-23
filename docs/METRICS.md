# Results & metrics — Shiftbook (P4)

> Measured on the synthetic Mirae Café dataset: **15 evaluation questions** (including 4 sensitive
> decisions), **4 known-unknown gap probes**, **14 decisions** (10 seed + 4 runtime) and the
> **self-learning loop**. Numbers below are copied from the JSON files in [`docs/results/`](results/)
> — none are typed by hand.
>
> Reproduce offline (deterministic, no network, no quota):
>
> ```bash
> git clone https://github.com/jin010511/shiftbook.git && cd shiftbook
> python3 -m backend.eval_bench --meko fake --out docs/results/eval_bench_fake.json
> python3 -m backend.eval_bench --meko local --out docs/results/eval_bench_local.json   # local Meko 1.20261215.0
> python3 -m backend.eval_smoke --meko local --out docs/results/eval_smoke_local.json
> ```

## 1. Headline — baseline vs Shiftbook

**Baseline** = the keyword notes search a store runs today: question tokens are matched against every
KB block and every memory (private and promoted alike) and the top 3 blocks are returned. No
confidence band, no rule lookup, no verdict, no gap flag, no trace.
**Shiftbook** = the real router: Recall (context_search + citations + band) for everyday questions,
Auditor (Postgres store_rules + Meko evidence + verdict + trace + artifact) for sensitive ones.

| Metric | Baseline (keyword notes) | Shiftbook — local Meko 1.20261215.0 | Shiftbook — FakeMeko (offline double) |
|---|---:|---:|---:|
| Evaluation questions | 15 | 15 | 15 |
| Expected source in top-3 citations | 15 / 15 | 15 / 15 | 15 / 15 |
| All expected sources in top-3 | 12 / 15 | 13 / 15 | 15 / 15 |
| All expected sources in returned citations | — | 14 / 15 (smoke) | 15 / 15 |
| Answers with dated, attributed citations (author · date · status) | ✗ (file name only) | 15 / 15 | 15 / 15 |
| Confidence band on every answer | none | **15 High** | 6 High · 7 Mid · 2 Low |
| **Sensitive questions given a policy verdict** (of 4) | **0 / 4** | **4 / 4 correct** | **4 / 4 correct** |
| Verdict backed by named Postgres `store_rules` | 0 / 4 | 4 / 4 | 4 / 4 |
| Known-unknown probes flagged as open gaps (of 4) | 0 | 0¹ | **2** |
| Decisions with a `trace_ref` | — | 14 / 14 | 14 / 14 |
| Runtime decision cards with a full trace (≥5 steps, trace ref, artifact hash, rule keys) | — | 4 / 4 | 4 / 4 |
| Median latency per question (pipeline) | — | 164 ms | 1.2 ms |
| 2-minute explanation | none | 6 sentences · 134.8 words · **40.4 s** estimated read · Flesch 43.0 | 6 sentences · 136.2 words · **40.9 s** · Flesch 45.1 |

¹ The local dev datapack already carries a manager gap answer from the P1 demo (its probe reads High
for all four). The fresh-state gap measurement is the FakeMeko column: **2 open gaps** (G01 staff
restroom 0.36 Low, G03 water bowls 0.30 Low) and 2 probed-but-weak questions (G02 0.68, G04 0.72 Mid).

**What the numbers say honestly:** keyword search is decent at simple FAQ retrieval when the corpus
contains the answer (15/15 top-3), and we report that as it is. What the baseline cannot do at all is
decide: it has no rule layer, no verdict, no confidence band, no gap detection, no trace, and no
2-minute explanation. On the four sensitive questions the Auditor's verdict was correct 4/4
(`Q03`/`Q04` → MANAGER_APPROVAL, `Q05`/`Q11` → DENY) and every card named the `store_rules` keys that
decided it. The baseline also returns a note for all four known-unknown probes; Shiftbook shows a band
and opens the two Low-band probes as gaps.

## 2. Self-learning loop (Gap Radar, fresh state — FakeMeko)

| Gap probe | Before | Manager answer | After |
|---|---|---|---|
| G01 — "Can delivery drivers use the staff restroom?" | Low · 0.36 | "No — delivery drivers may not use the staff restroom. Ask them to use the public restroom in the arcade next door." | **High · 0.90** |
| G03 — "Do we need to provide water bowls for delivery drivers' dogs?" | Low · 0.30 | "Yes — leave a bowl of water by the delivery pick-up shelf for delivery drivers' dogs." | **High · 0.75** |

- Open gaps before → after: **2 → 0** (`eval_bench_fake.json` → `self_learning`).
- Bands after the two answers: G01 High · G02 Mid · G03 High · G04 Mid.
- The manager answer is written with `memory_add` and `memory_promote` (promoted = shared Learning),
  then the probe is re-run on the same question.
- Local Meko evidence from P1 (`evidence/meko-local-demo-2026-12-23.json` in the project folder):
  before **Low 0.30 → after High (0.9999)** on the real local Meko server.
- On Meko Cloud the same loop uses the four `selflearning_*` tools (`selflearning_status` →
  `selflearning_shortfalls` → `selflearning_verify`); local 1.20261215.0 does not register those
  tools, so the deterministic probe fallback is used (`/api/health` reports `self-learning: probe-fallback`).

## 3. Trace completeness & the 2-minute test

- **14 decisions** in the log (10 seed + 4 runtime sensitive questions), all 14 carry a `trace_ref`.
- **4 / 4 runtime decision cards** have the full trace: ≥5 steps, `trace_ref`, `artifact_hash`,
  non-empty `rule_keys` (tools recorded: `postgres.store_rules`, `context_search`,
  `conversation_add_message`, `track_token_usage`, `artifact_put`; median 5 steps).
- **Explanation**: 6 numbered sentences per decision — 1) what was asked, 2) what was checked
  (rules + Meko), 3) sources found, 4) what decided it, 5) what would change the answer, 6) what to
  do next. Mean 134.8–136.2 words → **~40 s at 200 wpm**, well inside the theme's 2-minute target.
  *This is a reading-time estimate, not a human-reader trial:* the reader test ("a judge who has
  never seen the system explains one decision from its trace within 2 minutes") is a planned
  validation step, not yet run — see §5.
- **Audit report**: `GET /api/audit/report` renders the decision log, runtime traces, Learnings,
  private memories, handoff briefs and gap answers as one Markdown file from the same data (no manual
  writing).

## 4. Latency — what it includes

- **FakeMeko 1.2 ms median (p95 1.9 ms)**: the in-process deterministic pipeline of the 15 questions
  (rule lookup + in-memory search + trace) with no network — this is the logic cost, not a service claim.
- **Local Meko 164 ms median (p95 182 ms)**: the same 15 questions against the real open-source Meko
  server over MCP Streamable HTTP on localhost, including the embedding/rerank search round-trip.
- Meko Cloud numbers are not reported: datapack provisioning is blocked upstream
  ([yugabyte/meko#589](https://github.com/yugabyte/meko/issues/589), still open on 2026-12-23). The
  Free-tier one-time allowances are untouched for this measurement.

## 5. Limitations & what is still unmeasured

- All data is **synthetic** (fictional Mirae Café). The questions, documents and rules were written
  with the store in mind; a real store's phrasing will be messier.
- The **human 2-minute reader test** (a person who has not seen the system, reading one trace) has
  not yet been run. The 40 s figure is a word-count estimate at 200 wpm; Flesch reading ease ~43–45
  is "college level" — plain enough for a manager, not for a child.
- The baseline is a **keyword search**, the honest status quo for shift notes; a stronger baseline
  (semantic RAG) was not measured.
- Local Meko 1.20261215.0 does not register `track_token_usage` or the `selflearning_*` tools, so the
  token-cost column, self-learning Cloud calls and the AMP (`amp_*`) tool path are exercised on
  FakeMeko / by design only, not yet on Cloud. The `PostgresStore` is written against the schema but
  is not executed here (no Postgres server in this environment); `JsonStore` carries the same data.
- Latency numbers are from this workspace (single process, localhost), not a production deployment.

## 6. Files

| File | Contents |
|---|---|
| [`results/eval_bench_fake.json`](results/eval_bench_fake.json) | Full FakeMeko benchmark (per-question rows, gap rows, self-learning rows, explanation stats) |
| [`results/eval_bench_local.json`](results/eval_bench_local.json) | Same harness against the local Meko server |
| [`results/eval_smoke_local.json`](results/eval_smoke_local.json) | 15-question `context_search` smoke on local Meko (15/15 High, 15/15 any source, 14/15 all sources) |
| `backend/eval_bench.py` | The reproducible harness (`--meko fake|local`, `--out`) |
