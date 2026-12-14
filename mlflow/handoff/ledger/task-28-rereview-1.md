# Task 28 re-review 1: plans, quotas and Stripe billing (fix round 1)

**Branch:** `feat/studio-v2-t28`
**Scope:** merge `d91fac02` (feat/studio-v2 `d145113a` into t28) and fix `33a8db15`
**Reviewer checks:**
- `test_billing.py`: 36 passed (5 min 35 s).
- `test_ensembles_api.py`: 7 passed and 1 failed (`test_regression_average_end_to_end_reuses_round`) while it ran in parallel with the billing file. That test passed when run alone (54 s). It uses fixed 120 s `wait` and poll timeouts, and billing is off in that file, so no T28 path runs. I read it as a timing flake under load, not a regression.
- **Merge `d91fac02`:**
  - The combined diff (`git show --cc`) touches only the files with conflicts: `endpoints.ts`, `types.ts`, `DECISIONS.md`, the release notes, `services/api/pyproject.toml` and `uv.lock`.
  - None of them drops a line from either parent, so both sides were kept.
  - `pyproject.toml` has both the `tuning` and `billing` extras.
- **`uv.lock`:** compared with `feat/studio-v2`, it only adds the `billing` extra, the `stripe>=11` requirement and the `stripe 16.1.0` package. Stripe's dependencies, `requests` and `typing-extensions`, were already locked.
- **Alembic:** a scan of every `revision` and `down_revision` finds a single head, `5b8e2f4a9c13`.
  - Its `down_revision` is `9d47bdd659bf`, and nothing else revises either of them.
  - The new `billing_event_created` column sits inside that same unmerged migration, and its downgrade drops it.

## Rulings

| # | Ruling | Status | Evidence |
|---|---|---|---|
| 1a | Re-fetch the subscription instead of trusting the payload | **Addressed** | `webhook.py:78-99` `_apply_subscription` calls `gateway.retrieve_subscription` (`stripe_gateway.py:71`), checks that the live copy's customer is the workspace's customer, and applies the live status and price. |
| 1b | Ignore events for a subscription id that is not current, except checkout completion | **Addressed** | `webhook.py:126-139`: if `sub_id != ws.stripe_subscription_id`, the event is acknowledged and nothing changes. Only `checkout.session.completed` (`:110-123`) sets the current id, and only when the session's customer is the one this server created and `client_reference_id` names that same workspace. This also closes M-2. Tests: `test_old_subscription_event_while_newer_is_active`, `test_late_active_after_cancel_is_ignored`, `test_checkout_never_binds_a_customer_from_the_webhook`. |
| 1c | Last-applied event `created` watermark | **Addressed** | `Workspace.billing_event_created` (BigInteger, in migration `5b8e2f4a9c13`). `_is_stale` uses a strict `<`, and the watermark advances only after an event is applied. Test: `test_stale_event_for_current_subscription_is_skipped`, which also asserts that no re-fetch happens. |
| 2a | Count only fresh queued or running jobs (2 h bound) | **Addressed** | `plans.py:203-232`: trials and `trial_action` Jobs count only when `updated_at >= now - plan_active_trial_max_age_seconds`, which defaults to 7200 (`config.py:284`). Test: `test_stale_trials_do_not_hold_slots`. |
| 2b | Cancelling a run or trial frees its slots | **Addressed, with a side effect (see I-N1)** | `runs.py:160-217`: `cancel_run` and the new `POST /runs/{id}/trials/{id}/cancel` mark queued and running Trials, and their Jobs, `cancelled`. `execute_trial_job` skips a trial that is already terminal (`orchestrator.py:946`). Tests: `test_cancel_run_and_trial_free_slots`, `test_cancelled_trial_is_never_started`. |
| 3 | Tune, bag, boost and ensemble hold a slot while running, with a real API-level test | **Addressed** | `_check_action_quota` (`runs.py:1243-1259`) reserves a `trial_action` Job when billing is on. `_execute_action` (`orchestrator.py:442-449`) moves it to running, then to succeeded or failed in a `finally`. Blend and stack already insert a queued Trial. Tests `test_tune_and_bag_hold_a_slot_until_they_finish` and `test_blend_holds_a_slot` call the real `/tune`, `/ensemble` and `/ensembles` routes through TestClient, with a fake orchestrator. |
| 4 | `Customer.create` uses an idempotency key and a row lock or re-read | **Addressed** | `stripe_gateway.py:64` sends `idempotency_key=workspace-{id}-customer` and drops the email, so the parameters cannot vary between replays. `_ensure_customer` (`api/billing.py:219-239`) does `SELECT … FOR UPDATE` with `populate_existing`, and an id that is already stored wins. Test: `test_customer_creation_is_idempotent_and_race_safe`. |
| 5 | Webhook body capped at 1 MiB with a 413, before parsing | **Addressed** | `_read_capped_body` (`api/billing.py:312-327`) checks the declared `Content-Length` and the streamed total, and runs before `verify_event`. The limit is `billing_webhook_max_body_bytes`, 1 MiB. Test: `test_webhook_body_is_capped`, which only covers the declared-length path. |

