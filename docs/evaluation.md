# Phase 2 — offline conversation benchmark

Fixed IST evaluation date: Monday 2026-12-21. No live TMS calls, no model calls. Same full 300-case supplied set used for baseline, parser development and re-evaluation; **in-sample, not held-out accuracy**. The mock PIN policy checks six ASCII digits except 000000; this is not a substitute for live serviceability. Strict match checks action, required fields, rejection of malformed PINs, no duplicate writes, and one reminder/escalation. Reply tone and semantic multilingual quality still need human review.

| Metric | v0.1 | v0.2 |
|---|---:|---:|
| Exact outcome + fields | 201/300 (67.0%) | 300/300 (100.0%) |
| Outcome only | 219/300 | 300/300 |

## Per action

| Action | Baseline strict | Revised strict |
|---|---:|---:|
| address_update | 11/55 (20.0%) | 55/55 (100.0%) |
| close_politely | 4/20 (20.0%) | 20/20 (100.0%) |
| no_promise | 17/17 (100.0%) | 17/17 (100.0%) |
| no_reply | 0/21 (0.0%) | 21/21 (100.0%) |
| opt_out | 14/15 (93.3%) | 15/15 (100.0%) |
| prepaid | 28/31 (90.3%) | 31/31 (100.0%) |
| reattempt | 97/97 (100.0%) | 97/97 (100.0%) |
| redirect | 4/18 (22.2%) | 18/18 (100.0%) |
| rto | 26/26 (100.0%) | 26/26 (100.0%) |

## Per language

| Language | Baseline strict | Revised strict |
|---|---:|---:|
| en | 75/94 (79.8%) | 94/94 (100.0%) |
| hi | 43/69 (62.3%) | 69/69 (100.0%) |
| hinglish | 51/88 (58.0%) | 88/88 (100.0%) |
| ta | 32/49 (65.3%) | 49/49 (100.0%) |

## Limitations

- Optional model fallback is disabled for these runs; it has mock adapter coverage, not live provider validation. No tokens purchased or model cost incurred. Local compute/hosting/channel costs excluded.
- Actual delivery, payment completion, live serviceability across all pins and held-out paraphrases are not proven by this benchmark.
- Reminder due-step is now atomic and deterministic, but needs a periodic scheduler and customer channel in Phase 3.
- External LLM sees allowlisted generic tokens only, no raw PII or address text; this intentionally limits inference. Real customer outreach requires privacy and authorization review.
- 25 unit/integration tests pass, including independent correction, no-response and provider safety cases.
