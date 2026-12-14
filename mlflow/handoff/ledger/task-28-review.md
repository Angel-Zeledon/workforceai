# Task 28 review: plans, quotas and Stripe billing

**Branch:** `feat/studio-v2-t28`
**Range:** c51957b8..3973059d (5 commits)
**Reviewer checks:**
- `test_billing.py`: 24 passed, none skipped, so the webhook tests ran against the real `stripe.Webhook.construct_event`.
- `UsagePlan.test.tsx`: 5 passed.
- Ruff check and format are clean on all 21 touched Python files.
- `uv.lock` only adds the `billing` extra and `stripe 16.1.0`. Its dependencies, `requests` and `typing-extensions`, were already locked.
- The migration chain has a single head: `5b8e2f4a9c13` revises `9d47bdd659bf`, and nothing else revises either one.

## Spec Compliance

| Requirement | Status |
|---|---|
| Plans free / pro / team with limits from settings (size, count, concurrency, storage, members, GPU) | Done. `PlanLimits` and `DEFAULT_PLAN_LIMITS` hold placeholder values, merged key by key with `PYCARET_PLAN_LIMITS`. |
| Self-hosted default when the keys are unset (unlimited, no upgrade UI) | Done. `billing_enabled` needs both secrets. Every check returns before touching the DB. The UI shows "Self-hosted — no limits" with no buttons. Tested. |
| Enforcement at upload / registration | Done for CSV, Excel and Parquet (size, count, storage), and for connector registration, from-connection and samples (count). |
| Enforcement at dispatch | Done in `dispatch_run`, which covers the API, scheduler, retraining, pipeline-spec and worker retrain paths. It is also done for tune, ensemble and blend/stack. GPU is checked. See I-3 for the gap. |
| Enforcement at invites | Workspace invite: `current + 1 > max`, which is correct (no off-by-one). Project grant: refused only while the workspace is over its cap. This is correct, because grants only go to existing members. |
| Structured 402 `{code: "plan_limit", limit, current, max, plan}` | Done, plus `message`. The web side parses it consistently. |
| Stripe behind the optional `billing` extra, ADR at top, relock touching only stripe | Done |
| Checkout, Portal, signed webhook, idempotency, plan from Price id only | Done, but with the event-ordering gap described in I-1 |
| Only owners / admins manage billing | Done. `BILLING_ROLES = {owner, admin}` or superuser, which deliberately excludes `project_admin`. |
| Secrets never logged or returned | Done. Both are `SecretStr`, the key is passed per call as `api_key=`, and the webhook path is skipped by the audit log. A test asserts neither secret reaches the logs. |
| No real prices hard-coded | Done. Labels default to "Price set by operator". |
| Usage & plan page (PageHeader, real meters, lucide, dark, 375px, English) | Done |
| Tests with webhook fixtures | Done. Covers bad, stale and tampered signatures, idempotency, downgrade, untrusted metadata and an unknown customer. |
| ADR / release notes append-only | Done. Pure additions, with no `-` lines in `docs/`. |

## Strengths

- **The signature check is done properly.**
  - It runs on the raw `await request.body()` bytes through `stripe.Webhook.construct_event`, with the SDK's default 300 s tolerance.
  - The event is then parsed from the same verified bytes, so the code does not depend on the SDK's object model.
  - A missing header, a wrong secret, a stale timestamp and a tampered body are all tested with real HMAC signing.
- **The plan comes only from the subscription's Price id**, mapped server-side through `stripe_price_id_*`.
  - Metadata plan names are ignored, and a test proves it.
  - When several prices are on one subscription, the highest tier wins.
  - An unknown price leaves the plan unchanged.
- **Idempotency is correct under concurrency.**
  - A unique `event_id` is combined with an existence pre-check and an `IntegrityError` rollback, so a racing duplicate delivery has its changes rolled back.
  - It returns 2xx only after commit. Other DB errors return 500, so Stripe retries.
- **Each workspace gets its own customer.**
  - The customer is created server-side before checkout, and `stripe_customer_id` is unique.
  - A checkout whose customer does not match is logged and ignored.
  - Success and cancel URLs are built from `public_base_url` and `ws.id` only, so there is no open redirect.
- **Self-hosted installs are untouched.**
  - Every check short-circuits on `billing_enabled` before any query.
  - The migration is additive, and its `server_default='free'` only matters if billing is turned on later.
  - The prod guard refuses a half-configured Stripe setup.
- **`_trial_demand` mirrors the real decomposition**: compare plus baseline, the search grid, and the explicit-queue GPU override. The quota is checked before any Run row is committed.
- **The T27 backfill test change is legitimate.**
  - At revision `9d47bdd659bf` the `workspaces` table has no plan columns, so ORM inserts break.
  - The raw SQL insert seeds the same row, and all assertions are unchanged.
  - It does not weaken the test. It is still fragile, because `User`, `Project` and `WorkspaceMember` are still seeded through the ORM, but that is acceptable.
