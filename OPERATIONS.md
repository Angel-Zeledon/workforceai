# PyCaret Platform — operations guide

How to run, observe, back up, upgrade, and tune a real deploy.

---

## Backups

The platform is two pieces of stateful data: the **DB** (Postgres) and
the **artifact store** (the `artifacts` volume, or S3). Backing up one without the other
leaves you with metadata pointing at missing artifacts (or vice
versa) — always back up both.

### Postgres

```powershell
# Compose stack:
docker exec pycaret-postgres pg_dump -U pycaret pycaret \
  | gzip > pycaret-$(Get-Date -Format yyyyMMdd-HHmmss).sql.gz

# Kubernetes:
kubectl -n pycaret exec sts/pycaret-pycaret-postgres -- pg_dump -U pycaret pycaret \
  | gzip > pycaret-$(Get-Date -Format yyyyMMdd-HHmmss).sql.gz
```

Restore is `pg_restore` against a fresh DB. Test restores quarterly.

### Artifact store (local volume / S3)

Default compose deploys keep artifacts on the `artifacts` named volume
(`/data/artifacts`, uid 10001). Archive it while the stack runs:

```bash
docker run --rm -v pycaret-prod_artifacts:/data:ro -v "$PWD":/out alpine \
  tar czf /out/artifacts-$(date +%Y%m%d).tar.gz -C /data .
```

With the S3 override (`docker-compose.s3.yml`) use `aws s3 sync` (or `mc mirror`
for a MinIO endpoint you run yourself):

```bash
aws s3 sync s3://pycaret-artifacts ./backup/artifacts
```

Schedule via cron / a Kubernetes `CronJob`; retain at least the last 14 daily + 6 monthly.

### Coordinating the two

Take the DB dump **first**, then the object-store mirror. The DB row
might reference an artifact that hasn't synced yet — re-running the
sync the next day backfills. The reverse (mirror first → dump second)
would point the dump at artifacts that weren't captured.

---

## Upgrade runbook

1. **Read the release notes** — every PyCaret release calls out
   migrations + breaking changes in `docs/revamp/PHASE-*-NOTES.md`.
2. **Snapshot the DB + object store** before touching anything.
3. **Pull the new image** (`docker pull` / Helm `--set global.imageTag=…`).
4. **Apply migrations** before bringing the API back up:
   ```powershell
   docker exec pycaret-api pycaret-server migrate
   ```
   (Or `kubectl exec` against an api pod.) Alembic is forward-compatible
   — applying migrations against a still-running old API is safe
   *for additive changes*; for breaking schema flips (the Phase 0
   pivot is the example), the API must be down.
5. **Roll the API**. Drain the worker first (let in-flight Runs finish)
   then roll the worker.
6. **Smoke test** — `pycaret-server doctor` from one of the pods.

A bad release: roll the image back, then `migrate --revision <previous>`
to undo the schema changes (every migration has a `downgrade`).

---

## Observability

### Health endpoints

- `GET /healthz` — liveness. Returns `200` if the process is up.
- `GET /readyz` — readiness (planned). Returns `200` only once the DB
  + Redis + storage are reachable.
- `pycaret-server doctor` — CLI variant of the above; useful in
  scripts and Kubernetes `initContainers`.

### Logs

The API and worker emit structured logs to stderr. The default level
is `INFO`; set `PYCARET_DEBUG=true` to bump it to `DEBUG` for one
session. Pipe to Loki / CloudWatch / Datadog via the container
runtime's logging driver.

### Metrics

- `GET /admin/queues` — per-queue depth + 1-hour throughput.
- `GET /admin/workers` — workers currently holding a Job lock.
- `GET /deployments/{id}/metrics?metric=p95_latency_ms` — per-
  deployment time-series.

A future cut exposes the lot via Prometheus `/metrics`; for now, scrape
the admin endpoints from a custom exporter or use the platform's
built-in alert rules + Slack/email destinations.

---

## Scaling

| Resource              | When to scale                                          | How |
|-----------------------|--------------------------------------------------------|-----|
| API replicas          | p95 latency > 200ms                                    | `helm upgrade … --set api.replicaCount=N` |
| Worker (default queue)| `queued` jobs accumulating                             | bump `worker.replicaCount` |
| Worker (gpu queue)    | tune jobs taking too long                              | dedicated Helm release with `worker.queues=gpu` |
| Postgres              | CPU > 70% sustained                                    | bump instance class on managed Postgres; vertical first, replicas later |
| Redis                 | high pub/sub volume + queue depth                      | rare — single-instance Redis handles >10k events/s |
| Artifact volume / S3  | volume > 80% full                                      | grow the volume; S3 scales itself |

