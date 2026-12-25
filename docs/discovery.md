# Discovery note — Dellivery NDR rescue

## Users and current workflow
40 agents on the Gurugram NDR desk call customers from a spreadsheet. They reach ~35%; many shipments are already being returned. Around 18% of first COD attempts fail. Brands pay ₹150–200 per RTO. Ritu (operations head) needs measurable improvements; Fatima (desk lead) needs a live queue and takeover; Karan (TMS engineer) needs safe, rate-limited integration; customers need language-appropriate, convenient recovery.

## Success
Within four weeks: RTO rate on pilot brands from 31% to below 24%, reattempt success >70%, median resolution <2h, contact fresh NDRs within 30 minutes. Track contacted, resolved (including RTO and stop), rescue-action rate, actual successful delivery when available, p95 API latency, duplicates (zero tolerance), escalation, opt-out compliance and costs. Target ≤₹10 per actual rescued shipment; distinguish rescue action vs delivery outcome.

## Scope
Five reason codes, EN/Hinglish/HI/TA chat, validated reschedule (IST today+3, no Sunday), address plus landmark and serviceable six-digit pin, TMS-managed prepaid link, RTO on confirmed refusal, immediate STOP, abuse/off-topic handling, one reminder then handoff, timeline, ops console and exact evaluator hooks. No refund/discount/free delivery promises. No real WhatsApp onboarding, payment collection or live customer outreach in sandbox. Voice optional after core passes.

## Risks and mitigations
- TMS 30 calls/min/key, random 500 and lost response: bounded retry, shared limiter, durable stable idempotency key, observe timeline, reconcile uncertain state.
- Webhook loss: polling remains authoritative, dedupe by tenant and NDR id.
- PII/tenant leakage: encrypt local credentials, conversation/addresses; no raw PII in logs or third-party prompts; isolate tenant and authorize console.
- Wrong actions: deterministic rules, explicit confirmation, no silent rescheduling, human review.
- Overstated impact: address/prepaid can remain NDR; actual delivered-after-NDR is distinct.
- STOP: suppress locally before TMS write and propagate across customer conversations. Do not send further reminders or marketing.

## Pilot rollout
Shadow with desk, allowlisted brands, verify 50–100 cases and failure recovery, then expand. Freeze automation on incorrect booking or opt-out breach; inspect immutable operation/time evidence and handle using same key. Operational metrics are cohort-based, not guesses. Confirm exact baseline denominator and alert thresholds with Ritu.
