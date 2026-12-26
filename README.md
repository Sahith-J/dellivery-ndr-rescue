# Dellivery NDR Rescue — milestone 6

A runnable FastAPI application for the Dellivery forward-deployed engineering assignment. Uses the verified mock TMS, a local SQLite encrypted store, durable write journal, deterministic multilingual starter agent and required evaluation hooks.

## Quick start (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:ENABLE_EVAL_API = "true"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Linux/macOS: `python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`, then `ENABLE_EVAL_API=true python -m uvicorn app.main:app`.

Visit http://127.0.0.1:8000/docs for interactive API docs. Evaluation routes are **off by default**. Use a new sandbox tenant, never a production key:
```powershell
.\.venv\Scripts\python.exe -m scripts.tenant
$env:TMS_API_KEY = "<your sandbox key>"
```

Read-only full feed pagination: `python -m scripts.poll` (may take ~1–3 minutes because of TMS quota).

Exact eval request:
```json
POST /api/eval/conversations
{"awb":"YOUR_TENANT_AWB","tms_api_key":"YOUR_SANDBOX_KEY"}
```
Response: `{"conversation_id":"uuid","messages":[{"text":"..."}]}`.
Send `{"text":"Tomorrow morning"}` and, if date is available, `{"text":"Yes, correct"}` to `POST /api/eval/conversations/{id}/messages`. No write until confirmation. Use an explicit date if tomorrow is Sunday. STOP suppresses further contact locally immediately.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

Unit/integration tests use a simulated TMS and fixed clock, including commit-then-disconnect and process restart. Optional live smoke test creates and modifies only a fresh NDR inside your own dedicated sandbox tenant:
```powershell
$env:TMS_API_KEY = "<dedicated test key>"
.\.venv\Scripts\python.exe -m scripts.live_smoke
```

Recovery: stop the API first, then `python -m scripts.recover` to retry durably recorded pending writes with the original idempotency key. Start the API again. The default local key and DB live in .state/; do not delete the key while records still need decrypting. For deployment use a securely provided Fernet key (`DATA_ENCRYPTION_KEY`), persistent volume, one worker only. Do not enable evaluator on a general production endpoint.

## Project layout

- app/tms.py — authenticated HTTP adapter, per-key throttle, retries, pagination, serviceability.
- app/store.py — SQLite schema with encrypted payloads, credential/conversation store, durable journal, timeline, suppression.
- app/agent.py — EN/Hinglish/Hindi/Tamil templates, starter intent/entity extraction.
- app/service.py — explicit confirmations, TMS operation execution and durable same-key recovery.
- app/main.py — FastAPI and exact evaluator hooks.
- app/ops.py and app/web/ops.* — tenant-scoped operations dashboard and operator routes.
- docs/discovery.md — client discovery note.
- docs/architecture.md — full design spec, including unimplemented future milestones.
- tests/ — automated tests.
- scripts/ — safe read-only pagination, dedicated tenant creation, live smoke, offline recovery.

## Milestone limitations and next steps

This is a pilot implementation; the public deployment and final hosted acceptance must still be verified. SQLite and process-local locks/limiter are deliberate local-development choices; use one Uvicorn worker, no concurrent recovery script, until PostgreSQL/Redis are added. The Phase 5 ops console supports tenant-scoped metrics, timelines and human takeover/resume. Phase 6 adds per-brand policies and deployment packaging; the optional webhook receiver is not implemented. Phase 3 adds persistent poll-to-conversation intake, periodic reminders and automatic recovery in one process. Phase 2 adds an optional intent-only LLM fallback (disabled by default), the 300-case offline evaluation harness and a manually invokable reminder due-step. Address and intent parsing are starter heuristics, not production-quality NLU; the default rule-only mode makes no LLM calls. Optional fallback transmits an allowlisted set of generic tokens only. No direct payment confirmation or delivery claim. The persistent journal retries the original request, checks returned fields, and reconciles ambiguous writes against current shipment status and relevant timeline events. No real WhatsApp or external messages.

Public repo: create a **new** public GitHub repository after brief unlock and push the local files. Never commit .state/, raw pilot data, API tokens, probe logs or customer details.

### Verified milestone results

17 local automated tests passed. Live smoke test using the previously dedicated sandbox tenant created a fresh synthetic NDR, called both exact evaluator endpoints, confirmed a delivery date, and read the upstream timeline to assert exactly one re-attempt event after duplicate confirmation.

## Phase 2 — offline evaluations and optional model fallback

The 300 supplied customer cases can be replayed **without any TMS key or LLM key**. Pass the original pilot ZIP (or extracted sample_conversations.jsonl) directly:

```powershell
.\.venv\Scripts\python.exe -m evals.runner "C:\path\to\1797841775583-dellivery_pack_v1.1.zip"
```

The default report is data/eval_report.json, with case IDs, action/field checks, languages, and timing; it contains no raw conversations or addresses. The offline serviceability simulator checks format only, not the actual delivery coverage. See docs/evaluation.md for measured baseline vs revised results and caveats. The 300 cases were used during development; 100% on them is not a hidden-test claim.

