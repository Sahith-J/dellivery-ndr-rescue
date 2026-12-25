# Phase 3 — durable intake and background execution

## Architecture

FastAPI lifespan explicitly starts one daemon worker when ENABLE_BACKGROUND_WORKER=true. The worker shares Service, SQLite and the in-process TMS limiter with HTTP handlers. A tick is guarded against overlaps. It prioritizes due reminder/handoff, due operation recovery, one feed page and a small import batch. On shutdown it requests stop and waits up to 30 seconds; outstanding network requests may complete later, so a persistent journal is essential. Do not run separate workers or multiple Uvicorn instances against this pilot DB.

The intake transaction persists encrypted NDR inbox records and the next page pointer together. A restarted process resumes page scanning, repeats the complete scan after next_page=null and deduplicates on tenant plus NDR ID. Offset pagination can shift when the feed changes; repeat scans rather than infer closure from a missing record. Eligible open events (default within 120 minutes) enter the queue; imports prioritize most recent failed attempt. Each shipment is checked against TMS current status before composing the initial local message. Closed shipments are skipped and upstream opt-out propagates local suppression. Explicit demo backlog mode accepts older seeded records, which do not count toward a fresh-event SLA.

## Safety and scheduling

- Background worker off by default; dedicated sandbox key required when enabled.
- Default 15-second ticks, one 50-record feed page, three shipment checks, at most two due operation recoveries, shared 30/minute global per-key limiter. Actual throughput depends on upstream responses and retries. Pilot backlog can exceed processing capacity; report lag and do not claim SLA guarantee.
- Reminders and handoff are atomic by tenant, initial no-reply only: 45 minutes and another 60 minutes. One unique reminder message and timeline event; no additional automatic reminders after opt-out, customer reply or closed state. These timings are proposed defaults.
- Durable operation backoff (15s exponential capped 300s), five application attempts before human review. For ambiguous response, compare current TMS fields plus post-operation timeline; matches establish desired current state but not causal attribution. If no match, replay same key only while action valid; stale reattempt needs review. Never create a new operation key in recovery.
- No network calls for expired or invalid NDR input. Never log raw TMS payloads, full error strings, customer text or keys. Worker health only reports aggregate counts.

## Verification

- 37 automated tests cover prior conversation/API behavior, persistent cursor and dedupe, stale and closed shipment skipping, suppression, encrypted inbox, lifecycle, tenant-scoped reminders, retry backoff, exhaustion and matching-state recovery.
- 300/300 strict in-sample cases remain passing using simulated TMS. Not held-out.
- Live bounded smoke: dedicated existing sandbox tenant only; page 1 and 2 returned 50 NDR events each, each tick imported 2 and persisted cursor to 2 then 3. 4 local conversations created, 96 queued, no errors. No live TMS write-back was required for this intake test; recovery tested separately with simulation.
- Remaining: authenticated customer and ops interfaces, human takeover, webhook registration, multi-process distributed limiter/leases, production DB and deployed end-to-end load test.