- **The web side is solid.**
  - `planLimitFromError` is strict: it needs a 402, `code === 'plan_limit'` and a string message.
  - Meters use `role="meter"` with real values, and "No limit" is shown with the Infinity icon.
  - Upgrade and Manage buttons are gated by the server-side `can_manage` and `has_subscription`.

## Issues

### Critical

None.

### Important

**I-1. The webhook applies subscription events regardless of order or which subscription they belong to.** (`services/api/pycaret_server/billing/webhook.py:88-108`)

- **Why:**
  - Stripe does not guarantee delivery order. Each event's `data.object` is a snapshot from when the event was created. Retries after an outage can arrive hours late.
  - Scenario A: the customer cancels, and `customer.subscription.deleted` is applied, so the workspace drops to `free` and the subscription id is cleared. A delayed `customer.subscription.updated` from earlier, with status `active`, then arrives. The workspace is restored to `pro` and the dead subscription id is written back. The workspace gets the paid plan without paying.
  - Scenario B: a late `updated` event for an old, cancelled subscription A arrives after the customer has subscribed to B. `_on_subscription` sets the plan to `free` and overwrites `stripe_subscription_id` with A, so a paying customer is downgraded. Only the `deleted` branch checks that the subscription id matches; the created/updated branch does not.
- **Fix (any one of these):**
  - (a) Re-fetch the subscription with `stripe.Subscription.retrieve(sub_id, api_key=…)` and apply its current state, as Stripe recommends.
  - (b) Store the `created` timestamp of the last applied subscription event on the workspace, and ignore older events.
  - (c) At minimum, ignore created/updated events whose `sub.id` differs from `ws.stripe_subscription_id` while the workspace already has a different subscription id, and ignore any event for a subscription id that has already been deleted.
- **Tests:** add one for "deleted then a stale updated arrives" and one for "an event for a foreign subscription id".

**I-2. Trials stuck in `queued` or `running` count against the concurrency cap forever.** (`services/api/pycaret_server/billing/plans.py:47-48, 181-192`)

- **Why:**
  - In `inprocess` mode, a server restart or deploy, or a crashed worker, leaves Trial rows `queued`/`running` with nothing to execute them.
  - No reaper or startup recovery exists: the `app.py` lifespan has none.
  - `POST /runs/{id}/cancel` only signals an in-memory event and never updates the Trial rows.
  - On the free placeholder of 25, one stranded compare (about 20 trials) blocks every later compare for that workspace permanently, and the user cannot fix it. The report notes this concern, but it is a real lockout on a hosted deploy, not a cosmetic issue.
- **Fix (any one of these):**
  - Bound the count by age: `Trial.created_at > now - settings.plan_active_trial_max_age` (configurable, for example 24 h).
  - Count only trials whose Job is still live.
  - Mark orphaned `queued`/`running` trials as failed at startup in `inprocess` mode.
- **Tests:** add a test that an old stranded trial does not block dispatch.

**I-3. Tune, bag and boost actions are checked but never occupy a slot while they run.** (`services/api/pycaret_server/api/runs.py:1191-1201, 1231, 1268`)

- **Why:**
  - `submit_trial_action` runs on the in-process executor. The follow-on Trial row is only written afterwards with `status="succeeded"`, so nothing `queued` or `running` exists in the meantime (see `runs/orchestrator.py:570-617`).
  - Any number of concurrent tune or ensemble actions each see `active + 1 <= cap` and pass. The concurrency cap can therefore be bypassed with repeated tune clicks.
  - Ensembles (`runs/ensembles.py`) do insert a queued Trial and are counted correctly.
  - `test_trial_actions_and_ensembles_are_counted` calls only the helper and never these routes, so its name overstates its coverage.
- **Fix:**
  - Either insert a placeholder `queued` Trial (or a counted marker) for the action, or explicitly document that actions are capped only by the executor pool.
  - Either way, rename the test or add a route-level test.

**I-4. A race in creating the Stripe customer can orphan a paid subscription.** (`services/api/pycaret_server/api/billing.py:238-242`)

- **Why:**
  - Two concurrent checkout calls (two admins, two tabs, or a retried request) both see `stripe_customer_id is None` and both call `Customer.create`. The last write wins on the row.
  - A checkout session created with the losing customer id produces subscription events that match no workspace, so they are recorded as processed and dropped. Its `checkout.session.completed` hits the mismatch branch and is ignored.
  - The customer pays and gets nothing.
- **Fix:** pass `idempotency_key=f"pycaret-ws-customer-{workspace_id}"` to `stripe.Customer.create` in `stripe_gateway.py:48`. Stripe then returns the same customer for both calls. Optionally, also lock the row with `with_for_update()`.

### Minor

