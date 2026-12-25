# Dellivery NDR Rescue — backend milestone 2

A runnable FastAPI backend for the Dellivery forward-deployed engineering assignment. Uses the verified mock TMS, a local SQLite encrypted store, durable write journal, deterministic multilingual starter agent and required evaluation hooks.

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
- docs/discovery.md — client discovery note.
- docs/architecture.md — full design spec, including unimplemented future milestones.
- tests/ — automated tests.
- scripts/ — safe read-only pagination, dedicated tenant creation, live smoke, offline recovery.

## Milestone limitations and next steps

This is **not** submission-ready. SQLite and process-local locks/limiter are deliberate local-development choices; use one Uvicorn worker, no concurrent recovery script, until PostgreSQL/Redis are added. Full poll-to-conversation ingestion, periodic reminder scheduler, human takeover, ops metrics/UI, chat UI, webhook receiver, automatic retry worker, per-brand policies and deployment remain to implement. Phase 2 adds an optional intent-only LLM fallback (disabled by default), the 300-case offline evaluation harness and a manually invokable reminder due-step. Address and intent parsing are starter heuristics, not production-quality NLU; the default rule-only mode makes no LLM calls. Optional fallback transmits an allowlisted set of generic tokens only. No direct payment confirmation or delivery claim. Current persistent journal retries original request and checks returned fields; richer GET-based ambiguous reconciliation is planned. No real WhatsApp or external messages.

Public repo: create a **new** public GitHub repository after brief unlock and push the local files. Never commit .state/, raw pilot data, API tokens, probe logs or customer details.

### Verified milestone results

17 local automated tests passed. Live smoke test using the previously dedicated sandbox tenant created a fresh synthetic NDR, called both exact evaluator endpoints, confirmed a delivery date, and read the upstream timeline to assert exactly one re-attempt event after duplicate confirmation.

## Phase 2 — offline evaluations and optional model fallback

The 300 supplied customer cases can be replayed **without any TMS key or LLM key**. Pass the original pilot ZIP (or extracted sample_conversations.jsonl) directly:

```powershell
.\.venv\Scripts\python.exe -m evals.runner "C:\path\to\1797841775583-dellivery_pack_v1.1.zip"
```

The default report is data/eval_report.json, with case IDs, action/field checks, languages, and timing; it contains no raw conversations or addresses. The offline serviceability simulator checks format only, not the actual delivery coverage. See docs/evaluation.md for measured baseline vs revised results and caveats. The 300 cases were used during development; 100% on them is not a hidden-test claim.

A one-reminder then handoff due-step is implemented in Service.process_due_reminders(); Phase 3 must schedule it periodically and expose customer/ops channels. The default timings are 45 minutes and another 60 minutes. No extra messages after STOP.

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
