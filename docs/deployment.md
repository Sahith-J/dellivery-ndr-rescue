# Phase 6 — deployment (public evaluator + durable state)

## Hosting contract

Run exactly one Uvicorn process and one service replica with a persistent writable
volume mounted at /data. Keep the SQLite file, WAL and generated Fernet key on
the same persistent volume. Never delete/reset the volume to fix an unrelated
deployment. If choosing an explicit DATA_ENCRYPTION_KEY, set it once before the
initial deployment; changing it breaks decryption of existing records. The
container refuses to start without a mount, fixes volume ownership, drops to a
non-root application user and turns off access logs. PORT is chosen by host.
Use HTTPS for public traffic. Do not commit actual secrets or customer data.

Three roles are distinct:
- Evaluator: exact unauthenticated-by-design eval endpoints only when
  ENABLE_EVAL_API=true; tester supplies their own dedicated TMS key to start.
  The unguessable conversation UUID addresses subsequent evaluation turns.
  /eval-playground lets an evaluator with their own key open an actual customer
  conversation or create a synthetic NDR; no operator token needed.
- Operator: /ops with OPS_ACCESS_TOKEN; tenant selected by TMS_API_KEY.
- Sandbox demonstrator: /demo with separate DEMO_ACCESS_TOKEN; uses configured
  tenant. Customer chat links are signed and expire after 24 hours.

## Free-only recommended path: Railway

Official docs checked 26 Dec 2026:
- https://docs.railway.com/pricing/free-plan
- https://docs.railway.com/builds/dockerfiles
- https://docs.railway.com/volumes
- https://docs.railway.com/networking/public-networking
- https://docs.railway.com/config-as-code

Railway's current free plan includes a monthly $5 resource allowance and one
0.5 GB persistent volume, and sleeps idle services. A new account may begin on
a time-limited trial. Usage and plan limits can change. If allowance is exhausted,
the app stops until the next cycle; there is no guarantee of uninterrupted
availability through Jan 31. Monitor usage, don't enable paid upgrades without
approval. Render's free tier has ephemeral local storage and is not suitable
for this SQLite journal without a separate database architecture. A provisioned
always-free VM with persistent storage is another option, but access/capacity and
uptime are not guaranteed. No external keep-alive traffic is configured.

1. Push Phase 6 to the required public GitHub repo. Confirm tests and Docker CI pass.
2. In https://railway.com/ create a project from your existing GitHub repository.
   Authorize repo access if needed; root Dockerfile is auto-detected.
3. Add a persistent volume to the service using the canvas Add Volume action.
   Mount path: **/data**. Do not remove the volume during redeployment.
4. Configure service variables (NOT in Git):
   
   ```dotenv
   STATE_DIR=/data
   REQUIRE_PERSISTENT_STATE=true
   ENABLE_EVAL_API=true
   ENABLE_CHAT_DEMO=true
   ENABLE_OPS_CONSOLE=true
   ENABLE_BACKGROUND_WORKER=true
   WORKER_TMS_POLL_ENABLED=false
   WORKER_INTERVAL_SECONDS=60
   ENABLE_LLM_FALLBACK=false
   TMS_API_KEY=YOUR_DEDICATED_SANDBOX_KEY
   DEMO_ACCESS_TOKEN=YOUR_RANDOM_DEMO_TOKEN
   OPS_ACCESS_TOKEN=YOUR_DIFFERENT_RANDOM_OPS_TOKEN
   ```
   
   Let Railway inject PORT. For optional policy file set
   BRAND_POLICIES_PATH=/app/config/brands.example.json (example brands only;
   normally leave unset for evaluator compatibility). Tokens must be independently
   generated; use PowerShell `[guid]::NewGuid().ToString("N")` twice.
   Do not set DATA_ENCRYPTION_KEY if you already have a key in the volume unless
   it matches exactly. Generated key is retained on /data.
5. In service Settings, configure health check path /healthz, timeout 120 seconds,
   one replica and On Failure restart. Dashboard configuration is preferred:
   old Railway railway.toml config-as-code is deprecated and its documented
   cutoff is Jan 1, 2027.