- **M-1. The unauthenticated webhook reads an unbounded body before verifying it** (`api/billing.py:277`). Only an attacker with billing enabled can exploit it, but it is a cheap DoS on memory. Reject a `Content-Length` over about 1 MB and cap the streamed read, like `ingest_limit.py` does for monitor ingest.
- **M-2. `checkout.session.completed` binds a customer to any workspace that has none** (`billing/webhook.py:78-82`).
  - The server always creates the customer before checkout, so this branch only fires for sessions the server did not create.
  - Stripe Payment Links and pricing tables let the buyer set `client_reference_id` in the URL. If the operator ever uses them on the same account, a buyer can attach their customer to someone else's workspace.
  - Only accept the event when `ws.stripe_customer_id == customer`. Never bind a fresh one from the webhook.
- **M-3. Unrelated integrity errors are swallowed as "duplicate"** (`billing/webhook.py:126-131`).
  - Setting a `stripe_customer_id` that is already used by another workspace raises `IntegrityError` on the unique index. The webhook then answers `200 {"duplicate": true}`, and the event is not recorded.
  - Re-query `billing_events` after the rollback. Re-raise (giving a 500) or log a warning if the event id is not there.
- **M-4. The webhook is `async def` but does sync SQLAlchemy work on the event loop** (`api/billing.py:269-287`). Wrap `apply_event` in `await run_in_threadpool(...)`.
- **M-5. Dataset size is only checked after the whole file has been staged to disk** (`api/data_sources.py:249, 319, 385`). This is disk, not memory, so it is acceptable. It would be cheaper to pass `max_bytes=min(_MAX_UPLOAD_BYTES, plan cap)` to `_stream_upload_to_disk`, while keeping the 402 shape, or to pre-check `Content-Length`.
- **M-6. `data_inline` runs bypass the dataset size and storage limits.** The rows are persisted in `Run.snapshot`, and `RunCreate.data_inline` has no cap. This predates T28, but it should at least be documented or capped by `max_dataset_bytes`.
- **M-7. Count checks are not atomic and the races are undocumented.** Two concurrent uploads, invites or dispatches can each pass at `max - 1`. This is acceptable for quotas, but say so in the ADR or the `plans.py` docstring.
- **M-8. Checkout can be started twice before the webhook lands** (`api/billing.py:230`). The guard only checks `stripe_subscription_id`, which only the webhook sets, so two tabs can produce two subscriptions and a double charge. Optionally, list the customer's active or incomplete subscriptions before creating a session.
- **M-9. The storage cap only blocks uploads, never training.** Artifacts can therefore grow without bound, while an upload can be refused because of artifacts. Document this, or apply the storage check at dispatch too. It is a product decision.
- **M-10. Test gaps.** There are no route-level tests for:
  - from-connection, register-connector or sample-data count refusals;
  - scheduler or pipeline-spec dispatch refusals;
  - `search` demand;
  - the concurrent-duplicate `IntegrityError` path;
  - the `past_due` keeps-plan path.
- **M-11. The success banner claims too much** (`apps/web/src/pages/UsagePlan.tsx:230`). It says "Payment received." based only on the client-controlled `?checkout=success` query string. Use "Checkout complete. Your plan changes as soon as Stripe confirms the subscription."
- **M-12. Some screens show only the plain limit message**, without the upgrade link. These are the project-grant, connector-registration, sample-data, tune/ensemble and blend/stack screens. `errorMessage` does extract `detail.message`, so this is cosmetic.
- **M-13. The prod guard and `billing_enabled` disagree on whitespace-only secrets** (`config.py`). The guard tests `bool(SecretStr)`, while `billing_enabled` also strips. A whitespace-only secret passes the guard but leaves billing off. This is trivial.

## Assessment

**Needs fixes**

The security core is sound: raw-body signature verification, a server-side price-to-plan mapping, idempotent storage, role gating, no secret leakage, and a self-hosted no-op. What is missing is robustness around money and lockouts:
- Out-of-order or foreign-subscription events can grant or revoke paid plans incorrectly.
- Stranded trials can permanently lock a capped workspace out of training.
- Tune and ensemble actions bypass the concurrency cap.
- A customer-creation race can drop a paid subscription.

All four fixes are small.

## Must-fix list

1. **I-1:** make subscription event handling order-safe and subscription-id-safe (re-fetch from Stripe, or check the event `created` timestamp, or match the subscription id), and add tests.
2. **I-2:** stop stranded `queued`/`running` trials from counting forever (age bound, live-job check or startup sweep), and add a test.
3. **I-3:** count in-flight tune/bag/boost actions toward the concurrency cap, or document the exemption, and fix the misleading test name.
4. **I-4:** add `idempotency_key` to `stripe.Customer.create`, keyed by workspace id.
5. **M-1 (cheap hardening, recommended alongside the above):** cap the webhook request body size.