### Queue separation (Phase 14)

Run dedicated worker deployments per class:

- **`default`** — the catch-all. Compare / create / search jobs.
- **`cpu-heavy`** — long tuning runs that would starve the default
  pool. Set `setup_params.queue=cpu-heavy` on the experiment.
- **`gpu`** — nodes with `nvidia.com/gpu` advertised. Set
  `setup_params.queue=gpu` plus an `nvidia.com/gpu=1` resource limit
  on the worker deployment.
- **`inference`** — light, latency-sensitive predict-only jobs. Keep
  the replica count low and the CPU request high so latency stays
  predictable.

---

## Security

- **JWT secret** — 48+ bytes of randomness. Rotate annually; bump the
  refresh-token TTL to "1d" temporarily during rotation so existing
  sessions don't break.
- **Secrets-key (Fernet)** — encrypts LLM API keys + Phase 4 secrets
  + Phase 5 PATs at rest. Rotation re-encrypts every Secret row on
  startup; budget a few minutes of downtime per 100k secrets.
- **JupyterLab tokens** — generated per-session, never reused. The
  iframe URL is the only place the token surfaces; the platform never
  stores it cleartext beyond the session row.
- **Approval workflows (Phase 12)** — wire `promote_to_production`
  through approvals for any deploy that matters. Default workflows
  ship empty (single-signature self-approve) so they don't block
  solo-dev installs.

---

## Email (SMTP)

Account email (password reset, email verification, security notices,
run / drift notifications) is on when **both** `PYCARET_SMTP_HOST` and
`PYCARET_PUBLIC_BASE_URL` are set. Links in emails are built from
`PYCARET_PUBLIC_BASE_URL` (the web app's absolute URL, e.g.
`https://labs.mymlflow.com`), never from the request. Tokens and links are
never logged; a failed send logs the exception type only.

| Variable | Default | Notes |
|---|---|---|
| `PYCARET_SMTP_HOST` | unset | e.g. `smtp.hostinger.com` |
| `PYCARET_SMTP_PORT` | `587` | `465` for implicit TLS |
| `PYCARET_SMTP_SSL` | `false` | `true` = implicit TLS (SMTPS) from the first byte |
| `PYCARET_SMTP_USE_TLS` | `true` | STARTTLS upgrade (ignored when `SMTP_SSL=true`) |
| `PYCARET_SMTP_USERNAME` / `PYCARET_SMTP_PASSWORD` | unset | login is refused over an unencrypted connection to a non-loopback host |
| `PYCARET_SMTP_FROM` | the username | sender address |
| `PYCARET_SMTP_FROM_NAME` | `mymlflow` | display name put in front of a bare `SMTP_FROM` |
| `PYCARET_PUBLIC_BASE_URL` | unset | required for any account email |
| `PYCARET_SALES_EMAIL` | `sales@mlflow.es` | inbox that receives landing-page "contact sales" leads (see below) |

### Sales contact form

`POST /api/v1/public/contact` (no auth) backs the landing page's "Talk to
sales" form. Each submission is stored in `sales_leads` first (so nothing is
lost if SMTP is down), then emailed to `PYCARET_SALES_EMAIL` with
Reply-To set to the submitter, plus a short acknowledgement to the
submitter. Needs `PYCARET_SMTP_HOST` for the emails (not
`PYCARET_PUBLIC_BASE_URL`). Limits per client IP: 3 per hour
(`PYCARET_RATE_LIMIT_CONTACT_IP_HOUR`), 10 per day
(`PYCARET_RATE_LIMIT_CONTACT_IP_DAY`), and a global
`PYCARET_RATE_LIMIT_CONTACT_GLOBAL_DAY` (200). Behind the reverse proxy set
`PYCARET_TRUST_FORWARDED_FOR=true` so the limit sees the visitor, not the proxy.
CORS for this path only allows `https://mymlflow.com` and `https://www.mymlflow.com`
(`PYCARET_CONTACT_CORS_ORIGINS`). Message bodies are not logged or audited.
Unsent leads: `SELECT * FROM sales_leads WHERE notified_at IS NULL`.

The server certificate and hostname are always verified, in both modes.

Hostinger mailbox, implicit TLS (recommended):

```
PYCARET_SMTP_HOST=smtp.hostinger.com
PYCARET_SMTP_PORT=465
PYCARET_SMTP_SSL=true
PYCARET_SMTP_USERNAME=no-reply@mlflow.es
PYCARET_SMTP_PASSWORD=<mailbox password>
PYCARET_SMTP_FROM=no-reply@mlflow.es
```

