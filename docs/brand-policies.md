# Optional per-brand configuration (G2)

The default profile retains all four supported languages, all four resolution
actions and original tone. The evaluator requires unconstrained default
behavior; no discovered real brand contract is assumed. Configuring a brand is
optional and uses an operator-controlled JSON file, not untrusted customer
instructions or model output. See config/brands.example.json.

```powershell
$env:BRAND_POLICIES_PATH = "config/brands.example.json"
```

Restart the API after changing configuration. The example uses fictional brand
names; configure real brand names only after approval. Case-insensitive exact
brand match; variants not configured use the default. For deployed images the
example path is /app/config/brands.example.json. No secret data belongs here.

- tone: standard, warm, formal. The controlled tone affects greeting and
  confirmation templates, without allowing arbitrary prompts that could promise
  discounts/refunds.
- allowed_actions: a nonempty subset of reattempt, address, payment-mode, rto.
  Disallowed requests are routed to human_review with a BRAND_POLICY_BLOCKED
  audit event, no write. The action is checked both when proposed and confirmed;
  an already-enqueued ambiguous write follows the original immutable idempotency
  recovery contract rather than silently issuing a replacement operation.
- languages: a nonempty ordered subset of en, hinglish, hi, ta. Initial language
  uses customer preference when allowed, otherwise the first configured language.
  Detected unsupported turns get a supported-language prompt, not a write.
  Language detection is heuristic. STOP always takes precedence over the brand
  profile, even if the opt-out is in an otherwise unsupported language.

Opening suggestions, reminders, operator resume and action menu use the same
profile. The ops write-journal tab displays the active policy. Profiles do not
bypass global TMS serviceability/date/confirmation checks or opt-out suppression.
Policies are loaded at startup and not editable through customer chat.
