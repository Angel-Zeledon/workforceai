# Task 28 report: Plans, quotas and billing

**Worktree / branch:** `.worktrees/sv2-t28` on `feat/studio-v2-t28`, base `c51957b8`.

## Commits

| SHA | Summary |
|---|---|
| `c9d25fde` | build(api): optional `billing` extra (`stripe>=11`, locked 16.1.0). The relock only adds `stripe`; its dependencies were already locked |
| `4fda3226` | feat(api): plans, quotas, enforcement, billing routes, webhook, migration, tests, `.env.example` |
| `30e4e48e` | feat(web): Usage & plan page, limit-reached notices, nav entry |
| `f155f36f` | docs(revamp): ADR at the top of DECISIONS.md and one release-notes line (append-only) |
| `3973059d` | test(api): the T27 backfill test seeds its workspace with raw SQL. It seeds data at an old revision through the ORM, and the new plan columns broke that |

## What was built

### Backend (`services/api`)

- **Settings (`config.py`)**
  - `stripe_secret_key` and `stripe_webhook_secret` are both `SecretStr`.
  - `stripe_price_id_pro` and `stripe_price_id_team` hold the Stripe Price ids.
  - `plan_price_label_pro` and `plan_price_label_team` are placeholder display labels. No prices are hard-coded.
  - `plan_limits` is merged key by key over `DEFAULT_PLAN_LIMITS`, which holds placeholder quotas for free, pro and team.
  - `billing_enabled` is true only when both Stripe secrets are set.
  - With `environment=prod`, the server refuses to start if only one of the two Stripe secrets is set.
- **Model and migration `5b8e2f4a9c13`** (chained after `9d47bdd659bf`)
  - New columns on `workspaces`: `plan` (default `free`), `plan_status`, `plan_updated_at`, `stripe_customer_id` (unique) and `stripe_subscription_id`.
  - New table `billing_events` with a unique `event_id`.
  - Verified on SQLite: upgrade to head, downgrade one step, then upgrade again. `alembic check` reports no drift for these tables; it still shows the existing drift in other tables.
- **`billing/plans.py`**
  - Resolves the effective plan: `self_hosted` whenever billing is off.
  - Counts real usage: datasets; storage (uploaded dataset bytes plus trial artifact bytes, excluding the bundled samples); queued or running trials; members.
  - Raises `PlanLimitExceeded`, an HTTP 402 with `{code: "plan_limit", limit, current, max, plan, message}`.
- **Where limits are enforced**
  - Datasets: the CSV, Excel and Parquet uploads check size, count and storage after staging, before anything is stored. Connector registration, from-connection and samples check the count.
  - Trials: `dispatch_run` checks before any `Run` row exists. It counts the real decomposition (compare plus baseline, and the search grid) and checks GPU access. This covers the API, scheduler, retraining, pipeline-spec and worker paths. Tune, bag/boost and blend/stack each count as one trial.
  - Members: workspace invites, and project grants.
- **`api/billing.py`**
  - `GET /workspaces/{id}/billing`: any workspace member can read it.
  - `POST .../billing/checkout` and `POST .../billing/portal`: workspace `owner` or `admin`, or a superuser, only. They return 404 when billing is off.
  - `POST /billing/stripe/webhook`:
    - Verifies the signature with `stripe.Webhook.construct_event`, then works on the parsed JSON.
    - Is idempotent: processed event ids are stored in `billing_events`.
    - Takes the plan only from the subscription's Price id. Plan names in metadata are ignored.
    - Is excluded from audit-log body capture.
- **Secrets** are never returned or logged. They are passed per call as `api_key=` and never set on the `stripe` module.

### Web (`apps/web`)

- `pages/UsagePlan.tsx` at `/workspaces/:wsId/billing`, with a "Usage & plan" nav item using the `Gauge` icon.
  - Uses `PageHeader`, a current-plan card, usage meters from the API (`role="meter"`) and plan cards.
  - Lucide icons, dark-mode variants, and a single column at 375px.
  - When self-hosted it shows "Self-hosted — no limits" with no upgrade or manage buttons.
- `components/PlanLimitNotice.tsx` and `api/planLimit.ts` show "Limit reached …" with a link to the Usage & plan page. They are wired into the workspace invite, data upload and both run-submit screens.