STARTTLS instead: `PYCARET_SMTP_PORT=587`, `PYCARET_SMTP_SSL=false`,
`PYCARET_SMTP_USE_TLS=true`.

### Email verification

`PYCARET_REQUIRE_EMAIL_VERIFICATION` defaults to the value of
`PYCARET_ALLOW_PUBLIC_SIGNUP`. With `PYCARET_ENVIRONMENT=prod`, turning
public sign-up on therefore **requires** working SMTP (the server refuses
to boot otherwise), or an explicit `PYCARET_REQUIRE_EMAIL_VERIFICATION=false`.
Existing users are marked verified by migration `b7d2e9c4a1f8`. Links last
`PYCARET_EMAIL_VERIFICATION_TTL_HOURS` (24). Limits:
`PYCARET_RATE_LIMIT_VERIFY_EMAIL` (3 mails per address per
`PYCARET_RATE_LIMIT_VERIFY_WINDOW_SECONDS`, 3600 s, shared by sign-up and
resend) and `PYCARET_RATE_LIMIT_VERIFY_IP` (10 per IP). Before opening
sign-up, send yourself a reset email to confirm delivery and that the
links point at the right host; set SPF / DKIM for the sender domain in DNS
so the mails are not junked.

---

## Demo accounts

"Try the demo" (`POST /api/v1/auth/demo`, linked from the landing site as
`https://labs.mymlflow.com/login?demo=1`) signs a visitor straight into a
temporary account on the reserved `demo.invalid` domain, in its own
workspace seeded with the `PYCARET_DEMO_TEMPLATE` use-case template. Nothing
is trained on creation. Policy lives in `services/api/pycaret_server/demo.py`.

| Variable | Default | Notes |
|---|---|---|
| `PYCARET_DEMO_ENABLED` | `false` | master switch; `/auth/config` reports it to the web app |
| `PYCARET_DEMO_TTL_HOURS` | `24` | 1-168; after that every auth path answers 401 `demo_expired` |
| `PYCARET_DEMO_IP_WINDOW_DAYS` | `365` | one demo per client network in this window (409 `demo_already_used`) |
| `PYCARET_DEMO_MAX_PER_HOUR` | `20` | demos created per rolling hour, all clients (429 `demo_capacity`) |
| `PYCARET_RATE_LIMIT_DEMO_IP` / `_WINDOW_SECONDS` | `5` / `3600` | request limit on the route per IP (0 disables) |
| `PYCARET_DEMO_PURGE_GRACE_DAYS` | `3` | days after expiry before the account and its data are deleted |
| `PYCARET_DEMO_PURGE_INTERVAL_MINUTES` | `60` | how often the in-process purge job runs |
| `PYCARET_DEMO_MAX_UPLOAD_BYTES` | `5242880` | cap on any request body and on each uploaded dataset |
| `PYCARET_DEMO_MAX_DATASETS` | `5` | data sources per demo workspace (the seeded sample counts) |
| `PYCARET_DEMO_MAX_RUNS` | `10` | trainings (runs, tunes, ensembles) per demo |
| `PYCARET_DEMO_MAX_CONCURRENT_RUNS` | `1` | trainings at the same time |
| `PYCARET_DEMO_TEMPLATE` | `churn-prediction` | use-case template id seeded into the workspace |

- **Client IP.** The one-per-network rule uses the same address as the
  rate limiter: the socket peer, or the `PYCARET_FORWARDED_FOR_HOPS`-th
  `X-Forwarded-For` entry from the right when `PYCARET_TRUST_FORWARDED_FOR`
  is on (prod: `true` / `2`, Caddy then the web nginx). IPv6 counts per /64.
  Without trust behind a proxy every visitor shares one address and only
  the first ever gets a demo, so set both before enabling.
- **Privacy.** Only `HMAC-SHA256(PYCARET_JWT_SECRET, ip)` is stored, in
  `demo_grants`, with no link to the account; rotating the JWT secret
  forgets every grant. Grants older than the window are deleted by the purge.
- **Restrictions** (403 `demo_restricted`): API keys, connections, data
  source URLs, secrets, Git, LLM features, webhooks, alert rules, email
  notification settings, invites, schedules, retrain / drift settings,
  external deployments, notebook sessions, billing, a second workspace, and
  deployments in `public` / `api-key` mode. No mail is ever sent to a
  `.invalid` address.
