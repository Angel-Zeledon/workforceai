# Task ONVO — ONVO Pay integration (report)

Branch `feat/studio-v2-onvo` (worktree `.worktrees/sv2-onvo`), on top of `05d8a866`.
Not pushed or merged. **Not enabled in prod.**

## Commits

- `820ed4a4` feat(billing): ONVO Pay as a second payment provider (API, migration, tests)
- `c22b9933` feat(web): ONVO pay dialog, payments list and cancel switch in Usage & plan
- `1bb0eded` docs(billing): ONVO Pay operations section, env example, release note

Migration: **`d4e8a2c6f1b3`** (`20261122_1400_d4e8a2c6f1b3_onvo_billing.py`), down_revision
`c8f4d2a6e9b1`. Single head checked; upgrade, downgrade -1, upgrade verified on SQLite.

## Decision (what is sold, and how)

- mlflow's plan model has `free` / `pro` / `team` workspace plans (previously Stripe only).
  ONVO was added **as a second provider on that same model**, not as a new concept:
  monthly ONVO subscriptions for `pro` and `team`. Either provider, both, or neither can be
  configured; `Settings.billing_enabled = stripe_enabled or onvo_enabled`.
- The **$20,000 platform license stays sales-led** (no product in the plan model to sell
  online; a one-time contract of that size goes through sales). Usage & plan now says so in a
  footnote. No online one-time purchase was built.
- **Prices**: amounts live at ONVO (one recurring monthly price per plan, created in ONVO's
  dashboard); the server maps `ONVO_PRICE_ID_PRO/_TEAM` to plans and the plan cards show
  `PLAN_PRICE_LABEL_PRO/_TEAM`. Receipts show only the amount / currency ONVO reports.
- No ADR: no new dependency (`httpx` was already a core dependency of pycaret-server).

## What was built

API (`services/api/pycaret_server/`):
- `billing/onvo_api.py` — httpx client ported from StockAI (customer, incomplete subscription,
  get subscription, get price, cancelAtPeriodEnd). Never logs bodies; ids validated before
  going into URL paths.
- `billing/onvo.py` — sync logic: the plan changes only from the subscription read back from
  ONVO's API; must match the workspace's own customer and subscription and a configured price;
  ordered by ONVO `updatedAt` (older state = `stale`); `active/trialing/past_due` keep the plan,
  `incomplete` changes nothing, anything else returns to `free`. Each paid period is one
  `billing_payments` row (unique `provider_ref` = subscription + period end) => email to
  workspace owners/admins once; `SYSTEM` audit rows `billing.plan_changed` and
  `billing.payment_received`. Webhook: constant-time `X-Webhook-Secret` check (ONVO has no body
  signature — documented), event id = `onvo:<type>:<object id>` or body hash, stored in
  `billing_events` (redelivery = duplicate). Sweep job `system:onvo-sync`.
- `api/billing.py` routes: `POST /workspaces/{id}/billing/onvo/checkout|confirm|cancel`,
  `GET /workspaces/{id}/billing/payments`, `POST /billing/onvo/webhook`
  (= `https://app.mlflow.es/api/v1/billing/onvo/webhook`, as the owner registered it).
  Overview gains `providers`, `subscription_provider`, `period_end`, `cancel_at_period_end`,
  `onvo_mode`, and per-plan `providers`. Stripe routes now gate on `stripe_enabled`.
- Permissions: only workspace `owner` / `admin` (or superuser) can check out, confirm,
  cancel or list payments (403 otherwise, tested for editor/viewer/wsviewer/outsider).