## Tests run

- **API, `test_billing.py`:** 24 passed. These include webhook tests with payloads signed in the test: bad, stale and tampered signatures, idempotency, downgrades, and untrusted metadata.
- **API, existing files:**
  - `test_project_roles.py`: 36 passed after the backfill-test fix. Before the fix, 35 passed and the backfill test failed.
  - `test_data_sources_uploads_api.py`: 6 passed.
  - `test_config_prod.py`: 18 passed.
- **Web:** `tsc --noEmit` and eslint are clean on the touched files. vitest passed for `UsagePlan` (5), `PlanLimitNotice` (3), `WorkspaceMembers` (4), `AddDataDialog` (20), `Layout` (16) and `NewExperiment` (5).

## Concerns and judgement calls

1. **Project invites refuse only when the workspace is already over its seat cap**, for example after a downgrade. Project grants only go to existing workspace members, so they never add a seat.
2. **The concurrent-trials limit counts queued and running trials.** Trials left `queued` by a crashed worker keep counting until they are cleaned up. The free placeholder is 25, which fits one compare run of about 20 trials plus the baseline.
3. **Storage includes trained-model artifacts**, so heavy training can block new uploads on a capped plan.
4. **If billing is configured but the SDK is missing,** limits are still enforced, while checkout, portal and webhook return 503 with an install hint.
5. **Checkout return URLs** use `PYCARET_PUBLIC_BASE_URL`, falling back to the first CORS origin.
6. **Stripe is locked at 16.1.0, not 17.0.0.** 17.0.0 was uploaded the day before, so I chose a release about two weeks old.
7. **Migration not run on Postgres.** Only SQLite was exercised here; Postgres is left to CI. The full suite was not run, as instructed.

## Fix round 1

Commits: `d91fac02` merges `feat/studio-v2` (d145113a); `33a8db15` holds the fixes.

### Merge

- I resolved the conflicts in `endpoints.ts`, `DECISIONS.md` and the release notes, keeping both sides of each.
- `uv.lock` was taken from ours and relocked. Compared with `feat/studio-v2`, it only adds `stripe` 16.1.0.
- The alembic chain still has a single head, `5b8e2f4a9c13`.

### Must-fix

1. **Webhook ordering (I-1).**
   - Subscription events re-fetch the subscription with `stripe.Subscription.retrieve`, through `gateway.retrieve_subscription`, and apply its live state.
   - Events for a subscription that is not the workspace's current one are ignored.
   - Events older than `Workspace.billing_event_created` are skipped. This is a new column, added inside the unmerged migration `5b8e2f4a9c13`.
   - `checkout.session.completed` sets the current subscription. It only accepts the customer the server created, so the webhook never binds a customer (this also fixes M-2).
   - Tests cover:
     - a late "active" event after a cancel;
     - an old subscription's event while a newer one is active;
     - a stale event, skipped before any re-fetch;
     - a normal upgrade, then past_due, then cancel;
     - created-before-checkout ordering;
     - a foreign customer.
2. **Stuck trials (I-2).**
   - Queued or running Trials (and action Jobs) count toward the limit only while their `updated_at` is within `PYCARET_PLAN_ACTIVE_TRIAL_MAX_AGE_SECONDS`, default 7200.
   - Jobs are not counted for compare trials, because the in-process backend never updates their status; the count uses the Trials instead.
   - Run cancel and a new `POST /runs/{id}/trials/{id}/cancel` mark queued and running trials and their jobs `cancelled`. Workers skip trials that are already terminal.
   - The app had no startup sweep. I deliberately did not add one, because under `uvicorn --workers N` a starting worker would reap live work belonging to another worker. The age bound covers the lockout.
   - Tests: a stale trial does not count, cancelling a run frees its slots, cancelling a trial frees its slot, and a cancelled trial is never started.
3. **Actions (I-3).**
   - Tune, bag and boost reserve a `trial_action` Job, carried as `slot_job_id` on `TrialActionSpec`. `_execute_action` marks it running, then succeeded or failed.
   - The reservation is only made while billing is on.
   - The helper-only test is replaced by route-level tests of tune, bag and blend with a fake orchestrator.