- **Purge.** `system:demo-purge` runs in every API process (idempotent). It
  deletes the workspaces the demo created (stored files included; bundled
  samples are never touched), then the user. A demo that left rows in a
  workspace it did not create is deactivated and anonymised instead.

## Payments with ONVO Pay

ONVO Pay (onvopay.com) sells the hosted workspace plans (`pro`, `team`) as
monthly subscriptions, next to Stripe or on its own. It is **off** until the
variables below are set; with neither Stripe nor ONVO configured every
workspace stays on the unlimited `self_hosted` plan. The $20,000 platform
license is a sales-led contract, not sold online (the Usage & plan page says
so); ONVO only sells what the plan model has: `pro` and `team`.

| Variable (`PYCARET_` or `MLFLOW_`) | Default | Notes |
|---|---|---|
| `ONVO_MODE` | `test` | `test` or `live`; both keys must carry that prefix |
| `ONVO_SECRET_KEY` | unset | `onvo_test_secret_key_...`; server only, never returned or logged |
| `ONVO_PUBLISHABLE_KEY` | unset | `onvo_test_publishable_key_...`; sent to the browser for ONVO's frame |
| `ONVO_WEBHOOK_SECRET` | unset | the secret ONVO shows for the webhook (sent as `X-Webhook-Secret`) |
| `ONVO_PRICE_ID_PRO` / `_TEAM` | unset | recurring monthly ONVO price ids; a plan without one is not offered |
| `ONVO_SYNC_INTERVAL_MINUTES` | `60` | how often live ONVO subscriptions are re-read |
| `PLAN_PRICE_LABEL_PRO` / `_TEAM` | placeholder | the price text the plan cards show; keep it equal to the ONVO price |