- Audit middleware skips the webhook path (like Stripe's); user actions are audited by the
  middleware as usual.
- Config: prod refuses to boot with half-configured or mode-mismatched ONVO keys.

Web (`apps/web/src/`): `components/billing/OnvoPayDialog.tsx` (ONVO SDK only from
`https://sdk.onvopay.com/`, iframe in the shared `Dialog`, test-mode banner, confirm retries,
never says "done" on the widget's word), `pages/UsagePlan.tsx` (button per provider, billed
through / renews on / ends on, cancel at period end / resume, payments table, license note,
light + dark, table scrolls at 375px), en/es copy in `settings.json`.

CSP: the web nginx/Caddy send no Content-Security-Policy today, so nothing had to be allowed.
OPERATIONS.md documents `script-src`/`frame-src https://sdk.onvopay.com` for when one is added.
The landing (`apps/site`) was not changed.

## Tests

- `services/api/tests/test_billing_onvo.py` — **25 passed** (ONVO mocked at `onvo_api._request`):
  settings / prod guard / MLFLOW_ aliases, off-by-default 404s, roles, checkout without
  granting, reuse of the pending subscription, confirm applies only ONVO's state, foreign
  price / customer ignored, stale state skipped, webhook secret (missing / wrong / unset 503 /
  malformed 400), webhook idempotency (one payment, one email), renewals, past_due grace,
  cancellation to free, outage => 502 then retry applies, cancel / resume, sweep.
- `tests/test_billing.py` (Stripe, existing) — 38 passed; `tests/test_config_env_alias.py` — 9 passed.
- Web: `UsagePlan.test.tsx` 8 passed (3 new ONVO cases); `npm run typecheck` clean; eslint
  clean on touched files. `settings.i18n.test.tsx`: the Usage & plan case passes; one failure
  in its "API keys" case (`read, write, predict` untranslated) is in a page this task did not
  touch. `npm run build` not run (low memory).

## Caveats / follow-ups

- **Base branch issue:** `services/api/pycaret_server/demo.py` is swallowed by the `demo*.py`
  gitignore rule on `feat/studio-v2` (fixed by `fb8889cb` on `feat/studio-v2-endpoint`, not
  merged yet), so the API does not import on this base. For testing, that file was copied from
  `fb8889cb` into the worktree, untracked (not committed).
- Once that fix is merged, add the new ONVO write routes to `demo.RESTRICTED_ROUTES` next to
  `billing/checkout` and `billing/portal` (`_BILLING`), so demo accounts cannot open ONVO
  checkouts: `POST /workspaces/{workspace_id}/billing/onvo/checkout`, `.../onvo/confirm`,
  `.../onvo/cancel`. It could not be committed here because the file is not tracked on this base.
- Field names of ONVO's price object (`unitAmount`, `currency`) and of webhook payloads
  (`subscriptionId`, `customerId`) follow StockAI's verified integration; when ONVO does not
  report an amount the receipt says "Not reported" rather than showing a number.
- An operator cancelling from ONVO's dashboard (immediate) returns the workspace to `free` on
  the next read (StockAI kept access until period end; mlflow's plan column has no time-based
  grant, matching the Stripe handling).

## Env vars the owner must set (test mode first)

Owner's files -> variable:

| Owner file | Variable |
|---|---|
| SECRET_KEY | `MLFLOW_ONVO_SECRET_KEY` (`onvo_test_secret_key_...`) |
| PUBLIC_KEY | `MLFLOW_ONVO_PUBLISHABLE_KEY` (`onvo_test_publishable_key_...`) |
| WEBHOOK_SECRET | `MLFLOW_ONVO_WEBHOOK_SECRET` |

Plus `MLFLOW_ONVO_MODE=test`, `MLFLOW_ONVO_PRICE_ID_PRO` (and/or `MLFLOW_ONVO_PRICE_ID_TEAM`) —
recurring monthly price ids created in ONVO — and `MLFLOW_PLAN_PRICE_LABEL_PRO` / `_TEAM`
(display text equal to the ONVO price). Optional `MLFLOW_ONVO_SYNC_INTERVAL_MINUTES` (60).
Then run `pycaret-server migrate` (d4e8a2c6f1b3), restart the API, pay with an ONVO test card.
Every name also works with the `PYCARET_` prefix. Switch to live keys + `MLFLOW_ONVO_MODE=live`
only after the test run.