A one-reminder then handoff due-step is implemented in Service.process_due_reminders(); Phase 3 schedules it periodically when the optional background worker is enabled; the customer web chat is available in Phase 4 and the ops console in Phase 5. The default timings are 45 minutes and another 60 minutes. No extra messages after STOP.

### Optional model
Default: rule-only; no model API key required. For unknown intents only, a configured model may classify generic allowlisted lexical tokens; all addresses, phone numbers, IDs and arbitrary text are kept local, and explicit confirmation and business rules still govern writes. The model never executes TMS calls. Example generic configuration (replace all values with your trusted provider's actual values):

```powershell
$env:ENABLE_LLM_FALLBACK = "true"
$env:LLM_ENDPOINT = "https://YOUR_PROVIDER/v1/chat/completions"
$env:LLM_MODEL = "YOUR_MODEL"
$env:LLM_API_KEY = "YOUR_MODEL_KEY"
```

Optional INR price settings per million input/output tokens: LLM_INPUT_INR_PER_MILLION and LLM_OUTPUT_INR_PER_MILLION. Usage metrics are currently in-process; dashboard and durable cost aggregation are future work. The model adapter was tested with a mocked endpoint, not an actual paid model.

Run all 25 tests with python -m unittest discover -v. Dependencies now include tzdata for Windows. Do not commit local dataset, reports containing private data, keys, or database.

## Phase 3 — optional automatic background workflow

Use a dedicated sandbox key. Stop any running server before the standalone smoke command, so the same local DB and per-key quota are not shared across processes.

```powershell
$env:TMS_API_KEY = "YOUR_DEDICATED_SANDBOX_KEY"
$env:POLL_MAX_AGE_MINUTES = "0"
.\.venv\Scripts\python.exe -m scripts.worker_once
```

One bounded tick reads one NDR page (up to 50) and imports up to three eligible shipments. It persists the cursor and encrypted inbox; repeat the command to resume the next page. This generates **local chat messages only**, not external customer communications. `POLL_MAX_AGE_MINUTES=0` includes seeded historical NDRs for demonstration; default is 120 minutes for fresh events. Existing conversations and terminal shipments are not contacted again. Output contains aggregate counters, not customer PII.

Start continuous worker inside FastAPI:

```powershell
$env:ENABLE_BACKGROUND_WORKER = "true"
$env:ENABLE_EVAL_API = "true"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Use exactly **one Uvicorn process** (no --workers, no --reload while doing live ingestion). Worker defaults to 15 seconds between finished ticks; each tick prioritizes pending writes and reminders, reads one page, then imports up to three. Env settings are in .env.example; values must be set as real environment variables (the project does not load .env automatically). Visit /healthz for aggregate background state. Set ENABLE_BACKGROUND_WORKER=false for manual eval or ordinary live smoke testing. Background start is disabled by default.

When a response is lost, recovery checks GET shipment and relevant post-operation timeline event, and if it cannot establish matching state it uses the same stable idempotency key while the action is valid. Stale reattempt proposals and exhausted retries go to needs_review, no new key. Matching state is evidence of current outcome, not proof of which actor performed it. Recovery retries have exponential persisted delay, capped after five operation-level attempts (each TMS client call has bounded network retries). STOP suppresses further automated acknowledgement/reminders for the customer; already dispatched upstream writes cannot be undone.

Live evidence: two bounded ticks against our isolated sandbox tenant retrieved 100 feed records and initiated four local conversations; cursor moved from page 1 to 2 to 3, with 96 inbox items pending. 37 tests passed and the phase 2 in-sample benchmark stayed 300/300. See docs/background.md.

Limitations: process-local worker and limiter require one process; no production WhatsApp delivery or webhook receiver; Phase 5 adds authenticated local ops takeover. The conservative quota and per-shipment state checks cannot guarantee contact SLA for a 2,000-record historical backlog. Actual successful deliveries and payments are not measured by this phase.

## Phase 4 — customer web chat

The same FastAPI server now serves a responsive chat interface and a protected demo
launcher. No frontend dependencies or additional server are needed. Stop the old
server first, then configure these real PowerShell environment variables:

```powershell
$env:TMS_API_KEY = "YOUR_DEDICATED_SANDBOX_KEY"
$env:ENABLE_CHAT_DEMO = "true"
$env:DEMO_ACCESS_TOKEN = [guid]::NewGuid().ToString("N")
$env:ENABLE_BACKGROUND_WORKER = "false"
Write-Host $env:DEMO_ACCESS_TOKEN
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/demo, enter your locally displayed **demo access token**,
select an NDR reason and language, then create and open the chat. Try an explicit
future non-Sunday date followed by confirmation (e.g., "Yes, correct").
Existing imported conversations can be opened from the launcher. To ingest new
cases, enable the existing background worker in the same process.

The launcher issues a 24-hour conversation-scoped bearer link. Keep the links and
demo access token private. The TMS key is never supplied to the browser.
The customer chat shows actual stored messages and polls for updates every three
seconds. It uses the existing confirmation, write journal, opt-out and language
logic. No real WhatsApp messages are sent. The evaluator API remains independently
gated and unchanged.

Verified: 46 automated tests, JavaScript syntax checks, and a fresh dedicated live
sandbox NDR exercised using the new chat API (duplicate confirmation caused exactly
one upstream reattempt timeline event). Interactive browser rendering could not be
verified here because the installed Chromium executable was unavailable. See
[docs/chat.md](docs/chat.md) for security assumptions, routes and manual UI checklist.

### Sandbox pincode testing

See [docs/pincode-testing.md](docs/pincode-testing.md) for live-verified test PINs
and the bounded retry/human-review policy. These are test fixtures only; the
agent checks live TMS serviceability and never substitutes a different PIN.


## Phase 5 — Operations console

Stop the old server first. Use your existing dedicated TMS sandbox key, and enable
operator access with a distinct random token. Keep your demo and ops secrets local.

```powershell
$env:TMS_API_KEY = "YOUR_DEDICATED_SANDBOX_KEY"
$env:ENABLE_OPS_CONSOLE = "true"
$env:OPS_ACCESS_TOKEN = [guid]::NewGuid().ToString("N")
$env:ENABLE_CHAT_DEMO = "true"
$env:DEMO_ACCESS_TOKEN = [guid]::NewGuid().ToString("N")
$env:ENABLE_BACKGROUND_WORKER = "false"
Write-Host "Ops token: $env:OPS_ACCESS_TOKEN"
Write-Host "Demo token: $env:DEMO_ACCESS_TOKEN"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ops and enter the ops token. Existing conversations for
the same sandbox key appear automatically. Open /demo in another tab to create a
new synthetic NDR, or enable the background worker (single process only) to import
seeded cases. Use `POLL_MAX_AGE_MINUTES=0` for historical seed demos only.

Select a shipment, filter by status/reason/language/owner, inspect chat/timeline/
write journal, or explicitly read its live TMS status. Take over an open or
review case to receive customer messages without agent replies; then send a human
reply. Resume agent clears stale unconfirmed proposals and starts a fresh
reason-specific flow. Pending or unreconciled TMS writes prevent unsafe resume.
The operator cannot directly issue arbitrary TMS mutations.

Metrics are NDR-level local contacted/responded counts, confirmed TMS outcome
count, rescue-initiated proxy and mean time to first confirmed action. They are
not actual successful deliveries, payment completion or proven RTO reduction.
See [docs/ops.md](docs/ops.md) for definitions, security, and the test checklist.

Verified: 70 automated tests, 300/300 in-sample offline strict outcomes, JS syntax
and HTML ID reference checks. A fresh live dedicated sandbox shipment passed
takeover → customer message → operator reply → resume → customer-confirmed
reattempt → read TMS, with exactly one reattempt timeline event.
Interactive visual QA remains local because Chromium is unavailable in this
environment.


## Phase 6 — deployment and submission

- [Deployment guide](docs/deployment.md): Docker, persistent data volume, Railway
  free-only path, HTTPS, env flags, and live verification. Free hosts may sleep
  or exhaust their allowance; no uptime guarantee. Do not submit the live link
  until public readiness and deployed smoke succeed.
- [Brand policies](docs/brand-policies.md): optional validated tone, allowed
  actions and languages. Default preserves all four languages/resolution actions.
- [Submission and walkthrough](docs/submission.md): three-line description,
  acceptance checklist, scope and rollout metrics.

Root page links to enabled customer/evaluator/ops interfaces; /eval-playground
uses the tester's own sandbox key (no operator token needed). Exact evaluator
hooks remain unchanged under ENABLE_EVAL_API=true.

Local verification:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe -m scripts.deployed_smoke "http://127.0.0.1:8000"
```

To verify a deployed HTTPS origin against a fresh synthetic sandbox NDR:
```powershell
.\.venv\Scripts\python.exe -m scripts.deployed_smoke "https://YOUR-ACTUAL-DOMAIN" --live
```
The optional worker supports maintenance-only mode (WORKER_TMS_POLL_ENABLED=false)
to conserve free hosting quota. Full TMS poll-to-conversation intake is available
with WORKER_TMS_POLL_ENABLED=true. No work runs while the host is asleep.

79 automated tests passed, including Phase 6 brand and deployment routes. The
300 supplied conversations still pass offline strict field/outcome checks
(300/300 in-sample). The new deployed_smoke --live and evaluator playground passed against a real localhost server and dedicated TMS sandbox. Docker runtime check is handled by CI; this executor has
no Docker engine. No public deployment URL has been provisioned by this update.

### Optional public reviewer demo

Set ENABLE_PUBLIC_DEMO=true and PUBLIC_DEMO_TMS_API_KEY to a newly generated,
separate TMS sandbox tenant key. The landing page exposes /try: select a
synthetic failure reason and language, then start a real sandbox chat with no
credentials. Global persistent creation quotas, stable request IDs, scoped chat
links, a 25-turn cap (STOP excepted) and no optional LLM calls limit public demo
usage. This is not a replacement for the exact evaluation hooks or operator
console. See docs/deployment.md for setup, quotas and free-host limitations.