**Minor fixes checked:**
- **M-3:** after an `IntegrityError`, the event row is re-queried, and the error is re-raised if the row is missing.
- **M-4:** the webhook runs in `run_in_threadpool`.
- **M-7:** the docstring now documents the non-atomic checks.
- **M-11:** the banner now reads "Checkout complete".
- **M-13:** the prod guard strips whitespace before checking the secrets.

M-5, M-8, M-9 and M-12 are deferred, as the report says.

## Questions asked

- **Can the re-fetch call Stripe with attacker-controlled ids?** No.
  - Subscription ids only come from event bodies that passed `construct_event` signature verification.
  - On a subscription event, the id is only fetched when it equals the stored `stripe_subscription_id`.
  - On checkout, the session's customer must already be the workspace's server-created customer, and the fetched subscription's customer must match it again.
  - The SDK `quote_plus`-encodes the id in the URL (`stripe/_api_resource.py:68`), so there is no path injection even with a leaked secret.
- **What happens when Stripe is down?** The behaviour is correct, but it is untested (see M-N2).
  - The SDK error is not a `ValueError` and no global handler exists, so the webhook returns 500 and Stripe retries.
  - `apply_event` has not committed at that point. `get_db` closes the session, which discards the `stripe_subscription_id` already set at `webhook.py:120` and the pending `BillingEvent`.
  - The retry therefore re-applies cleanly, and the state is not corrupted.
  - A missing SDK raises `BillingUnavailable`, which returns 503.
- **Does the watermark skip a legitimate same-second event?** No.
  - `_is_stale` uses a strict `<`, so an event with the same `created` is applied.
  - Skipping an event with `created < W` is safe because the event that set `W` was applied from a re-fetch made at processing time, which is at least `W`. That fetch already reflected every change older than `W`.
  - The watermark only advances for applied events. Ignored events, such as ones for a subscription that is not current, cannot block a later checkout.
- **Is the new cancel-trial route permission-checked, and does it work with T27 project roles?** Yes.
  - `_trial_access(..., "editor")` goes through `require_run_role`, the T27 project-role resolver, and 404s when the trial does not belong to the run.
  - The test exercises the editor path. No test checks that a viewer gets 403 (see M-N3).
- **Does `SELECT … FOR UPDATE` on SQLite degrade safely?** Yes.
  - SQLAlchemy's SQLite dialect compiles `with_for_update()` to nothing.
  - `populate_existing` still re-reads the row, and SQLite serialises writers.
  - In the worst case two racers both write, but the idempotency key has already given both of them the same customer id, so last-write-wins is harmless.
  - On Postgres the lock is safe: Workspace relationships are all lazy `select`, so there is no outer-join `FOR UPDATE` error.
- **Do the 2 h-bound queries perform well with the existing indexes?** Yes, at the current scale (see M-N5).
  - Trials have single-column indexes on `workspace_id` and `status`. The active set is small, and `updated_at` is a residual filter.
  - Jobs have single-column indexes on `kind`, `status` and `run_id`, and are joined through runs, experiments and projects by primary key.
  - Two populations grow without bound: in-process trial Jobs, which stay `queued` forever, and `trial_action` Jobs, which never get pruned. Neither is a problem yet.

## "No startup sweep": assessment

**Accepted.** The implementer's reasoning holds: under `uvicorn --workers N`, a starting worker cannot tell its siblings' live in-process trials from orphaned ones, so a sweep would reap live work. Two things together cover the original I-2 lockout:
- The age bound releases stranded slots within 2 hours at most, and the bound is configurable.
- `cancel_run` now gives users immediate self-service: a stranded run is still `queued` or `running`, so cancelling it marks its trials cancelled and frees the slots.

Two costs remain:
- Stranded rows still show as `running` in the UI until they are cancelled.
- `updated_at` is not a heartbeat. A legitimately long queue, or an action running longer than 2 hours, stops counting (M-N4).

A heartbeat-based or redis-mode sweep keyed on `Job.locked_at` is a reasonable follow-up, not a blocker.

## New issues

### Critical

None.

### Important

**I-N1. A cancelled running trial is resurrected as `succeeded` or `failed` when its fit ends.** (`runs/orchestrator.py:1109`, `:1123`; `worker.py:581`)

- **Cause:**
  - `_cancel_active_trials` now marks running trials `cancelled`. Before this round, cancel never touched Trial rows.
  - The worker loaded `trial` before training. The session uses `expire_on_commit=False`, and the worker writes `trial.status = "succeeded"` (or `"failed"`) unconditionally, so it overwrites `cancelled`.
  - In redis mode, `_finish_job` likewise overwrites the cancelled Job with `succeeded`.
