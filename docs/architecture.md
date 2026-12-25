# Dellivery NDR Rescue — implementation specification

**Version:** 1.0 · 25 December 2026  
**Status:** Design specification, not a deployed implementation  
**Primary sources:** [TMS sandbox documentation](https://d2fx6o52qv8n2b.cloudfront.net/), pilot pack v1.1 (client brief, kickoff transcript, 2,000 seeded NDRs, 300 gold-labelled conversations), and original FDE evaluation brief.

## 1. Discovery and boundaries

The 40-person NDR desk calls from a spreadsheet, reaches about 35% of customers, and often reaches them after return processing. About 18% of first COD attempts fail. A return costs the brand ₹150–200. Pilot objectives: outreach within 30 minutes, RTO rate from 31% to below 24%, re-attempt success above 70%, median resolution under 2 hours, target cost per rescued shipment at most ₹10. Validate denominators and attribution with Ritu before rollout (RTO rate among pilot NDRs vs all shipments). Desk lead owns escalation; TMS engineer owns external integration; brands own tone and allowed actions.

Scope: WhatsApp-style web chat, TMS polling plus optional webhook, EN/Hinglish/HI/TA, scheduling, corrected address, prepaid initiation, refusal/RTO, opt-out, exception queue, reminder, human takeover, timeline and analytics. Out of scope for the five-day core: actual WhatsApp onboarding, refunds/discounts/free shipping, payment collection/verification, delivery routing, production customer outreach, autonomous voice without consent. Native-script replies and serviceability check are core here. Voice is optional if time and consent allow.

Risks: duplicate courier booking, stale NDR feed, customer identity leakage, wrong date interpretation, address corruption, false payment claims, abusive/off-topic cases, repeated outreach, tenant leakage, and rate-limited or ambiguous writes. Mitigate through deterministic rules, explicit confirmations, durable operation journal, isolated keys, human review and least-privilege access.

## 2. Verified TMS contract

Base: `https://d2fx6o52qv8n2b.cloudfront.net`. JSON. All authenticated requests use `Authorization: Bearer <key>`. Do not log headers, API keys, payment links, address data or raw response bodies. Writes accept `Idempotency-Key: <opaque-stable-operation-id>`.

| Method / route | Request | Response / notes |
|---|---|---|
| POST /v1/sandbox/tenants | {"name":"unique test name"} | 201 {"tenant_id":"…","api_key":"…","ndr_events":2000}; no key required |
| GET /v1/ndr | status=open or closed, page=1, per_page=50; awb=<AWB> for single lookup | 200 {"data":[…],"page":1,"per_page":50,"total":2000,"next_page":2}; final next_page null |
| GET /v1/shipments/{awb} | — | 200 shipment, current address, status, payment, next_attempt, opted_out, timeline; payment_link present after prepaid conversion |
| POST /v1/shipments/{awb}/reattempt | {"date":"YYYY-MM-DD","slot":"morning","note":"Customer confirmed"} | 200 status REATTEMPT_SCHEDULED; next_attempt date/slot; one REATTEMPT_SCHEDULED event; NDR closes |
| POST /v1/shipments/{awb}/address | {"line1":"…","landmark":"…","city":"…","pincode":"560038"} | 200 updated address; status NDR and NDR stays open; ADDRESS_UPDATED event |
| POST /v1/shipments/{awb}/payment-mode | {"mode":"prepaid"} | 200 status NDR, payment_mode PREPAID_PENDING, payment_link populated; PAYMENT_LINK_SENT event |
| POST /v1/shipments/{awb}/rto | {"reason":"Customer confirmed refusal"} | 200 status RTO_CONFIRMED; RTO_CONFIRMED event |
| POST /v1/shipments/{awb}/opt-out | {} | 200 opted_out true; status NDR; CUSTOMER_OPTED_OUT event |
| GET /v1/pincodes/{pincode} | six-character string | 200 {"pincode":"560038","valid":true,"serviceable":true} |
| POST /v1/webhooks | {"url":"https://your-owned-host/api/tms/webhook"} | Documented ndr.created events; registration response/signature/retry semantics not yet tested |
| POST /v1/sandbox/ndr | {"reason_code":"CUSTOMER_NOT_REACHABLE","language":"ta","customer_name":"Synthetic Test"} | 201 directly returns new NDR event with fresh AWB, NDR ID, timestamps and preferred language |

### 2.1 NDR shape

```json
{
  "ndr_id": "NDR…", "awb": "DLV…", "brand":"Wakefit",
  "reason_code":"CUSTOMER_NOT_REACHABLE",
  "courier_remark":"Phone switched off, no answer at door",
  "attempt_no":2, "attempted_at":"2026-12-25T18:12:53.191Z",
  "payment_mode":"COD", "cod_amount":399,
  "customer":{"name":"[PRIVATE]","phone":"[PRIVATE]","preferred_language":"ta"},
  "address":{"line1":"[PRIVATE]","city":"Mumbai","pincode":"400013"},
  "items":[{"sku":"SKU8413","name":"Kurta","qty":1}]
}
```

Five reason codes: CUSTOMER_NOT_REACHABLE (757), ADDRESS_ISSUE (462), FUTURE_DELIVERY_REQUESTED (270), CUSTOMER_REFUSED (266), COD_NOT_READY (245). Unknown preferred language in 613 records; dynamically detect language. Filtered single-AWB response also includes `status: open|closed` in the NDR object. Bulk feed did not include this field in observed initial results: treat it as optional. AWB lookup returns a paginated envelope, not a bare shipment, and can return closed NDRs without an explicit status filter. Use open filter for intake, get shipment for current state, and guard any new conversation against closure/opt-out. Never derive seed AWB IDs.

### 2.2 Shipment and write response

GET shipment returns awb, brand, status, payment_mode, cod_amount, address, next_attempt (null or {date,slot}), opted_out, timeline ([{at,event,detail}]); payment_link appears when generated. All five observed POST outcomes returned fields awb, status, next_attempt, address, payment_mode, payment_link, opted_out (no timeline). Re-fetch GET where reconciliation/ops view requires it. The timeline starts with DELIVERY_FAILED. Treat detail as sensitive; never dump it to logs. Payment link is sandbox-generated; never invent a link or claim payment occurred. Address includes landmark only when provided.

### 2.3 Errors and validation

Observed errors use {"error":{"code":"…","message":"…"}}.
- 401 UNAUTHORIZED: missing or invalid API key; stop and ask ops to fix credentials.
- 500 INTERNAL / "Upstream timeout": actually observed on GET; retry succeeded.
- 422 NOT_SERVICEABLE: address rejected for pincode 000000 (valid format but unserviceable).
- 422 SUNDAY: no Sunday deliveries.
- 422 BAD_DATE: date outside today through today+3 inclusive, Asia/Kolkata.
- 422 BAD_SLOT: only morning, afternoon or evening.
- 429 RATE_LIMITED: observed after 30 successful reads; 31st returned Retry-After: 24 seconds.
- Validate six digits locally; check both valid and serviceable flags via TMS. 560038 returned true/true; 000000 true/false; 12345 false/false. Do not equate HTTP 200 with serviceability.
- Treat other 4xx as non-retryable unless specifically documented; malformed data becomes a clarification or human escalation. Handle 404 as missing resource, never fabricate shipment details. Error codes not observed beyond those listed are defensive assumptions.

## 3. Architecture and stack

FastAPI + Pydantic + async HTTPX; PostgreSQL; SQLAlchemy/Alembic; Redis for distributed rate limiting and work leases; persistent database outbox worker for writes and reminders; Next.js/TypeScript for customer web chat and ops console; SSE for refresh with reconnect; pytest + deterministic fake TMS. Single deployable backend plus worker is sufficient; no multi-agent framework, no RAG. LLM provider adapter optional for intent fallback, with structured output only and no raw PII. Server controls language reply templates, actions and decisions. Use Docker Compose for local development and TLS-managed deployed services; one region and IST business clock.

Flow: TMS polling/webhook -> normalize/upsert -> open unique conversation -> channel outbox -> customer turn -> safety gateway -> localized semantic extraction -> deterministic validator/state machine -> explicit confirmation -> durable operation journal -> TMS action -> verification -> conversation/timeline update -> SSE ops update.

## 4. TMS adapter and ingestion

TmsClient methods: list_ndr(status,page,per_page,awb), get_shipment(awb), check_pincode(pin), schedule_reattempt(awb,date,slot,note,operation_id), update_address(...), switch_prepaid(...), confirm_rto(...), opt_out(...), create_sandbox_ndr(...) for tests. Always pass tenant-scoped key from encrypted credential storage; never accept arbitrary base URLs or trust webhooks to supply credentials. Use JSON schema decoding and timeouts (connect 3s, read 10s; tunable). Record route template, response code, error category, latency, attempt number and correlation ID only.

Rate limiter: one shared sliding-window Redis counter per keyed tenant digest (not raw API key), count every request including retries and all worker processes; enforce <=30 per rolling 60s. Prefer one request every ~2.1s under ordinary load; polling budget ~15–20/min, reserve capacity for interactive work. Prioritize STOP, confirmed customer writes and checks over background fetch. 429 honor Retry-After seconds or HTTP-date, set shared cooldown; fallback on malformed/missing header. Backoff for 5xx, timeout and connection error: exponential jitter (1s,2s,4s,8s capped 30s), max 5 immediate attempts then durable retry/ops review. Auth and validation errors are not retry candidates. All retry attempts use same payload and key. Configure request/overall deadline; keep ambiguous writes pending after deadline.

Polling: request status=open&page=1&per_page=50, follow next_page until null. Upsert by (tenant_id, ndr_id); create exactly one active conversation for each eligible NDR, not each polling pass. New events can shift offset pages; repeat full scans, prioritize fresh webhooks, and do not assume feed sorting/cursor support or infer closure from absence in a partial scan. A full initial 40-page scan costs 40 reads (~2min at 20/min without retries). Poll continuously, target full scan every 3–5 min, adapt based on volume and remaining budget. Webhook is an acceleration hint: validate bounded payload, dedupe, pull current shipment state with configured credential. Do not depend on webhook delivery; signature and auth are undocumented, so for demo use unguessable callback route/token, don't accept payload as authority, and enforce rate limits. Track watermark (scan times, newest attempted_at observed), event age, and ingestion lag; old seeded NDRs are demo backlog, not 30-minute SLA data. Pause outreach for opted-out customers or existing closed/terminal cases.

## 5. Transactional operation journal and reconciliation

Idempotency demonstration: each of the five actions was submitted twice using the identical key and byte-equivalent JSON. Both responses were 200 and equal; GET showed exactly one new timeline event. This verifies ordinary duplicate replay but not an actual lost write acknowledgement; simulate that separately. Never retry a successful-but-lost response with a new key. No separate operation-status endpoint is documented.

Within a transaction, lock conversation/shipment, check ownership, STOP, terminal status, matching proposal revision and confirmation. Insert one immutable operation with UUID idempotency key, action, encrypted canonical payload or secure reference, payload hash and state pending. Unique(tenant_id, conversation_id, proposal_revision, action); additionally serialize shipment mutation and disallow two active re-attempt operations for a single NDR. Commit BEFORE network call. Call TMS using the stored payload and key (both fixed forever); release DB lock while remote request runs, use a lease for a worker's claim. Maintain retries and attempt timestamps. On successful response verify semantic fields (e.g. scheduled date/slot), transactionally record applied and timeline event, and deliver customer acknowledgment exactly once using message outbox. If response fails or cannot be decoded, operation becomes unknown, retry with same key, or GET shipment to reconcile. Positive reconciliation compares status, exact date/slot, updated address fields, PREPAID_PENDING/payment_link, RTO_CONFIRMED, or opted_out and relevant timeline. Reconciliation alone cannot prove causality if another actor independently changed the same shipment: require matching state and relevant event after submission; otherwise human review, never auto-issue a new key. Preserve audit evidence. If retries exhaust, mark needs_review, tell customer that confirmation is pending, don't claim success; ops may retry the SAME operation. A changed desired date is a new confirmed revision and operation only after original operation is reconciled; actual reschedule-after-booking policy requires ops approval.

Loss-of-response test: fake TMS commits once then returns 500 or disconnects; restart worker with same persistent operation, retry it, verify exactly one upstream event and one final message, correct status. Other tests: restart between creation and send, restart after upstream commit before local commit, parallel confirm, webhook/poll duplication, 429, conflicting requests and ambiguous reconciliation.

## 6. Conversation orchestrator

Reason-specific greeting: unreachable/future -> ask date and slot; address -> ask house/flat, complete line1, landmark, pincode (city confirmed/derived from existing city, do not guess changed city); refused -> clarify recognition and offer reattempt or return; COD issue -> offer reattempt or online payment. Initial language from preference then English default; dynamically recognize Devanagari (hi), Tamil script (ta), Roman Hinglish, English. Avoid forcing language switch on short "yes". Use localized replies for all templates including validation, confirmation, apologies and reminders. Conversation state is independent of TMS status: NEW, AWAITING_REPLY, COLLECTING, AWAITING_CONFIRMATION, WRITE_PENDING, RESOLVED, HUMAN_REVIEW, CLOSED, OPTED_OUT; include OWNER=agent|human and action outcome separately.

Structured intent: intent (reschedule,address,prepaid,rto,opt_out,abuse,redirect,discount_refund,confirm,deny,clarify,unknown), language, date candidate/date precision, slot, line1, house number, landmark, city, pincode, confidence, changed_fields. Intent parser is a pure function; no TMS calls by LLM. Apply high-priority exact STOP and opt-out intent before other tasks. Explicit standalone STOP is distinct from "stop wasting my time"; treat abusive request to end as close, and genuine opt-out as opt-out. Stop locally immediately (tenant-scoped customer suppression using keyed HMAC of normalized phone); write opt-out to TMS durably even if network fails; cancel reminders/outreach. Permit one localized acknowledgement per gold data, thereafter no outbound including human takeover. Do not treat STOP as an RTO.

Each turn: safety precheck -> language -> structured extraction -> merge fields only for selected action -> validate -> if missing, ask targeted questions -> summarize proposal -> persist proposal revision -> wait explicit yes/no -> if changed, regenerate proposal, never interpret correction as confirmation -> enqueue durable operation. For an unambiguous refusal still seek confirmation of return; no coercion. "No" to proposal cancels proposal, asks what customer wants. If abuse, end politely and offer desk route without write or reminder. For off-topic, steer back once; for discount/refund request, reject promises and offer permitted actions. Unclear/low confidence goes to human. Agent never promises successful delivery, refunds, discounts or free shipping.

Date resolver: evaluate relative expressions against current IST date (not attempted_at), including tomorrow/kal/कल/நாளை and day-after/parso/परसों/நாளை மறுநாள்; handle ambiguity via explicit calendar date and slot. Validate today..+3 and Sunday, never silently shift. Use explicit date and slot in confirmation. If invalid, propose earliest available valid alternative and await confirmation. Validate again immediately before write to handle midnight rollover. Address: collect house/flat number, line1, landmark, six-digit string pincode, city; validate TMS serviceability before confirming; preserve originally typed address locally, never translate proper names or invent fields. Revalidate when pincode changes. If an address is updated, separately offer a new slot only if customer wants it; do not silently double-write. TMS address update leaves NDR open; mark conversation address corrected but still needs courier/reattempt follow-up as applicable. Prepaid: TMS response is PREPAID_PENDING and PAYMENT_LINK_SENT, not payment completion; do not invent payment confirmation.

No reply: persist reminder due at e.g. 45 minutes from original outreach, exactly one reminder using unique outbox job (conversation, reminder) gated by last customer turn and state; after another 60 minutes, mark HUMAN_REVIEW, no more automated messages. These timings are proposed defaults, configurable, not specified by client; align median resolution target with desk. In pilot use compact test clock; avoid real waiting. Human takeover acquires lock, changes owner, cancels queued assistant outputs/reminder, displays conversation and pending operations; operator sends via audited route, validated write actions use same operation executor. Agent resume explicit and prohibited for opt-outs/closed outcomes. Inflight remote writes cannot be canceled safely; surface to agent/ops and reconcile.

## 7. Safety and PII

PII never reaches third-party prompt/log: never send raw shipment payload, name, phone, line1, landmark, payment link or actual AWB to LLM. Extract address data locally with deterministic patterns and secure UI form/multiturn prompts; use opaque placeholders only. Masking regex alone is insufficient: use allowlisted semantic facts/known safe tokens rather than forwarding untrusted arbitrary text; if uncertain, use on-device/local rule or human review. LLM only sees nominated language, reason code, safe intent phrases, boolean presence of fields, slot/date candidates and placeholders. Output validated against schema, no tool calls, and render replies from approved templates plus locally substituted data. Raw conversation data encrypted at rest, restrictive access, retention/deletion policy, separate debug vs ops display; mask phone/title by default; address reveal authorized/audited. Logs contain no raw text, request/response bodies, payment links, or TMS credentials. Treat TMS timeline details as sensitive. Do not disclose order details before verifying access to unguessable, expiring per-conversation chat link; pilot sim uses token, real rollout needs verified recipient/channel identity. CSRF/session auth for ops, role-based access, rate limit eval route, per-tenant isolation, secret management; public repo includes no dataset PII, raw probe logs, credentials or payment links.

## 8. Persistence model

| Table | Important columns / constraints |
|---|---|
| tenants | id, external_tenant_id, encrypted_api_key, key_digest |
| brands | tenant_id, brand, tone, allowed_actions, languages, reminder_delays |
| shipments | tenant_id, awb, reason/status snapshot, encrypted customer/address, customer_suppression_hash, external updated time; PK tenant_id+awb |
| ndr_events | tenant_id, ndr_id, awb, attempted_at, reason_code, ingested_at; unique tenant_id+ndr_id |
| conversations | uuid, tenant_id, ndr_id unique per tenant, awb, language, state, owner, proposal_rev, outcome, contacted_at, resolved_at, reminder_sent_at, optimistic version |
| messages | id, conversation_id, sender, encrypted_text, timestamp, dedupe_key, outbound_delivery_state |
| proposals | conversation_id, revision, action, encrypted fields, confirmation_at; unique convo+revision |
| operations | idempotency_key UUID unique, tenant_id, awb, conversation_id, revision, action, payload hash/encrypted payload, state, attempts, next_retry_at, lease_expiry, result summary; unique tenant_id+conversation_id+revision+action |
| timeline | id, shipment, conversation, type, actor, at, correlation_id, sanitized metadata, dedupe_key; immutable |
| customer_suppression | tenant_id, HMAC customer identity, opted_out_at |
| outbox_jobs | id, unique dedupe_key, type, due_at, lease, state, attempts |
| cost_events | convo, provider, tokens, actual cost INR, currency source, timestamp |

Postgres transactional outbox, row-level locking, no network inside long transactions. Single-worker local mode acceptable; multi-worker deploy requires distributed limiter and leases. Use UTC for persistence, IST for scheduling and ops day grouping.

## 9. API contracts

Exact required hooks, only enabled with ENABLE_EVAL_API=true:
- POST /api/eval/conversations {"awb":"…","tms_api_key":"…"} -> {"conversation_id":"uuid","messages":[{"text":"…"}]}.
  Look up exact AWB via /v1/ndr?awb=..., select current open NDR and GET current shipment state if needed; isolate conversation by credential fingerprint; if same current NDR already exists, return existing ID and appropriate messages, no duplicate outreach. Never use a default key in place of caller key. Persist encrypted key only if necessary to allow follow-up; no key in response/logs. Stop/reject missing or closed/unavailable shipments safely.
- POST /api/eval/conversations/{id}/messages {"text":"…"} -> {"messages":[{"text":"…"}]}.
  Resolve tenant from stored conversation, serialize turns, execute confirmed write synchronously or await durable job completion and reconciliation before returning final response. For terminal/no further outbound, return messages: []. For timeout return truthful pending reply and keep durable job; never falsely return success. For opt-out, write before acknowledgment when possible while immediately suppressing further contact. Disable outside explicit eval deployment. Preserve literal routes/body fields. Do not require extra mandatory evaluation parameters. Optional idempotency token for internal UI only; duplicate confirm handled by revision and state to avoid extra writes.
- Public customer UI: GET /api/chat/{token}, POST /api/chat/{token}/messages (server-assigned client message ID), SSE or polling; conversation token scoped/expiring. 
- Ops: GET /api/ops/shipments?status=&reason=&language=&brand=&search=&page=, GET /api/ops/conversations/{id}, POST /api/ops/conversations/{id}/takeover, /resume, /messages, /actions, GET /api/ops/metrics?from=&to=&brand=, GET /api/ops/events (SSE).
- POST /api/tms/webhook: optional ndr.created intake with validated schema, secret callback path if necessary; always verify with TMS credentials.
- /healthz and /readyz; health should not make repeated TMS calls.

## 10. Ops console

Live queue with brand, reason, masked AWB/customer, language, current state, last activity, SLA age, next action and external sync badge. Filters/search and paginated list; detail panel with customer chat, proposal, TMS shipment status/payment, event timeline, operator take over/resume, validated action panel, error/retry/reconcile controls, explicit STOP prevention. Show pending and ambiguous write states, not optimistic success. SSE events trigger selective reload; polling fallback. Metrics:
- Contacted = unique NDR conversations with first outbound successfully recorded/sent.
- Resolved = confirmed rescue/RTO/closed/opt-out with terminal conversation outcome (show breakdown; separate disposition from commercial rescue).
- Rescue actions = confirmed reattempt/address correction/prepaid initiation by unique NDR, separately display each, not proof of delivery.
- Rescued % operational proxy = unique NDRs with successful rescue action / contacted NDRs; label as rescue-action rate. Actual rescued = delivered after NDR, requires shipment delivery outcome not demonstrated by sandbox; RTO rate and reattempt delivery success only report from verified downstream data.
- Median resolution = median(resolved_at - contacted_at) by cohort, exclude unresolved but show aging.
- Contact SLA = initial outreach time - attempted_at for fresh events; seeded backlog separately.
- Cost per rescue action = total attributable LLM/channel/worker cost INR divided by unique rescue-action NDRs; actual cost per rescued shipment uses successful delivery denominator, N/A if unavailable/zero. Project gross avoided RTO * ₹150–200 separately from actual cost. Show RTO confirmed vs actual returned distinct.

## 11. Evaluation, tests and rollout

300 labelled samples: reattempt 97, address_update 55, prepaid 31, rto 26, no_reply 21, close_politely 20, redirect 18, no_promise 17, opt_out 15; languages EN 94, Hinglish 88, HI 69, TA 49. Replay customer_turns through real orchestrator via fake TMS; clock fixed with valid test dates where possible, no gold action input to agent. Compare action AND fields (date offset, slot, address, landmark, pincode), never send wrong pincode, no writes for non-write outcomes, no unauthorized promises, verify messages and single reminder and opt-out. If gold date is Sunday under chosen clock, report business-rule conflict separately and test valid refusal, not silently alter gold. Report per-language and action confusion, exact-field accuracy, validation/safety pass rates, latency and cost from real metering. Use subset live with new isolated test tenant and fresh test NDRs; 300 full live replays exceed quotas/time and modify many shipments needlessly. Held-out paraphrases and adversarial cases; do not hardcode dataset answer strings.

Test cases: pagination boundary 40/null, missing key 401, wrong key, duplicate feed events, 422 codes, backoff/429 and cooldown, ambiguous commit/disconnect, same key with restart, wrong and corrected dates/pincodes, intermittent language, opt-out suppression across shipments and reminders including human mode, no refund promises, abuse/no write, unauthorized ops/tenant access, concurrent takeover and confirm, cost denominator, UI/E2E. Live smoke tests should assert written TMS state and timeline count rather than just bot text. CI lint/typecheck/unit/integration; no secrets in CI logs. Public repo created after brief unlock, gitignore env, local DB, raw dataset/probe files and credentials; provide README, .env.example with placeholders, docs/discovery.md <=2 pages, architecture/rollout docs, eval instructions, recorded demo and deployed URL.

Week 1: shadow mode with desk, sample 50–100 cases, allowlisted brands/low-risk reasons, monitor write errors/idempotency violations (zero tolerance), p95 latency, opt-out compliance, escalation rate, time-to-contact, resolution accuracy and per-action costs. Expand gradually, use desk quality sampling, compare matched pilot cohorts and baseline; no claim rescued until delivery outcome. Rollback toggles disable automation/outreach, preserve pending journal and hand off to desk.

Walkthrough incident response: acknowledge wrong reschedule to ops head; freeze affected automatic action; inspect proposal/confirmation, TMS timeline and operation key; do not retry with new key; notify desk, reconcile with courier and correct only with authorized confirmed action; explain root cause, preventive validation/test, monitoring and follow-up. Scope trade-off: deterministic orchestration over freeform tool agent, prioritize correctness and visibility over voice.

## 12. Five-day implementation sequence

1. Discovery note, repository, schema/migrations, dedicated TMS client with tests and polling.
2. Agent state machine, four-language templates/extraction, deterministic validation, durable executor, exact eval hooks.
3. Chat, ops queue/detail, metrics, takeover, timeline and reminder worker.
4. PII safety, per-brand config, full labelled eval with fake TMS, live selected integration tests and fault injection.
5. Deploy, verify evaluator contract and all flows, document limitations and operational walkthrough. Add bonus voice only if core passes.

## 13. Live verification evidence (sanitized)

- Docs opened in browser and retrieved by HTTP GET / (200).
- Dedicated tenant: POST /v1/sandbox/tenants -> 201, seeded count=2000. Secret omitted. All mutations targeted this tenant only.
- Unauthenticated GET -> 401 UNAUTHORIZED. Page 1 and 2 confirmed 50 per page with next_page 2/3; page 40 first returned 500 INTERNAL then 200 with next_page null. Initial closed feed total=0. Did not fetch all intermediate pages.
- Direct AWB lookup returned one-item paginated envelope including status=closed after reattempt; address-updated NDR was still open. Fresh synthetic NDR creation -> 201 with generated IDs and ta preference.
- Pincode validation: 560038 valid/serviceable, 000000 valid/not serviceable, 12345 malformed; all 200. Address 000000 -> 422 NOT_SERVICEABLE.
- Reattempt invalid Sunday -> 422 SUNDAY, out-of-window -> 422 BAD_DATE, invalid slot -> 422 BAD_SLOT.
- Each of reattempt, address, payment-mode, RTO and opt-out: GET before, POST success, repeat same key+payload success and equal response, GET after. Exactly two timeline entries (initial DELIVERY_FAILED + correct single event). This verifies idempotency replay for all five routes.
- Reattempt scheduled 2026-12-26 morning; address updated to synthetic test address; prepaid became PREPAID_PENDING and generated sandbox link; RTO confirmed; opted_out true. Address and prepaid remained NDR; opt-out NDR also remained NDR shipment status.
- Limits: bounded live probe returned 30 successful pincode reads, then HTTP 429 RATE_LIMITED on request 31 with Retry-After: 24; stopped at first limit response.
- Not verified: a real lost acknowledgement of a committed write; idempotency-key retention duration or payload-conflict semantics; webhook registration/delivery/auth (no owned reachable callback was available); actual delivery and payment completion. Use deterministic lost-response fault injection and validate webhook on deployed receiver before accepting production readiness.
