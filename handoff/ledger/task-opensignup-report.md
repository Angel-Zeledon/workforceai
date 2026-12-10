# Task OPENSIGNUP report

Worktree `.worktrees/sv2-opensignup`, branch `feat/studio-v2-opensignup`, base `3614e200`, `feat/studio-v2` merged in. Not pushed. Migration `f2a6d8c4b1e9` (`user_daily_usage`), parent `e7c3b9a1d4f6`, single head.

## Security findings

All fixed on this branch except where the last table says so. "Free user" = anyone who signs up; they administer their own workspace.

| # | Severity | Finding | Fix |
|---|---|---|---|
| 1 | Critical | Webhooks (`webhooks.py`) posted to any URL with `requests`, following redirects: SSRF to Redis, the API, other containers, cloud metadata; status and error text shown back. | Egress-guarded client, no redirects, coded 422 at save, refused again at connect (DNS rebinding). |
| 2 | Critical | Alert rules (`monitoring/delivery.py`) used `urllib.urlopen` on any URL with caller-set headers (same SSRF; `file:` accepted). | Same guard, routing / metadata headers dropped. |
| 3 | Critical (if git is in the image; the prod image has none) | Git publish: URL could be `file:`, a local path or an option; `default_branch=--receive-pack=<cmd>` is command execution; `path_prefix=../..` and symlinks in the clone wrote files anywhere; the server's environment (JWT, Fernet) went to git. | https only, egress check + pinned IP, strict branch / prefix, `HEAD:refs/heads/…`, `--`, no symlinks, no hooks, minimal environment, timeout. Rows saved earlier are refused on use. Publishing now needs a writer role. |
| 4 | High | Alert e-mail: any recipient and free subject through the server's SMTP account (spam relay). | While sign-up is open, recipients must be active workspace members (at save and at send); one-line subject. Also now works with implicit TLS (465). |
| 5 | High | `plan_params` / `model_params` / `fit_kwargs` of a run reached estimator constructors unchecked: CatBoost `train_dir`, `output_borders` (file write), LightGBM `forcedsplits_filename` (file read), `machines` (network), `fit(init_model=<path>)`. Saved pipelines and schedules took the same path. `setup_params._pipeline_spec_steps` skipped step validation. | `runs/run_params.py` at the dispatch choke point: documented hyperparameters only, never file / host / callback names, no fit kwargs, no server-only setup keys. (Those libraries are not in today's prod image.) |
| 6 | High | A test card bought Pro / Team in production (ONVO test mode). | Section 1. |
| 7 | High | Memory exhaustion from small files: sparse JSON records, one far cell in an `.xlsx`, a CSV header with a million names (uploads, batch, `data_inline`). | Shape checked before pandas builds the table (`check_table_shape`), on all paths. |
| 8 | High | Alert rules without a deployment aggregated every workspace's metrics (cross-tenant leak); `deployment_id` was not checked. | Scoped to the workspace; foreign deployment is 404. |
| 9 | Medium | `n_jobs=10000` started that many processes; tune `n_iter` / `fold` unbounded. | Capped at the core count; bounded (422). |
| 10 | Medium | Disk / database fill: batch inputs and outputs, prediction logs and external ingestion were outside every quota; training was allowed with storage full; schedules every 30 s. | Batch files count as storage, storage checked before training, `max_log_bytes_per_day`, `min_schedule_seconds`. |
| 11 | Medium | One stuck training blocked the single worker for everyone. | Time limits (section 2). |
| 12 | Medium | Parquet / Excel / JSON were checked against the plan before conversion only (a 20 KB Parquet became a 400 KB CSV; 25 MB could become 1 GB). | Checked again on the stored CSV. |
| 13 | Low | Adding a member says whether an address has an account (probing). | 60 per hour per user. |
| 14 | Low | `/setup/status` told anyone how many users and workspaces exist. | Answers 0 or 1. |
| 15 | Low | The app pages could be framed. | `X-Frame-Options`, `nosniff`, `Referrer-Policy` in the web nginx. |

Functional bugs found on the way: the web nginx had no `client_max_body_size`, so **every upload over 1 MB answered 413** through the container (now 70 MB on the upload and batch routes, 8 MB elsewhere); the `/api/v1/runs/` location did not append `X-Forwarded-For`; a Google account could never set a password through "forgot password".

### security-audit.md: is everything in head?

Checked in the code: DC-1 to DC-8, AZ-1 to AZ-5, AU-1 to AU-10, LL-1 to LL-5, FL-1 to FL-6 are present (AU-6 revisited by the uniform 202; AZ-1's route sweep did not include `POST /git-repositories/{id}/publish`, closed here). The audit had **not** covered webhooks, alert delivery, git argument / path handling or run parameters: findings 1-5 and 8.

Notebooks: the backend comes only from the environment, no request can switch it; `local` starts nothing; prod now refuses to boot with sign-up open and another backend. External deployments and kits only hand out files; no server-side call.

### Not fixed (accepted or for later)

| Item | Why |
|---|---|
| Heavy analysis / plots / predictions run inside the API process without a per-user cap | bounded by 25 MB datasets; set memory / CPU limits on the api container |
| A training stuck in one native call inside the API process (tune / bag actions, setup runs) cannot be killed, only marked failed | in the worker it is (process replaced) |
| No purge of accounts that never verify | gated, hold nothing |
| Sybil accounts with different real mailboxes | per-IP, global ceiling, per-mailbox rules raise the cost only |
| A signed-in demo user is sent away from `/signup` (GuestOnly) | signs out first, or after expiry |
| ONVO going live: test `onvo_*` ids must be cleared | OPERATIONS.md |

## 1. ONVO test mode in production

`billing/payment_mode.py`. With `environment=prod` and test mode: checkout and confirm are superusers only, and only in a workspace a superuser created (`payments_open_soon`, `test_payment_workspace_not_allowed`); `sync_subscription` (confirm, webhook, sweep, cancel) answers `ignored_test_mode` for any other workspace and takes back a plan an earlier test payment gave (audited); a plan an operator set by hand is kept. A Stripe test key is gated the same way (checkout, portal, webhook). Overview gains `payments_open`, `sales_email`; the plan cards show "Payments open soon" + Contact sales (mailto), en + es. Limits are unchanged.

## 2. Abuse limits

`billing/account_limits.py`, all in `PYCARET_PLAN_LIMITS`, nothing while billing is off. Free defaults: 2 owned workspaces (created by the user; superusers unlimited; a paid workspace raises the person's limit), 10 projects per workspace, 2 runs at once and 50 per UTC day per person (tune / bag / blend count; ledger, so deleting does not refill; conditional UPDATE), 15 min per trial, 60 min of training per run, 500,000 rows, 2,000 columns, storage pooled over the owner's free workspaces, 1 h between schedule ticks, 50 MB of prediction logs per day. Paid plans have wider values. Codes are 402 (upgrade / delete) or 429 + `Retry-After`, en + es.

Time limit (`runs/time_limit.py`): a timer marks the trial failed with `failure_trial_time_limit` / `failure_run_time_limit` (title + what to do, en + es), raises in the training thread, and a dedicated worker still stuck 60 s later exits (code 75) and is restarted by compose.

## 3. Public journey

`tests/test_open_signup.py` (production-like settings): terms, uniform 202, verification enforced on every route, expired link, resend, first workspace and project, repeat sign-up, reset, export, erasure, Google account setting a password, invited person, demo visitor, aliases, throwaway domains, per-IP limit behind two hops with a forged entry, global ceiling, admin surface closed. Google sign-up, terms and linking are covered by the existing `test_google_auth.py`. Email verification is on whenever public sign-up is on (unset = follow), and prod refuses to boot without SMTP.

Sign-up policy (`signup_policy.py`, hosted only): `+tag` aliases and Gmail dots are the same mailbox (handled as taken; the owner gets the notice); built-in throwaway domains plus `PYCARET_SIGNUP_BLOCKED_EMAIL_DOMAINS` (422 `email_domain_not_allowed`).

## Production environment

Set in `/opt/mlflow-es/.env` (and pass through in `/opt/mlflow-es/compose.yml`, which is standalone):

```
PYCARET_ALLOW_PUBLIC_SIGNUP=true
# leave unset (follows sign-up): PYCARET_REQUIRE_EMAIL_VERIFICATION
PYCARET_ENVIRONMENT=prod
PYCARET_TRUST_FORWARDED_FOR=true
PYCARET_FORWARDED_FOR_HOPS=2
PYCARET_PUBLIC_BASE_URL=https://app.mlflow.es
PYCARET_SALES_EMAIL=sales@mlflow.es
PYCARET_NOTEBOOK_BACKEND=local
PYCARET_ALLOW_PRIVATE_EGRESS=false
PYCARET_EGRESS_ALLOWED_HOSTS=
PYCARET_UPLOAD_MAX_DECOMPRESSED_BYTES=268435456
PYCARET_UPLOAD_MAX_ROWS=2000000
PYCARET_UPLOAD_MAX_CELLS=50000000
# already set, must stay: SMTP_*, JWT_SECRET, SECRETS_KEY, RUNS_BACKEND=redis,
# MLFLOW_ONVO_* with MLFLOW_ONVO_MODE=test, Google, DEMO_ENABLED=true
# optional, defaults are the table above:
# PYCARET_PLAN_LIMITS={"free": {"max_runs_per_day": 50}}
# PYCARET_RATE_LIMIT_SIGNUP_IP=5  PYCARET_RATE_LIMIT_SIGNUP_GLOBAL=300
# PYCARET_SIGNUP_BLOCKED_EMAIL_DOMAINS=
```

In `/opt/mlflow-es/compose.yml` (as in `infra/docker/docker-compose.prod.yml`): worker `mem_limit: 6g`, `cpus: 2`, `pids_limit: 512`, `restart: unless-stopped`; api `mem_limit: 4g`, `cpus: 2`. All `PYCARET_*` above must reach api **and** worker (the worker applies the plan limits: it needs the ONVO variables too).

Deploy: backup, migrate (`f2a6d8c4b1e9`; the controller re-chains if FLOWSTATE adds one from `e7c3b9a1d4f6`), rebuild api + worker + **web** (nginx config), restart, check: a 5 MB upload works, sign up with a new address end to end, `/auth/config` says `email_verification_required: true`, a normal user sees "Payments open soon", `docker exec <worker> printenv PYCARET_ONVO_MODE` is `test`.

## Tests

@@TESTS@@
