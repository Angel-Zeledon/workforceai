# POL-F report: automation pages

Branch feat/studio-v2-polf (worktree sv2-polf). Commits: b30cb358 (API), plus the web commit on top (see `git log`).

| ID | Status | Notes |
|---|---|---|
| F1 | fixed | Schedules, Webhooks, ExperimentTemplates, ModelLibrarySection gate on admin (optimistic while role loads); UseCaseTemplates and Git on canWrite (matches API). Read-only roles see a one-line reason. |
| F2 | fixed | Target resolved to name (deployment slug, "project / experiment", data source, "this workspace", "(deleted)"); kind via i18n; deployment status via statusLabel. |
| F3 | fixed | Failure reason shown under status chip, raw text in tooltip. API adds `last_error_code`/`last_error_params` (derived from text, no migration). |
| F4 | fixed | Unit picker (min/h/days), "Every 6 hours" labels, cron summary with UTC and local time, UTC + time-zone notes. Bad cron now rejected (was a 500). |
| F5 | fixed | Status line (aria-live) for run now / toggle / delete / create; run-now shows ok or failure reason. |
| F6 | fixed | Dialog naming kind + target (new `components/automation/ConfirmDeleteDialog.tsx`). |
| F7 | fixed | Subtitle and "Fase 10" reworded en/es; legacy drift_monitor no longer offered (still labelled on old rows). |
| F8 | fixed | Test result inline, http(s) validation on web and API, dialog delete, `autoComplete="new-password"` (browsers ignore "off" on password fields). |
| F9 | fixed | errorMessage everywhere, list error + Retry, publish/patch errors, coded + localised push errors, dialog unlink, project name instead of id. Also redacts PAT from stored git errors (it could leak via the clone URL). |
| F10 | fixed | Localised title/description/algorithms/step types by template id with API fallback; project created with localised name via new optional body. |
| F11 | fixed | List error + Retry, delete dialog with error, friendly JSON error, object-only. |
| F12 | fixed | aria-labels, mutation errors, list error, header wraps, admin gate. The "affects every compare run" warning already existed (modelLibrary.notice). |
| F13 | fixed | `studio:diagram.pipeline`. |
| F14 | fixed for Schedules/Webhooks | Row-specific aria-labels on toggles and actions. |

## Error codes added (snake_case)
- ApiError (in errors.json en+es): `schedule_cron_is_not_a_valid_crontab_expression`, `webhook_url_must_be_an_http_or_https_url`.
- Derived UI codes (in automation.json): schedules `schedule_experiment_missing`, `schedule_run_failed`, `schedule_skipped`; webhooks `webhook_http_error`, `webhook_unreachable`; git `git_no_token`, `git_commit_failed`, `git_push_failed`, `git_publish_failed`.

## Tests
- API: tests/test_polf_automation.py (+ test_error_codes) 12 pass.
- Web: automation.behaviour.test.tsx (new), automation.i18n.test, scheduleSpec.test, UseCaseTemplates.test pass. Typecheck clean; eslint: 3 react-refresh warnings (helper exports from page files).

## Notes
- Existing English drift/retrain-service reasons remain raw in the tooltip (generic localised sentence on top).
- Existing Spanish gaps outside package F (e.g. "Secreto con PAT") untouched.
