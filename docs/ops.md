# Phase 5 — Operations workspace

## Purpose and design

Single-origin FastAPI serves a responsive HTML/CSS/JS dashboard at /ops. Operators
unlock it using their own random bearer token, distinct from the sandbox demo
token. The configured TMS_API_KEY selects the tenant server-side. No customer
identity, phone, or address is returned in queue rows; brand and last six of AWB
are displayed. Selected shipment details include the full AWB, authorized private
transcript, encrypted draft decrypted only for the authenticated operator,
non-PII audit metadata, and the write journal. Do not copy this private data into
public issues or logs. The shared pilot ops secret is held in page memory; locking
the view clears message/detail displays and the token. All API responses use
no-store and the page has CSP and no-referrer headers. Production individual
accounts, RBAC, session expiry/revocation, HTTPS and abuse throttling remain to
implement; run localhost for the pilot and gate any deployed instance.

## Routes

All /api/ops routes require the Ops bearer token and are scoped to TMS_API_KEY.
The customer capability and demo credentials are not accepted as ops credentials
unless you deliberately configure identical tokens (do not do that).
ENABLE_OPS_CONSOLE is off by default; enabling it requires OPS_ACCESS_TOKEN
(16+ characters) and TMS_API_KEY.

| Route | Behavior |
| --- | --- |
| GET /ops | Ops shell; no data until unlock |
| POST /api/ops/query | Filters by state, reason, language, owner, brand or last six AWB; page/per_page, global metrics |
| GET /api/ops/conversations/{id} | Tenant-scoped detail, transcript, draft, local timeline and journal |
| POST /api/ops/conversations/{id}/takeover | Atomic human ownership, stops agent and announces handoff |
| POST /api/ops/conversations/{id}/messages | Human-authored text and UUID request_id, deduped atomically |
| POST /api/ops/conversations/{id}/resume | Return to agent; clear previous proposal and send new reason-specific greeting |
| POST /api/ops/conversations/{id}/link | Issue a scoped, 24-hour customer capability |
| POST /api/ops/conversations/{id}/tms | Read actual upstream status, payment mode, date/slot and event names/timestamps only |

Queue search is in a POST body rather than URLs or logs. Queue and selected detail
poll the local store every five seconds. Local filters/pagination use an encrypted
tenant-row scan (bounded pilot workload around 2,000 NDRs); no per-row TMS fetch.
The TMS tab requests an upstream read only when explicitly clicked; the existing
shared limiter and retry client govern the request. Timeline details from TMS
are withheld to avoid returning upstream PII. Draft/authorized transcript are
necessarily private. No third-party scripts/fonts or network calls from UI.

## Metrics (all tenant, not just filtered page)

Each row represents an NDR conversation. Metrics are historical local counts,
not proof of external message delivery or final physical delivery.

| Metric | Definition |
| --- | --- |
| Imported | Conversations in configured tenant |
| Contacted | Distinct conversations with CUSTOMER_CONTACTED event (local outreach) |
| Responded | Distinct conversations with at least one customer message |
| Resolved | Distinct conversations with an applied reattempt, address, payment-mode, or RTO write |
| Rescue initiated | Distinct conversations with applied reattempt/address/payment-mode write |
| Rescue % | Rescue initiated / contacted × 100, null for no contacted conversations |
| Time to resolve | Mean minutes from locally created conversation to first applied qualifying operation, null for no outcomes |
| Needs review | Conversations currently in human_review, including human-owned cases |
| Pending TMS writes | Conversations currently write_pending |
| Pending intake | Worker inbox items still pending |

STOP and abuse do not count as successful TMS resolution. RTO is a resolved
decision but not a rescue. Prepaid pending is not payment success. The three
non-RTO actions are an intervention proxy, not a confirmed delivery; week 1 of
a real rollout should join later TMS delivered/RTO events and compare RTO rate and
reattempt success against comparable control shipments, then evaluate time/cost,
outreach opt-outs, serviceability rejection and human-review load.

## Operator workflow and safety

1. Select a shipment, inspect chat, local timeline, journal and on-demand TMS.
2. Take over an open or human_review conversation. Ownership changes atomically,
   state becomes human_review, and the customer sees an operator announcement.
   Any pending automated proposal is preserved only as an unconfirmed draft.
3. Customer replies continue to be stored while human-owned, with no automated
   response or write. Send a manually authored reply through the ops console.
   A request UUID dedupes double-clicks/retries. The operator must not promise
   refunds, discounts or ask for sensitive credentials; freeform human replies
   are not model generated. STOP still suppresses customer contact and triggers
   its existing idempotent write even while human-owned.
4. Resume only when the case has no unresolved pending/unknown/needs_review TMS
   operation. Clear the old proposal rather than trusting a stale yes, and ask
   the customer to restate the desired action. Existing write/confirmation
   mechanics are used. A terminal conversation cannot be reopened via this UI.
   While an active write is pending, takeover is disabled. After a write reaches
   needs_review, a human can communicate but cannot send the case back to
   automation until reconciliation outside this pilot UI. Never send a new key
   for an ambiguous write.
5. For a three-PIN rejection, the console's review filter exposes the case.
   The human can clarify actual serviceability with the customer, then resume.
   Rejection history stays persisted. No allowlist is hardcoded.
6. The customer-side link is a scoped capability (24-hour TTL). Open it for
   role-play; keep it private.

**Deliberate scope:** human takeover means manual chat and safe return to the
existing agent; direct operator override of TMS address/date/payment/RTO,
manual reconciliation of exhausted writes, operator assignments and individual
RBAC are not implemented. The safer pilot path is to ask the customer for
confirmation through the normal agent and its immutable write journal.

## Local acceptance checklist

- Run `python -m unittest discover -v` (70 tests, including 12 Phase 5 tests).
- Open /ops with the flag and token configured; wrong token must reveal no data.
- Enable demo, make a fresh NDR, filter queue by brand, status and language, and
  open the same conversation in two browser tabs (customer + ops).
- Take over; send a customer message. Ops should show it without a bot reply.
  Send an operator reply; the customer tab shows it within three seconds.
- Resume; send an explicit non-Sunday date/slot then yes; inspect the local
  journal and TMS tab for one applied reattempt event. Check updated metrics.
- Test three unsupported PINs, human_review filter, takeover and STOP; human
  message/reopen controls must become unavailable after opt-out.
- Inspect responsiveness at desktop and narrow viewport. Verify row selection,
  scrolling, filters, tab navigation, keyboard use, and empty results.
- Live QA (API): a new synthetic NDR in dedicated sandbox passed operator
  takeover, customer message, operator reply, safe resume, confirmed real
  reattempt and a single upstream event; local metrics matched. Automated tests
  passed 70/70; offline pilot 300/300 strict (in-sample, simulated serviceability).
  JS syntax and HTML IDs verified. Browser rendering remains unverified here
  because Chromium executable is missing.

Deployment and final end-to-end acceptance are the next milestone.
