# Phase 4: customer-facing web chat

## Architecture

Browser (HTML/CSS/vanilla JS, same origin) → authenticated chat API → existing
Service → encrypted SQLite + TMS client and durable write journal. The protected
demo launcher creates synthetic NDRs in the configured dedicated tenant or opens
existing conversations in that tenant. The customer can see its own transcript,
send a message, select suggested replies, and opt out. Replies and reminders are
loaded every three seconds from the actual message store. The shell is English,
while agent content and quick replies support English, Hinglish, Hindi and Tamil.

## Interface and contracts

| Route | Authorization | Purpose |
| --- | --- | --- |
| GET /chat | Public shell; no data | Customer chat |
| GET /demo | Enabled by flag | Launcher shell |
| GET /api/chat | Chat bearer | Scoped transcript, state, masked AWB |
| POST /api/chat/messages | Chat bearer | JSON text and UUID request_id; returns refreshed snapshot |
| GET /api/demo/conversations | Demo bearer | Up to 100 recent tenant-scoped summaries |
| POST /api/demo/conversations | Demo bearer | reason, language, UUID request_id; creates synthetic NDR and returns chat_path |
| POST /api/demo/conversations/{id}/link | Demo bearer | Return signed chat_path for same-tenant conversation |

The exact evaluator routes remain separate, opt-in, and unchanged. Each browser
message UUID is durably claimed before execution under the conversation lock.
Completed exact duplicates return the current snapshot without another turn;
different text under the same UUID, an uncertain prior submission or an already
closed conversation returns 409. Uncertain turns must be reviewed, not blindly
replayed. TMS mutation idempotency is handled separately by the existing write
journal, which persists operation IDs before requests. Demo creation also passes a
stable key derived from its submitted UUID to TMS.

## Security and scope

Chat links carry a signed, expiring (24 hours) capability in the fragment; requests
send it in Authorization, not in paths or query strings. The signing key is derived
from the existing local store key. Possession of the link grants chat access; it
is not customer identity verification. Do not put links in analytics, support
tickets or public repositories. The demo token is an operator-only shared secret
(16+ characters), held in browser memory, and is disabled by default. Use a strong
random token, HTTPS for any non-local deployment, and do not expose demo publicly
without additional access control. No real messaging, OTP verification, individual
token revocation, production RBAC, abuse throttling, or multi-process support.
Responses are not cached; chat pages enforce a restrictive CSP and no referrer.
The API never sends the TMS key, raw shipment record, name, or phone to the
browser. The authorized transcript may contain customer-supplied address details,
as needed to confirm corrections. Treat it as private PII. The existing model
fallback and logging policy remain unchanged.

## Verification

- Run `python -m unittest discover -v` (46 tests including nine new chat tests).
- JS syntax checked with Node.
- New chat API tested against a dedicated live sandbox tenant: fresh synthetic
  NDR → proposal → confirm → repeat the same request UUID → GET shipment. Exactly
  one REATTEMPT_SCHEDULED event, correct date/slot and state.
- Chromium executable unavailable in this environment; perform the browser
  checklist locally before submission.

## Local browser checklist

1. Start the server using README instructions; open /demo. An invalid access token
   must not reveal conversations; the valid token unlocks the launcher.
2. Create a fresh customer-not-reachable NDR, English. Confirm the opening message.
3. Type an explicit future non-Sunday date plus morning, confirm "Yes, correct".
   Verify resolved state, confirmation text and disabled composer. Refresh; the
   signed link still works while valid. No further reattempt should be created.
4. Create a fresh address-issue NDR in Hindi or Tamil. Try an invalid PIN, then a
   synthetic complete address plus a known serviceable PIN. Confirm and inspect TMS.
5. Create a fresh COD issue conversation; test online payment and confirmation.
   It may become prepaid-pending; it does not assert payment success.
6. Create a new conversation; send STOP or use Stop messages. Further automated
   replies and reminders must stop.
7. On desktop and mobile viewport confirm chat scrolls, inputs remain visible,
   and the thread shows replies. Open /chat without a signed fragment; no data
   should be returned.

Next milestone: an authenticated ops queue, filtering, shipment timeline, metrics,
and explicit human takeover/resume. Deployment and final acceptance tests follow.

### Address-collection hotfix (Phase 4)

Address drafts are retained across customer turns and application restarts.
Follow-up questions list only missing fields (number/address, landmark, city or
PIN), localized in the conversation language. A standalone nearby landmark name
can complete a draft when it is the only missing field; common acknowledgments
and recognized off-topic messages do not populate it. A later flat/house number
can complete a stored locality. The parser accepts PINs separated by en/em dashes
and explicit `city: ...` corrections; it does not guess a city from locality text.
If the original shipment city is incorrect, supply the explicit city correction.
The final address still requires serviceability validation and confirmation before
TMS mutation. Parsing remains heuristic, so inspect the confirmation carefully;
an address without a recognizable building/house number may still need human
review. This hotfix has 53 passing local automated tests, including seven new
address regression tests, and the in-sample offline benchmark is 300/300 strict.
No new live pincode coverage check was performed for the reported address.

### Pincode serviceability and loop prevention

See [pincode-testing.md](pincode-testing.md) for verified sandbox examples and
expected evaluation behavior. Three actual rejected PIN submissions trigger
human review instead of an infinite prompt loop; no address write is attempted.