Prices are configured **at ONVO** (create a product and a recurring monthly
price per plan in ONVO's dashboard, copy the price ids above). The server
never invents an amount: receipts show the amount and currency ONVO reports.

How it works:

- **Checkout.** An owner / admin clicks Upgrade; the API creates the ONVO
  customer (once) and an `incomplete` subscription with the workspace id in
  its metadata, and the web app opens ONVO's own payment iframe
  (`https://sdk.onvopay.com/sdk.js`). The card is typed into ONVO's frame;
  it never reaches mymlflow. A second click within 30 minutes pays the same
  subscription.
- **The plan changes only from ONVO's API.** ONVO webhooks carry a static
  shared secret, not a body signature, so a delivery is only a hint of which
  subscription to re-read with the secret key. The state is applied from
  that read on the payer's return (`.../billing/onvo/confirm`), on a webhook
  and on the `system:onvo-sync` job, ordered by ONVO's `updatedAt`.
  `active` / `trialing` / `past_due` keep the paid plan; `canceled`,
  `unpaid`, `incomplete_expired` return to `free`; `incomplete` changes
  nothing.
- **Webhook.** Register `https://labs.mymlflow.com/api/v1/billing/onvo/webhook`
  in ONVO with the events `subscription.renewal.succeeded`,
  `subscription.renewal.failed`, `payment-intent.succeeded` and
  `payment-intent.failed`. Wrong or missing `X-Webhook-Secret` answers 401;
  without `ONVO_WEBHOOK_SECRET` the route answers 503 and the sync job alone
  applies renewals. Redeliveries are recorded once in `billing_events`.
- **Payments and email.** Each paid period is one `billing_payments` row
  (unique per subscription and period end), listed to owners / admins under
  Settings > Usage & plan, and emailed once to the workspace owners and
  admins when SMTP is configured. Plan changes and payments write `SYSTEM`
  audit-log rows (`billing.plan_changed`, `billing.payment_received`).
- **Cancel.** ONVO has no customer portal: owners / admins cancel at period
  end (or undo it) from Usage & plan. Never an immediate cancellation; a
  subscription cancelled from ONVO's dashboard returns the workspace to
  `free` on the next read.
- **CSP.** The web app sends no Content-Security-Policy today. If one is
  added, allow `script-src https://sdk.onvopay.com` and
  `frame-src https://sdk.onvopay.com`.

Turning it on (test mode first): set `MLFLOW_ONVO_MODE=test`,
`MLFLOW_ONVO_SECRET_KEY`, `MLFLOW_ONVO_PUBLISHABLE_KEY`,
`MLFLOW_ONVO_WEBHOOK_SECRET`, `MLFLOW_ONVO_PRICE_ID_PRO` (and `_TEAM`),
`MLFLOW_PLAN_PRICE_LABEL_PRO` (and `_TEAM`), run `pycaret-server migrate`
(revision `d4e8a2c6f1b3`), restart the API, pay with an ONVO test card and
check the payment under Usage & plan. Switch to live keys and
`MLFLOW_ONVO_MODE=live` only after that.

**Test mode on a production server.** While `ENVIRONMENT=prod` and
`ONVO_MODE=test`, a test card must not buy a plan: only superusers can open
or confirm a checkout, and only in a workspace a superuser created. Everyone
else sees the plans with "Payments open soon" and a Contact sales link
(`PYCARET_SALES_EMAIL`). The checkout, confirm, webhook and sync paths all
enforce it; a plan an earlier test payment gave another workspace goes back
to `free` at the next sync (a plan set by the operator is kept). The same
holds for a Stripe `sk_test_` / `rk_test_` key. Limits apply as usual. Going
live: set live keys and `ONVO_MODE=live`, and clear the `onvo_*` columns of
workspaces that used test mode (test customers do not exist in live mode).

---

## Opening public sign-up

Checklist before `PYCARET_ALLOW_PUBLIC_SIGNUP=true` on a hosted server:

1. Account email works (send yourself a password reset). Verification is
   then on by default; leave `PYCARET_REQUIRE_EMAIL_VERIFICATION` unset.
2. `PYCARET_TRUST_FORWARDED_FOR=true` and the right
   `PYCARET_FORWARDED_FOR_HOPS` (2 behind caddy + the web container), or
   every visitor shares one rate-limit bucket.
3. `PYCARET_NOTEBOOK_BACKEND` is `local` (prod refuses to boot otherwise
   while sign-up is open) and `PYCARET_ALLOW_PRIVATE_EGRESS` is off.
4. Billing is on (plan limits are only enforced then).
5. The api and worker containers have memory and CPU limits and
   `restart: unless-stopped`: a training that ignores its time limit inside
   one native call is stopped by replacing the worker process (exit code 75).
   Defaults in `infra/docker/docker-compose.prod.yml`: `api` has
   `mem_limit: ${PYCARET_API_MEMORY:-4g}` and `cpus: ${PYCARET_API_CPUS:-2.0}`;
   `worker` has `${PYCARET_WORKER_MEMORY:-6g}` and `${PYCARET_WORKER_CPUS:-2}`.
   Image ingest runs in the api container, so its global concurrency
   (`images_ingest_global`, env `PYCARET_IMAGES_INGEST_GLOBAL`) defaults to 2
   (was 3) to keep a burst of ingests inside the api memory limit on a shared host.

Limits of the hosted plans (`PYCARET_PLAN_LIMITS` overrides any of them, key
by key; nothing applies while billing is off, superusers are not limited per
user):

| Key | Free | What happens |
|---|---|---|
| `max_owned_workspaces` | 2 | 402 `workspace_limit_reached`; only workspaces the user created count |
| `max_projects` | 10 | per workspace, 402 `project_limit_reached` |
| `max_concurrent_runs_per_user` | 2 | across workspaces, 429 `concurrent_run_limit_reached` |
| `max_runs_per_day` | 50 | per user and UTC day (runs, tune, bag, blend), 429 `daily_run_limit_reached` |
| `max_trial_seconds` | 900 | the trial fails with `failure_trial_time_limit` |
| `max_run_seconds` | 3600 | training time of all trials of a run; the rest fail with `failure_run_time_limit` |
| `max_storage_bytes` | 1 GB | pooled over all free workspaces of the owner; batch files count |
| `max_dataset_bytes` | 25 MB | also after converting Excel / Parquet / JSON to CSV, and for batch files |
| `max_dataset_rows` / `max_dataset_columns` | 500,000 / 2,000 | 402 on every upload format |
| `max_log_bytes_per_day` | 50 MB | prediction logs: ingestion answers 429 `daily_log_limit_reached`, served predictions stop being logged |
| `min_schedule_seconds` | 3600 | 402 `schedule_too_frequent` |

Server-wide shape limits (any install): `PYCARET_UPLOAD_MAX_COLUMNS`
(20,000), `PYCARET_UPLOAD_MAX_CELLS` (200,000,000; a tenth of it for Excel
and JSON), next to the existing `PYCARET_UPLOAD_MAX_ROWS`. Hosted only:
`PYCARET_INLINE_DATA_MAX_CELLS` (200,000).

Sign-up itself (hosted): one account per mailbox (`+tag` aliases and Gmail
dots are the same mailbox), a built-in list of throwaway mail domains plus
`PYCARET_SIGNUP_BLOCKED_EMAIL_DOMAINS`, `PYCARET_RATE_LIMIT_SIGNUP_IP` (5 per
hour), `PYCARET_RATE_LIMIT_SIGNUP_GLOBAL` (300 per hour, all clients) and
`PYCARET_RATE_LIMIT_MEMBER_ADD_USER` (60 per hour).

Outbound calls a user configures (webhooks, alert rules, connectors, LLM
base URL, git) go through the egress policy: public addresses only. A
self-hosted server that notifies internal hosts needs
`PYCARET_ALLOW_PRIVATE_EGRESS=true` or `PYCARET_EGRESS_ALLOWED_HOSTS`. Git
publishing accepts `https://` remotes only. While sign-up is open, email
alerts go to workspace members only.

---

## Academy (learning.mymlflow.com courses)

Learner accounts, course progress, exams and certificates for the learning
site live under `/api/v1/academy` (design:
`docs/superpowers/specs/2026-11-22-academy-design.md`). Learners are not app
users and get no access to the app.

| Variable | Default | Meaning |
|---|---|---|
| `PYCARET_ACADEMY_ENABLED` | `true` | `false` answers 404 on every academy route |
| `PYCARET_ACADEMY_SITE_URL` | `https://learning.mymlflow.com` | base of the verify link in the certificate mail and PDF |
| `PYCARET_ACADEMY_CORS_ORIGINS` | `["https://learning.mymlflow.com"]` | browsers allowed to call `/api/v1/academy/*` (add `http://localhost:3022` for local dev) |
| `PYCARET_ACADEMY_CODE_TTL_MINUTES` / `_CODE_MAX_ATTEMPTS` | `10` / `5` | lifetime of the emailed 6-digit code and wrong guesses before it dies |
| `PYCARET_ACADEMY_SESSION_TTL_DAYS` | `14` | learner session lifetime |
| `PYCARET_RATE_LIMIT_ACADEMY_AUTH_IP` / `_VERIFY_IP` / `_VERIFY_EMAIL` | `10` / `20` / `20` | per hour (`PYCARET_RATE_LIMIT_ACADEMY_AUTH_WINDOW_SECONDS`) |
| `PYCARET_RATE_LIMIT_ACADEMY_MAIL_EMAIL` | `3` | code mails per address per 15 minutes (`PYCARET_RATE_LIMIT_ACADEMY_MAIL_EMAIL_WINDOW_SECONDS`, 900) |
| `PYCARET_RATE_LIMIT_ACADEMY_MAIL_GLOBAL` | `300` | code mails per hour across all addresses and IPs (ceiling) |
| `PYCARET_RATE_LIMIT_ACADEMY_PUBLIC_IP` | `60` | certificate lookups per minute per IP |
| `PYCARET_RATE_LIMIT_ACADEMY_WRITE` | `600` | progress / exam writes per hour per learner |

Email codes, starting an exam and the certificate mail need SMTP (503 `email_unavailable` without `PYCARET_SMTP_HOST`).
Behind the proxy keep `PYCARET_TRUST_FORWARDED_FOR=true` so the per-IP limits
see the client address. Deploy: run migrations (`d5a8e3c1f7b2`, then `e7c3b9a1d4f6`), then rebuild
the `learn` image (it calls `https://labs.mymlflow.com/api/v1/academy` unless
`NEXT_PUBLIC_ACADEMY_API` is set at build time). The learn image's nginx config
(`infra/docker/nginx.site.conf`) serves one static page for every certificate ID
(`/training/certificate/<ID>`, `/capacitacion/certificado/<ID>`), so rebuild it
with the image.

To revoke a certificate (it then verifies as "revoked"):

```sql
UPDATE academy_certificates SET revoked_at = now() WHERE code = 'MLF-XXXX-XXXX-XXXX';
```

## Google sign-in

"Continue with Google" on the sign-in and sign-up pages (OAuth 2.0 authorization
code + PKCE over OpenID Connect). It is off, and the button hidden, until all of
these are set: `MLFLOW_GOOGLE_CLIENT_ID`, `MLFLOW_GOOGLE_CLIENT_SECRET` (the
`PYCARET_GOOGLE_CLIENT_ID` / `PYCARET_GOOGLE_CLIENT_SECRET` names work too) and
`PYCARET_PUBLIC_BASE_URL`. `GET /api/v1/auth/config` reports `google_enabled`.

### Create the OAuth client (Google Cloud Console)

1. Open <https://console.cloud.google.com/>, create or pick a project.
2. **Google Auth Platform -> Branding** (APIs & Services -> OAuth consent
   screen): user type **External**; app name `mymlflow`; support email; logo
   optional; **Authorized domain** `mymlflow.com`; links to the home page, privacy
   policy and terms. **Data access**: scopes `openid`, `email`, `profile` (all
   non-sensitive, no Google review). **Audience -> Publish app** ("In
   production"); while in "Testing" only listed test users can sign in.
3. **Clients -> Create client** (Credentials -> Create credentials -> OAuth
   client ID), type **Web application**:
   - Authorized JavaScript origins: `https://labs.mymlflow.com`
   - Authorized redirect URIs: `https://labs.mymlflow.com/api/v1/auth/google/callback`
4. Copy the client ID and the client secret.

The redirect URI is always `<PYCARET_PUBLIC_BASE_URL>/api/v1/auth/google/callback`
(never taken from request headers) and must match Google's console **byte for
byte** (https, no trailing slash). Behind the Caddy ingress `/api/*` already
reaches the API on the app host, so nothing else needs routing.

### Turn it on

In `/opt/mlflow-es/.env`:

```
MLFLOW_GOOGLE_CLIENT_ID=<client id>.apps.googleusercontent.com
MLFLOW_GOOGLE_CLIENT_SECRET=<client secret>
```

(`PYCARET_PUBLIC_BASE_URL` is already `https://${PYCARET_APP_DOMAIN}` in the
prod compose file.) Then deploy (the release adds migration `d5b8a3c7e2f4`, the `user_identities`
table) and open `/login` in a private window. Keep the secret out of git and
screenshots; rotate it in the console if it leaks.

### How it behaves

- **State, nonce, PKCE.** `GET /auth/google/start` keeps a random state, nonce
  and PKCE verifier in a signed 10-minute HttpOnly cookie (bound to the browser
  that started the flow). The callback needs that cookie and a matching `state`.
  The `id_token` is checked for signature (Google's JWKS, cached 1 h, refetched
  once on an unknown key), issuer, audience, expiry and nonce; `email_verified`
  must be true.
- **Existing account, same email.** Linked and signed in, only when that
  account's email is verified here. An account whose email was never verified
  is never linked (whoever registered it may not own the mailbox): the person is
  told to verify, or reset the password, and try again.
- **New email.** An account and personal workspace are created only while
  `PYCARET_ALLOW_PUBLIC_SIGNUP=true`. Otherwise the person sees "ask your
  administrator or contact sales"; nothing is created. A new account has no
  password until the person uses "Forgot password".
- **Email verification gate.** A Google-verified email counts as verified.
- **Sessions.** The browser lands on `/auth/google/callback#rt=...` (a
  refresh token in the URL fragment, never sent to a server or logged) and the
  web app redeems it once. A linked identity keeps signing in if the Google
  address changes; deleting the account unlinks it.
- **Rate limit.** Start and callback share the login per-IP limit.

Errors come back as `/login?google_error=<code>` (`signup_disabled`,
`link_unverified`, `email_unverified`, `email_missing`, `identity_conflict`,
`account_inactive`, `terms_required`, `state_invalid`, `cancelled`,
`token_invalid`, `exchange_failed`, `provider_unavailable`), shown translated
(en, es). The server log has the reason without secrets.

## Hosted MCP endpoint

`https://<app domain>/mcp` (Streamable HTTP) lets AI agents use the platform
with an API key. Off by default. The API image already contains it and the web
image already routes it, so turning it on is configuration only.

| Setting | Default | What |
|---|---|---|
| `PYCARET_MCP_ENABLED` | `false` | Serve `/mcp` (404 otherwise) |
| `PYCARET_MCP_ALLOWED_HOSTS` | empty | Extra `Host` values. The host of `PYCARET_PUBLIC_BASE_URL` is always accepted |
| `PYCARET_MCP_ALLOWED_ORIGINS` | empty | Browser `Origin`s. Agents send none, so leave it empty |
| `PYCARET_RATE_LIMIT_MCP_IP` | 240 | Requests per client IP and window |
| `PYCARET_RATE_LIMIT_MCP_KEY` | 120 | Requests per API key and window |
| `PYCARET_RATE_LIMIT_MCP_WINDOW_SECONDS` | 60 | That window |
| `PYCARET_RATE_LIMIT_MCP_FAILURES` | 20 | Rejected keys per client IP ... |
| `PYCARET_RATE_LIMIT_MCP_FAILURES_WINDOW_SECONDS` | 300 | ... in this window |
| `PYCARET_MCP_MAX_CONCURRENT_PER_KEY` | 4 | Calls in progress per key and API process |
| `PYCARET_MCP_MAX_URL_UPLOAD_BYTES` | 26214400 | Largest file `upload_dataset(url=...)` fetches |

Client IPs come from the same forwarded-for rule as the REST API
(`PYCARET_TRUST_FORWARDED_FOR`, hops = 2 behind caddy + nginx). Every REST call
a tool makes also counts against `PYCARET_RATE_LIMIT_API_KEY`. The endpoint is
stateless: several API processes or replicas need no sticky sessions.

### Smoke test

```bash
KEY=pck_...   # a throwaway key with scope read, limited to one workspace
URL=https://labs.mymlflow.com/mcp
H='-H content-type:application/json -H accept:application/json,text/event-stream'

# 1. No key: 401 with WWW-Authenticate, at once. GET: 405.
curl -sS -o /dev/null -w '%{http_code} %{time_total}s\n' $H -d '{}' $URL
curl -sS -o /dev/null -w '%{http_code}\n' $URL
# 2. initialize: "serverInfo":{"name":"mlflow-es",...}
curl -sS $H -H "Authorization: Bearer $KEY" $URL -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"1"}}}'
# 3. tools/list: 17 tools
curl -sS $H -H "Authorization: Bearer $KEY" -H 'MCP-Protocol-Version: 2025-06-18' $URL -d '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' | grep -o '"name":"[a-z_]*"' | sort
# 4. A call: only the key's workspace
curl -sS $H -H "Authorization: Bearer $KEY" -H 'MCP-Protocol-Version: 2025-06-18' $URL -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"list_workspaces","arguments":{}}}'
# 5. A foreign Origin: 403. OAuth probes: 404 (not the web app).
curl -sS -o /dev/null -w '%{http_code}\n' $H -H "Authorization: Bearer $KEY" -H 'Origin: https://evil.example' -d '{"jsonrpc":"2.0","id":4,"method":"tools/list"}' $URL
curl -sS -o /dev/null -w '%{http_code}\n' https://labs.mymlflow.com/.well-known/oauth-protected-resource
```

Revoke the key afterwards. To turn the endpoint off, unset
`PYCARET_MCP_ENABLED` and recreate the api container.

## ONNX sandbox (models from code, ONNX from compute agents)

Two features take ONNX files written by users: models logged from their own code (register, deploy, predict) and the ONNX export of a model trained on their own machine (compute agent). A file is untrusted bytes read by native code, so in production it is only ever checked and run by the separate `onnx-sandbox` service (no database, no secrets, no internet), never inside the api container.

1. Add `PYCARET_ONNX_SANDBOX_TOKEN` (`openssl rand -hex 32`) to `infra/docker/.env`, rebuild the image, and start the service: `docker compose --profile onnx-sandbox up -d onnx-sandbox`.
2. Point the api and worker at it: `PYCARET_ONNX_SANDBOX_URL=http://onnx-sandbox:8030`.
3. Switch the features on (blank = off in production): `PYCARET_TRACKING_ONNX_ENABLED=true`, `PYCARET_AGENT_ONNX_VERIFY=sandbox`.
4. `docker compose up -d api worker`.

With no sandbox URL, production keeps both features off (the in-process check runs only in `dev` / `staging`). An explicit `false` / `off` always wins. If the sandbox is down, registering a model and agent ONNX checks answer `onnx_sandbox_unavailable` / stay `unverified`; nothing else is affected.

## Troubleshooting

| Symptom                                                | Likely cause | Fix |
|--------------------------------------------------------|-----|-----|
| `pycaret-server doctor` reports DB FAIL                | wrong `PYCARET_DATABASE_URL` or DB down | check the URL in `.env` / values.yaml |
| Worker stays at 0 throughput                           | wrong queue list                  | confirm `--queues` matches the queue the dispatcher set on the Job |
| WebSocket fan-out silent in Redis mode                 | API can't reach Redis             | check `PYCARET_REDIS_URL` from inside the api pod |
| Promote endpoint 409s                                  | trial already has a Pipeline      | un-promote first, or use the registry v2 versions endpoint |
| Notebook session iframe is blank                       | `notebook_backend=local`          | switch to `docker` and restart the API; check `docker ps` for the spawned container |
| Stats procedure errors "no numeric values"             | column was a string, e.g. "1,234" | pre-clean in a Connection query or DataSource transform |

---

## What's next

- [`INSTALL.md`](INSTALL.md) — first-time setup.
- [`docs/revamp/PHASES.md`](docs/revamp/PHASES.md) — roadmap.
