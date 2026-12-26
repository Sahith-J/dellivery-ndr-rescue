# Submission and walkthrough

Deadline supplied by candidate: 27 Dec, 11:59 PM IST. Public repo must be created
after 21 Dec, 12 AM. Live link must work without candidate and remain reachable
through 31 Jan. Links lock after submission.

## Before pressing Submit

- [ ] Confirm the GitHub repository is public, correct root, created after unlock.
- [ ] Latest commit contains Phase 6 and CI checks are green (including Docker build).
- [ ] Verify public HTTPS origin and /healthz from an unrelated device/network.
- [ ] ENABLE_EVAL_API=true: run scripts.deployed_smoke base --live with dedicated key.
- [ ] Verify /eval-playground is usable with evaluator's own test tenant.
- [ ] Optional: verify /try uses an isolated, quota-bounded public-demo sandbox.
- [ ] Verify /ops and /demo with their distinct private credentials.
- [ ] Restart the hosted service and verify previous conversations survived.
- [ ] Test unsupported PIN → third rejection → human review → human takeover.
- [ ] Check README, discovery <=2 pages, architecture, deployment and test docs.
- [ ] Check git status and history for secrets, raw pilot data, local state, logs.
- [ ] Check usage quota / account eligibility and availability until Jan 31.
- [ ] Submit only the actual public repo and service origin, never a signed chat
      URL or secret. Securely provide operator/demo credentials if requested.

Free service limits remain a real deployment risk. Do not claim continuous
availability until verified; local tests cannot guarantee host uptime or hidden
automated evaluation performance.

## Three-line description (paste after successful deployment)

Built a multilingual NDR rescue agent with WhatsApp-style customer chat that resolves failed deliveries through confirmed rescheduling, address correction, prepaid requests and returns.
Integrated the real sandbox TMS using rate-limited retries, durable idempotent write-backs, pincode checks, opt-out safeguards and a per-shipment timeline.
Shipped an operations console with human takeover, rescue metrics, brand policies, and reproducible tests covering 300 supplied customer conversations.

## Walkthrough: explain a wrong reschedule to the ops head

"I'd first acknowledge the wrong date, freeze automation for the affected shipment
and check customer transcript, confirmed proposal revision, operation ID and TMS
timeline. I would not issue another booking while the original write is ambiguous.
Once ops verifies the actual shipment state, ask the customer to confirm the
correct date; if the sandbox cannot amend a terminal booking, route to ops rather
than pretending it succeeded. Investigate the parsing or confirmation root cause,
add a regression, and audit the surrounding cases. I own communication, remediation
and monitoring, not just the code."

## Scoping trade-offs

- Polling, not unverified webhook contract; bounded rate limits and persistent
  cursor/inbox. Hosted maintenance-only option avoids unnecessary quota/usage.
- Deterministic multilingual state machine plus optional masked intent-only model
  fallback. No arbitrary model-generated TMS payloads. Clear confirmation before
  mutation, local encrypted draft, nonserviceability review after three failures.
- SQLite single replica for pilot and simple deployment; PostgreSQL/leases/RBAC/
  external messaging and real payment verification are out of scope.
- Web chat, not third-party WhatsApp integration; demo tokens and scoped links.
- Human takeover allows manual chat and safe agent resume, not unsupervised
  overwrite of terminal or unresolved upstream actions.

## Week 1 measurement

Compare eligible COD first-attempt failures against a matched control by brand,
reason, region and time. Measure eventual RTO rate and successful second delivery
using later TMS delivery outcomes, not just the agent's initiated rescue proxy.
Also track local contact/reply rates, confirmed outcomes, time-to-resolution,
write failures and duplicate writes, human review rate, opt-outs, PIN rejection,
language accuracy, review throughput, observed cost per resolved/rescued shipment
and incremental avoided RTO cost using client-provided ₹150–₹200 per actual RTO.
Do not use address correction or payment link as proof of a physical delivery.

## Verification evidence

- Dedicated sandbox endpoint contract verified during discovery.
- 79 tests pass locally, including brand policy, exact evaluator hooks,
  three-PIN guard, tenant isolation, human takeover, duplicate write and restart
  behavior. 300/300 strict supplied cases passed offline (in-sample; simulated PIN
  serviceability, not hidden benchmark).
- Prior live sandbox smoke and ops takeover flow passed. Phase 6 real HTTP server on localhost also passed deployed_smoke --live; fresh evaluator playground created and opened a test NDR. Fresh deployed smoke
  must pass on the actual hosting URL before submission.
- Rule-only offline model cost is ₹0; this excludes compute, operator labor,
  messaging and actual delivery costs. Estimated LLM cost per rescue action is
  also ₹0 in the rule-only offline test, not a production unit-economics claim.
