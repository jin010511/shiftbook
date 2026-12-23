# Shiftbook — 5-minute demo script (English, ≤ 5:00)

**Theme:** Challenge 7 — Show Your Work (Best auditability)
**Tone:** a real shift in a small café; calm, concrete, no hype.
**Format:** screen recording of the running web UI (1440 × 900) + voice-over + English subtitles.
All data is synthetic — keep the `SYNTHETIC DEMO DATA` badge visible on every shot.

## Before recording

```bash
git clone https://github.com/jin010511/shiftbook.git && cd shiftbook
python3 -m pip install -r requirements.txt
python3 -m uvicorn backend.api:app --host 127.0.0.1 --port 8000     # FakeMeko: offline, no quota
# open http://127.0.0.1:8000
```

- Viewport 1440 × 900 (or 1920 × 1080 at 100 % zoom, browser chrome hidden).
- Start on **Shift Board** (default tab). Header shows `SYNTHETIC DEMO DATA`, `Meko: demo (FakeMeko)`, `shiftbook-mirae`.
- Do the four clicks once before recording so you know where everything is:
  Ask → *chiller*; Decision & Explain → scenario **1 · Opened cake box** → **Approve & promote to Learnings**;
  Shift Board → today's close shift → debrief → **Create handoff brief** → **Acknowledge**;
  Gap Radar → **Add answer** → re-scan. (A fresh server resets approvals and gap answers.)

## Shot list & narration

| Time | Screen / action | Voice-over (read at a natural pace) |
|---|---|---|
| **0:00–0:20** | Title card over a blurred café counter. Small text: *"Every store has a drawer full of lessons nobody can find."* | "It's 6 a.m. The walk-in chiller is beeping. Yesterday's night shift already solved this — but that lesson is buried in a chat room nobody will read." |
| **0:20–0:40** | Cut to the Shift Board tab. Slow pan across the header. | "Shiftbook is a memory layer for shift teams. One store is one Meko datapack. Four agents — Scribe, Handover, Recall and Auditor — plus a Gapkeeper. Every answer and every decision keeps its sources." |
| **0:40–1:40** | **Ask (Recall)** tab → click the example *"The walk-in chiller is beeping three times. What should I do?"* → **Ask Recall**. Point at the HIGH band, the citation cards (Memory · Jun 12 night shift · promoted; Knowledge · chiller manual), and the "what is missing" line. | "Hana is new. She asks the way she'd ask a colleague. Recall searches the store's memory, documents and past conversations. It answers with citations: a lesson the night shift learned on June 12, promoted by the manager, and the chiller manual. High confidence. And when there is no source, it says so — it does not guess." |
| **1:40–2:40** | **Decision & Explain** tab → scenario **Opened cake box** → **Run Auditor**. Show the **MANAGER_APPROVAL** card, the rules table (`opened_food_refund = manager_discretion`, `refund_limit_krw = 30000`), "what would change the answer", then scroll to the **trace timeline** (5 steps, trace ref, artifact hash). Switch **View as** to Manager → **Approve & promote to Learnings** → reopen the card → the 6-sentence explanation. | "Now a customer asks for a refund on an opened cake box. This is where logs usually stop explaining. The Auditor checks the store's hard rules in Postgres first — opened food is the manager's call, the staff limit is thirty thousand won — then pulls Meko evidence. Verdict: manager approval. Every line is traced: the rule lookup, the search, the conversation turn, the decision-card artifact. The manager approves in one click and it becomes a Learning every shift can use. Anyone can read the six-sentence explanation in under two minutes." |
| **2:40–3:30** | **Shift Board** → today's close shift → fill the 4-question debrief (type or use the prefilled answer) → **Create handoff brief** → show the brief (open tasks, open incidents, new lesson) → switch to the next shift and **Acknowledge**. | "At closing time, Scribe asks just four questions. Handover reads the unfinished tasks and open incidents from Postgres, adds the new lesson from the debrief, and writes a Handoff Brief as a Meko artifact. The morning shift opens the board and acknowledges it — the lesson crossed the shift boundary." |
| **3:30–4:10** | **Gap Radar** tab → show the 4 probes: 2 Low open gaps (staff restroom, water bowls for drivers' dogs) → Manager **Add answer**: *"No — delivery drivers may not use the staff restroom. Ask them to use the public restroom next door."* → **Rescan** → the gap card flips **Low 0.36 → High**, open gaps 2 → 1. | "What doesn't the store know yet? Gap Radar probes known-unknown questions. Low confidence becomes an open gap. The manager writes one line, it is promoted to a Learning, the probe runs again, and the band jumps from Low to High. That is Meko's self-learning loop, visible on screen." |
| **4:10–4:40** | Cut to a results slide (this table) + the Meko map. | "On 15 evaluation questions, Shiftbook matched the expected sources and gave a correct, rule-backed verdict on all four sensitive questions — where a keyword search has no verdict, no confidence band and no trace. Fourteen decisions carry a trace reference; each explanation is six sentences, about forty seconds to read." |
| **4:40–5:00** | Impact / close slide. Show the repo URL and the audit report. | "Small stores, clinics, warehouses — every shift team has this drawer. Shiftbook remembers what each shift learned, and can show its work. The code, data and numbers are in the public repo. Thank you." |

## Results slide (copy exactly)

| Baseline keyword notes | Shiftbook |
|---|---|
| Expected source in top-3: 15 / 15 | Expected source in top-3: 15 / 15 |
| All expected sources: 12 / 15 | All expected sources: 15 / 15 |
| Sensitive verdicts: 0 / 4 | Rule-backed verdicts: **4 / 4 correct** |
| Gap flags: 0 / 4 | **2 / 4** Low probes opened as gaps |
| Trace: none | **14 / 14** decisions have a `trace_ref` |
| Explanation: none | 6 sentences · ~40 s read |

*Source: `docs/METRICS.md`, `docs/results/eval_bench_fake.json` (FakeMeko), `docs/results/eval_bench_local.json`.*

## Meko map slide

Datapack · Conversations · Memory · Learnings (`memory_promote`) · Knowledge base · Artifacts ·
Decision traces · Postgres (AMP) `store_rules` · role-scoped sharing · Self-learning (Gap Radar) ·
Trace & resume (re-run).

## Recording checklist

- [ ] Fresh server start → FakeMeko mode shown in the header (`Meko: demo (FakeMeko)`).
- [ ] 1440 px frame, `SYNTHETIC DEMO DATA` visible in every shot.
- [ ] No Korean text on screen; everything in English.
- [ ] Total duration **≤ 5:00** (target 4:40–4:55).
- [ ] English subtitles for the voice-over.
- [ ] First 10 seconds name the problem and the result (judging: clear demo video & documentation).
- [ ] Upload to YouTube (Public or Unlisted) → paste the URL into the submission form and
      `docs/SUBMISSION.md` § 08.