6. Redeploy after volume and settings are attached. Inspect logs; never paste
   secret values. If startup says volume missing, fix mount, do not turn off
   REQUIRE_PERSISTENT_STATE. In Settings → Networking → Public Networking,
   Generate Domain. Copy the actual HTTPS origin (not /chat# or /ops).
7. Visit / and /healthz. Run deployed_smoke from your local project folder
   (commands below). Test /eval-playground with your own sandbox key, and /ops
   with your operator token. Leave the service available until Jan 31 and monitor
   usage. Do not commit the secrets or send them in the public repo.

Maintenance-only mode (WORKER_TMS_POLL_ENABLED=false) performs local reminder
and pending-write recovery ticks for the configured tenant when the service is
awake, without continuous upstream intake. A sleeping free service cannot run
background tasks until it wakes. The exact evaluator start/message endpoints
handle shipment fetch and confirmed action synchronously; TMS idempotency
survives restart on the volume. For a live demo of full autonomous intake, set
WORKER_TMS_POLL_ENABLED=true, POLL_MAX_AGE_MINUTES=0 for historical seeds, and
WORKER_INTERVAL_SECONDS=60 (or local default 15). This makes outbound calls
and consumes free resources, so watch usage; switch off intake after the demo
if needed. With the flag false you can still create synthetic NDRs in /demo and
test real TMS writes. Cloud DB starts empty, not copied from the local machine.

## Local container (optional if Docker Desktop installed)

Copy .env.example to .env (keep ignored) and set the required real test variables.
Use Docker Compose:

```powershell
docker compose up --build -d
docker compose logs -f
```

Open http://127.0.0.1:8000. The named volume preserves state across `docker compose
down`/restart. Never use down -v unless deliberately deleting all local pilot state.
Docker build is checked by GitHub Actions (health/restart with same named volume).
The development executor did not have Docker installed, so local Docker runtime
verification is pending CI/host; do not claim a successful image build until
those checks actually pass.

## Deployed smoke tests (after public URL exists)

Readiness only (no TMS changes):

```powershell
.\.venv\Scripts\python.exe -m scripts.deployed_smoke "https://YOUR-ACTUAL-DOMAIN"
```

Real evaluation end-to-end, intentionally creates a fresh synthetic shipment in
your own dedicated tenant and makes one reattempt write:

```powershell
$env:TMS_API_KEY = "YOUR_DEDICATED_SANDBOX_KEY"
.\.venv\Scripts\python.exe -m scripts.deployed_smoke "https://YOUR-ACTUAL-DOMAIN" --live
```

The test asserts both exact evaluator hooks, duplicate confirmation returning no
new reply, and one actual TMS timeline event with the expected date/slot. If a
cold start delays the first request, retry readiness after the service wakes.
Then redeploy/restart and check existing operator conversations retain their
state. Do not submit until public readiness and the live smoke pass.

## Operational guardrails

Public eval hooks intentionally follow the original problem statement, not
general production authentication. Only enable them for this time-bounded pilot.
Do not use real business TMS credentials. Shared tokens are pilot-grade, not
individual RBAC. No real external WhatsApp, payment collection, refund/discount
promises, or direct manual operator TMS overrides. Rescue actions are not proof
of delivered parcels. No background service can run during host sleep or outage.
Monitor health, logs without PII, remaining allowance, TMS errors and disk size.

## Optional credential-free public demo

The /try launcher is opt-in and uses a new, isolated sandbox tenant only.
Generate a fresh key from the project root (prints the key privately):

```powershell
.\.venv\Scripts\python.exe -m scripts.tenant
```

After pushing the public-demo update, add **two** Railway service variables:

```dotenv
ENABLE_PUBLIC_DEMO=true
PUBLIC_DEMO_TMS_API_KEY=NEW_SEPARATE_SANDBOX_KEY
```

Do not reuse TMS_API_KEY. Startup rejects matching configured operator keys.
Do not change existing operator credentials, the mount or encryption key. The
landing page exposes /try only when enabled. Reviewers choose reason/language
and get a signed synthetic customer chat without entering a key. The standard
/eval-playground and exact evaluator hooks are unchanged. No arbitrary AWB is
accepted by the new launcher. Public demo state is separated from operator list
and metrics. This is a synchronous reviewer-only sandbox; automatic intake,
reminders and recovery worker are scoped to the configured operator tenant.

Public admissions are serialized, capped globally at 8 per rolling hour,
30 per rolling day and 300 for the lifetime of the application database.
A repeated request reuses its conversation; failed admissions get at most
three attempts with the same stable TMS idempotency key. Failed reservations
count toward the quota. A demo chat accepts at most 25 ordinary customer
turns, with STOP still permitted. Public demos do not invoke the optional LLM.
These are basic pilot safeguards, not comprehensive DDoS protection. If the
quota is exhausted, reviewers can use /eval-playground with their own key.
Do not wipe the database to reset quotas. Disable ENABLE_PUBLIC_DEMO if needed.
Public demo storage growth is bounded by admissions and ordinary turns, not
by a guaranteed byte limit; keep monitoring usage. No external message is sent.

After redeployment verify health reports public_demo_enabled=true; open /try,
start a synthetic chat, confirm a valid slot, and reload its existing signed
chat URL after a service restart to check persistence. Test only fictional
details. Check Railway's storage and usage metrics; initial volume usage and
SQLite WAL allocation can exceed actual database content. If investigating
via an authorized service shell, `du -h /data` and
`ls -lh /data/pilot.sqlite*` show file sizes without reading customer records.
Never wipe or delete the persistent volume merely because storage rises.
