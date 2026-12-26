# TMS sandbox serviceability and loop prevention

## Verified read-only API checks (26 Dec 2026)

Dedicated sandbox tenant; GET `/v1/pincodes/{pincode}`. Every row below was
checked through the live mock TMS, not inferred from a postal directory.
These are examples, **not an exhaustive allowlist** and not a claim about actual
courier coverage or geographic address correctness. The sandbox may change.

| PIN | valid | serviceable |
| --- | --- | --- |
| 560038 | true | true |
| 500032 | true | true |
| 400021 | true | true |
| 411021 | true | true |
| 110016 | true | true |
| 600020 | true | true |
| 226010 | true | true |
| 641012 | true | true |
| 800012 | true | true |
| 506371 | true | false |
| 522918 | true | false |
| 522019 | true | false |

Earlier probes: 000000 returned valid=true, serviceable=false; 12345 returned
valid=false, serviceable=false. The local parser rejects malformed PINs before
calling the endpoint. Use a matching synthetic address (e.g. Flat 12, Sample
Avenue, near Library, city: Bengaluru, 560038) for successful sandbox tests.

## Expected evaluation behavior

- A valid but unsupported PIN is a **TMS serviceability rejection**, not failed
  intent detection or a missed address update. Never substitute a different PIN
  or suggest using a test PIN for a real delivery. Real address corrections
  must match the actual address. The backend always consults live TMS and does
  not hardcode this example list.
- If the customer corrects a mistyped PIN, preserve previously supplied address
  details, validate the new PIN, request explicit confirmation, and then write
  exactly once.
- At most three rejected PIN submissions per conversation. Both locally malformed
  PINs and explicit non-serviceable/invalid responses count. The third puts the
  case in human_review (not resolved); the automated customer chat stops asking,
  retains the encrypted address draft, and records PINCODE_REVIEW_REQUIRED.
  The ops review/assignee UI is a later milestone. No address write is attempted.
- PINCODE_REJECTED timeline entries contain reason and attempt count, without
  raw PINs or customer data. The persisted count survives restart and a replay
  of the same customer chat request ID doesn't increment it again.
- Transport failure is not evidence of an unserviceable PIN; do not count it as
  a customer validation failure. Existing TMS bounded retries remain in place.
- STOP still opts out after handoff; no further automated contact.

## Manual PowerShell check

```powershell
Invoke-RestMethod -Uri "https://d2fx6o52qv8n2b.cloudfront.net/v1/pincodes/560038" -Headers @{Authorization = "Bearer $env:TMS_API_KEY"}
```

Use your dedicated sandbox key, never expose it in a public README, log or commit.
This check is read-only. The offline 300-case harness uses simulated serviceability,
not a live allowlist; loop regressions are separately asserted in automated tests.
