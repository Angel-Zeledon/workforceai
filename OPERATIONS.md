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
`https://app.mlflow.es`), never from the request. Tokens and links are
never logged; a failed send logs the exception type only.

| Variable | Default | Notes |
|---|---|---|
| `PYCARET_SMTP_HOST` | unset | e.g. `smtp.hostinger.com` |
| `PYCARET_SMTP_PORT` | `587` | `465` for implicit TLS |
| `PYCARET_SMTP_SSL` | `false` | `true` = implicit TLS (SMTPS) from the first byte |
| `PYCARET_SMTP_USE_TLS` | `true` | STARTTLS upgrade (ignored when `SMTP_SSL=true`) |
| `PYCARET_SMTP_USERNAME` / `PYCARET_SMTP_PASSWORD` | unset | login is refused over an unencrypted connection to a non-loopback host |
| `PYCARET_SMTP_FROM` | the username | sender address |
| `PYCARET_SMTP_FROM_NAME` | `mlflow` | display name put in front of a bare `SMTP_FROM` |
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
CORS for this path only allows `https://mlflow.es` and `https://www.mlflow.es`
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
`https://app.mlflow.es/login?demo=1`) signs a visitor straight into a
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
  it never reaches mlflow. A second click within 30 minutes pays the same
  subscription.
- **The plan changes only from ONVO's API.** ONVO webhooks carry a static
  shared secret, not a body signature, so a delivery is only a hint of which
  subscription to re-read with the secret key. The state is applied from
  that read on the payer's return (`.../billing/onvo/confirm`), on a webhook
  and on the `system:onvo-sync` job, ordered by ONVO's `updatedAt`.
  `active` / `trialing` / `past_due` keep the paid plan; `canceled`,
  `unpaid`, `incomplete_expired` return to `free`; `incomplete` changes
  nothing.
- **Webhook.** Register `https://app.mlflow.es/api/v1/billing/onvo/webhook`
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

---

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