4. **Customer race (I-4).**
   - Customers are created with `idempotency_key=workspace-{id}-customer`. The email is no longer sent, because the parameters must be identical for Stripe to accept a repeated idempotency key.
   - The customer id is then stored with `SELECT ... FOR UPDATE` plus `populate_existing`, and an id that is already stored wins.
   - Test: a mocked `stripe` module with a concurrent write during the create call.
5. **Body cap.** Webhook bodies over 1 MiB get a 413, checked on `Content-Length` and on the streamed read, before parsing. This is the setting `PYCARET_BILLING_WEBHOOK_MAX_BODY_BYTES`.

### Minor fixes

- **M-3:** an `IntegrityError` is reported as a duplicate only if the event row actually exists; anything else is re-raised.
- **M-4:** the webhook runs `apply_event` in the threadpool.
- **M-7:** the `plans.py` docstring now documents the non-atomic checks and that `data_inline` is not counted.
- **M-10:** added tests for search demand and the past_due path.
- **M-11:** the banner now reads "Checkout complete…".
- **M-13:** the prod guard strips whitespace before checking the secrets.
- **Not done:** M-5, M-8, M-9 and M-12.

### Tests

**API**, run one file at a time:

| File | Result |
|---|---|
| `test_billing.py` | 36 passed |
| `test_project_roles.py` | 36 passed |
| `test_data_sources_uploads_api.py` | 6 passed |
| `test_ensembles_api.py` | 8 passed |
| `test_runs.py` | 6 passed |
| `test_config_prod.py` | 18 passed |

**Migration:** on SQLite, upgrade, downgrade and upgrade again all worked. `alembic check` shows no drift in the T28 tables.

**Web:** `tsc` is clean and `UsagePlan.test.tsx` passed 5 tests.

## Fix round 2

Commit: `8e83e3ef` (base `33a8db15`).

### Must-fix: a trial cancelled during its fit was overwritten (I-N1)

- New helper `_finish_trial_if_active(session, trial_id, values) -> bool` in `runs/orchestrator.py`.
  - It writes the trial's terminal state with `update(Trial).where(id, status.notin_(TERMINAL))`, commits, refreshes the trial and returns whether the row was written.
  - `execute_trial_job` (both the success and failure paths) and the ensemble job use it.
- When the trial was already cancelled:
  - It keeps `cancelled`, with no metrics or path written.
  - Its artifact is deleted on a best-effort basis by `_discard_artifact`.
  - No `trial.succeeded` or `trial.failed` event fires, and explainability is skipped.
- The run finalise code is untouched, so the change stays scoped for the F3 merge.
- Redis worker: `_finish_job` and `_fail_job` now go through a conditional `_settle_job`.
  - A cancelled Job is never overwritten or re-queued.
  - `locked_by` is cleared either way.
- Tests are in `test_trial_cancel.py`:
  - cancel during a successful fit and during a failing fit;
  - a failure on a trial that was not cancelled is still recorded;
  - the redis job settle;
  - a viewer gets 403 on trial cancel.
- Teeth check: with the status condition removed, the two cancel-during-fit tests fail. I restored it afterwards.

### Recommendations

- **M-N1:** the T28 ADR now lists:
  - the required webhook events (`checkout.session.completed` and `customer.subscription.created`/`updated`/`deleted`);
  - the re-fetch, current-subscription and watermark rules;
  - the permissions a restricted key needs: write on Customers, Checkout Sessions and Portal sessions, and read on Subscriptions.
- **M-N6:** if `submit_trial_action` raises, the reserved `trial_action` slot is marked failed.

### Other minors

- **M-N2:** a webhook application failure is logged at error level, with the event id and error type only. A Stripe-outage test checks that the delivery fails (Stripe would retry it) and that no `BillingEvent` row or subscription id is left behind.
- **M-N3:** added a test for the streamed (chunked) 413.
- **M-N9:** the code now uses the literal 413.
- **Left open:**
  - M-N4: freshness is based on `updated_at`, not a heartbeat; this is documented.
  - M-N5: no new Job/Trial indexes.
  - M-N7: `_ensure_customer` edge cases.
  - M-N8: the earlier M-8 is still deferred.

### Tests

Run one file at a time:

| File | Result |
|---|---|
| `test_billing.py` | 38 passed |
| `test_trial_cancel.py` | 5 passed |

Ruff check and format are clean on the touched files.
