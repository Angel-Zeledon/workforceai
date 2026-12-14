# Report: w1 inbox-activity (2026-12-13)

Branch `feat/w1-inbox-activity` (worktree `.worktrees/w1-inbox-activity`), base `ac1c737b1`, migration `b25549feb311`.

## Built
- Backend `services/api/pycaret_server/activity/`: `models` (5 tables), `service` (`emit`, fan-out, watches, feeds, prune), `hooks` (webhook events to activity), `approvals` (aggregator and provider registry), `channels` (routes to chat/paging), `digest`, `prefs`, `limits`, `jobs`, `links`, `catalog`.
- API: `api/inbox.py` (inbox, preferences, watches, feeds, routes), `api/approvals_inbox.py`. Actions: kinds `teams`, `pagerduty`.
- Web: `components/inbox/*` (`InboxBell`, `InboxList`, `InboxFeed`, `ActivityTimeline`, `WatchButton`, `ApprovalsInbox`, `InboxPreferences`, `FollowingList`, `InboxRoutes`), `pages/Inbox.tsx`, `api/inbox.ts`.
- Hooks in shared files (one each): `webhooks.fire_event`, `api/comments.py` mention hook, `notifications.send_inbox_email`.

## Seams (coded against `try`-imports, not merged on this base)
- Agent tool approvals: `agent_runtime.approvals` / `agent_runtime.models.AgentRtApproval` (agentcore).
- deploytargets: `deploytargets.approvals.inbox_approvals(db, user, ws)` if it exists; any package may call `approvals.register_provider(kind, fn)`.
- entity-graph: `entities.url_for` and `entities.resolve` if present; otherwise a local path table.
- Other packages call `from pycaret_server.activity import emit` (stub pattern in the module docstring).

## Decisions
- `GET /workspaces/{ws}/approvals` already exists (registry workflow), so the aggregator is `/approvals-inbox`.
- `/api/v1/me/*` is exempt in the RBAC matrix (own account, filtered by membership in the handlers).
- No new dependencies (Teams and PagerDuty are plain HTTPS through the egress guard).
- Shell: one route in `App.tsx`, one entry and one sub-item in `nav/routes.ts`. The bell is not mounted: nav-personas mounts `<InboxBell/>` in `Layout.tsx`.

## Matrix rows
- REAL: DE-27 (alerting on pipeline failures: in-app inbox, follow a pipeline, Teams/PagerDuty routes), MLE-30 on-call notifications (PagerDuty/Teams/Slack routes, in-app inbox), U§7 notifications and activity (bell, feed, watch, unified approvals).
- Still not REAL: DA-25 collaboration (mentions now reach the inbox and watch exists, but comments still only target 5 kinds); AE-20 agent approvals in the unified inbox (code is in place through the seam, becomes real when agentcore merges).

## Tests
Written: `services/api/tests/test_inbox_activity.py`, vitest `components/inbox/inbox.helpers.test.ts`, `inbox.components.test.tsx`, `pages/Inbox.test.tsx`, `actions.helpers.test.ts` (kinds), `test_actions.py` (kinds). Docker run labels: see end of this file.

## Docker runs (labels `w1-inbox-activity-<n>`)
- 1 (python): 70 passed, then stopped at `test_error_codes` on `scale_dataset_too_large_for_memory` (not mine: no en string for another branch's code). All of `test_inbox_activity.py` and `test_actions.py` passed.
- 2 (web: tsc + eslint + vitest): 307 passed, 4 failed. 3 not mine (`es/errors` count, `es/boards` placeholder, `routeCoverage` for `/dashboards`: P0 Dashboards collision). 1 mine, fixed (mutation passed React Query context to the API function).
- 3 (python, rest of the list, no `-x`): 119 passed, 4 failed, all outside this package (`workspace-ownership` routes unclassified, `evidence-packs` GET tier, two annotator checks). None of the inbox routes appears in them.
- 4 (web, inbox files after the fix): 29 passed.
Not run: `test_error_codes` after the first stop (its only failure is the foreign code above; my 10 codes have en+es strings).