- **Result:**
  - Single-trial cancel: the trial shows "cancelled", then flips to succeeded or failed.
  - Run cancel: the Run stays `cancelled`, because `reconcile_run_status` returns early on a terminal run. It then holds succeeded trials with artifacts and has no leaderboard cache.
  - Per ruling 2b the slot is freed anyway, so this is a status-integrity bug, not a quota leak.
  - It was introduced by this fix.
- **Fix:**
  - Make the terminal write conditional, for example `update(Trial).where(Trial.id == trial_id, Trial.status == "running").values(...)`, or `session.refresh(trial, ["status"])` and bail out if the trial is cancelled.
  - Decide whether the artifact is kept or discarded.
  - Add a test: cancel a trial while `execute_trial_job` is mid-fit (monkeypatch the fit to cancel), then assert it stays `cancelled`.

### Minor

- **M-N1. The ADR does not cover the new webhook contract.** (`docs/revamp/DECISIONS.md:9`)
  - A subscription now only becomes current through `checkout.session.completed`. An operator whose Stripe endpoint omits that event type silently never gets upgraded.
  - The secret key, if restricted, also needs Subscriptions read access for the re-fetch.
  - Add an append-only note listing the required event types (`checkout.session.completed`, `customer.subscription.created`, `.updated`, `.deleted`), the re-fetch and current-subscription rule, and the key permission.
- **M-N2. The Stripe-down path has no test, and permanent errors loop.**
  - No test asserts that a failing `retrieve_subscription` gives a 5xx, leaves no `BillingEvent` row, and leaves `stripe_subscription_id` unset.
  - A permanent error, such as `resource_missing` or a restricted key without permission, becomes a poison event that Stripe retries for about 3 days. Log it at error level with the event id so the operator notices.
- **M-N3. Test gaps on the new paths.**
  - There is no viewer-403 test for `POST /runs/{id}/trials/{id}/cancel`.
  - The `_execute_action` running-then-terminal wrapper (`orchestrator.py:442`) is not exercised; the test calls `_set_slot_job` directly.
  - The streamed 413 path (a chunked body with no `Content-Length`) is untested.
- **M-N4. Freshness is keyed on `updated_at`, which is not a heartbeat.** (`plans.py:216`, `:229`)
  - Queued trials of a compare that takes longer than 2 hours, and actions running longer than 2 hours, stop counting, so the cap leaks for long work.
  - The setting comment documents this. It is acceptable for now; a heartbeat would fix it properly.
- **M-N5. Some Job rows grow without bound and would benefit from an index.**
  - `trial_action` Jobs are never pruned, and the queue-admin dashboard shows them in the `default` queue, with any stranded ones as queued forever.
  - In-process trial Jobs stay `queued` forever.
  - Consider a composite index on `jobs(kind, status, updated_at)` and one on `trials(workspace_id, status)` when this grows.
- **M-N6. A reserved slot can leak if submission fails.** (`runs.py:1259` → `:1290`)
  - If `submit_trial_action` raises after the reservation, the `trial_action` Job stays `queued` and holds a slot for up to 2 hours.
  - Mark it failed in an `except`.
- **M-N7. `_ensure_customer` has two edge cases.** (`api/billing.py:226`)
  - It calls Stripe while the request session still has the earlier `ws` read open, which leaves an idle transaction on Postgres during the call.
  - If the workspace is renamed within 24 hours of a create whose id was not stored, the replay sends a different `name`. Stripe then raises an idempotency error, which surfaces as an unhandled 500.
  - Both are rare.
- **M-N9. A deprecated status constant is used.** (`api/billing.py:313`) `HTTP_413_REQUEST_ENTITY_TOO_LARGE` raises a `DeprecationWarning` in the test run. Use `HTTP_413_CONTENT_TOO_LARGE`, or the literal `413`.
- **M-N8. The watermark compounds the deferred M-8.**
  - When two checkouts complete, the one with the earlier `created` is now skipped as stale. Before, it overwrote the other.
  - Either way one subscription is orphaned while still billing. That is already tracked as M-8.

## Assessment

**Changes requested**

All five rulings hold in code and tests. The merge is clean, `uv.lock` only adds stripe, and alembic has a single head, `5b8e2f4a9c13`, after `9d47bdd659bf`. The re-fetch, current-subscription and watermark design is sound, including same-second events and a Stripe outage. One new correctness bug came in with the cancel semantics.

### Must-fix

1. **I-N1:** do not let a worker overwrite a `cancelled` trial (or its Job, in redis mode) with `succeeded` or `failed`. Use a conditional update or a status re-read before the terminal write, and add a test for cancel during a fit.

Recommended alongside, but not blocking: M-N1 (ADR event list and key permission) and M-N6 (release the slot when submission fails).
