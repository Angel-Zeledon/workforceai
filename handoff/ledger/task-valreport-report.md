# task-valreport report

Branch `feat/studio-v2-valreport` (from int20 1a8672bb), worktree `.worktrees/sv2-valreport`. Commits:
- a9ad7b31 API (valreport package, router, table, migration, scheduler, notifications, PDF)
- 44888250 tests, MCP read tools, score fixes
- d5d522bc web Validation tab, docs en/es (its release-notes edit was reverted in 696ca253)
- 696ca253 report computation moved to the background job queue (controller change 1); docs/revamp edit reverted

Design: `design-valreport.md` (this ledger).

**Nothing was executed.** Per the owner's decision ("haz las pruebas al final"), no VPS run was submitted and nothing ran locally: no pytest, no tsc, no vitest, no eslint, no site build. The tests are written and wait for the integrated branch.

## What was built

API (`services/api/pycaret_server/valreport/`, router `api/validation_reports.py`, tag `validation`):
- A deterministic report of one trial, or of the model a deployment serves, computed from the stored model file. Seeds and bins are fixed, and there is no LLM anywhere.
  - Samples:
    - Development and holdout are split as in training: same seed and share, and the newest rows when the run used a time holdout.
    - An optional out-of-time sample comes from a labelled data source.
    - Each sample is capped at 20k rows.
  - Tests:
    - AUC and Gini
    - KS, with the score at the maximum
    - PR-AUC lift
    - AUC drop between holdout and out-of-time
    - Calibration by 10 bands: Hosmer-Lemeshow, plus a binomial test per band
    - Observed vs expected
    - Rank-ordering breaks by decile
    - PSI of the score and CSI per input, on development deciles, with limits 0.10 and 0.25
    - Weakest segment, over up to 5 columns
    - Sensitivity: ±10% on the top 5 numeric drivers, including decision flips when a cut-off exists
    - Override rate (monitoring only)
    - Data summary: rows, period, target rate, missing rates, exclusions
  - Regression variants: R2, R2 drop, observed vs expected, rank ordering, PSI/CSI, segment MAE ratio, sensitivity.
- Lights:
  - Each test is green, amber, red or grey. Grey always carries a reason code.
  - Limits are configurable and validated (`valreport_bad_threshold`).
  - The limits actually used are stored in the results and printed in the PDF.
- Validator texts: scope, purpose, methodology notes, limitations, assumptions, conclusion. Each holds at most 8,000 characters.
- Background computation (controller change 1):
  - `POST /validation-reports/{id}/run` and "make a monitoring report now" answer 202 with a `jobs` row of kind `validation_report`, run by the worker (Redis) or the in-process pool; module `valreport/jobs.py`, worker handler `validation_report`.
  - `GET /validation-report-jobs/{id}` gives status, progress (phases loading / out_of_time or live / tests / saving, done of total), a coded error, and `result.report_id` when done.
  - `POST /validation-report-jobs/{id}/cancel`: the job checks for cancel between phases and writes nothing.
  - One run per report and one monitoring report per deployment at a time (409 `valreport_already_running`). Finalize and delete are refused while a run is in flight.
  - A job not touched for `plan_active_trial_max_age_seconds` (default 2 h) shows as failed with `valreport_job_stale` and does not block a new run. An unexpected exception becomes `valreport_job_failed` (with `reason`); domain errors keep their own code.
  - The report GET includes `job` (in flight, or a failure newer than the results). The deployment list includes `monitoring_job`. The UI polls every second, shows the phase and a progress bar with Cancel, and picks the job up again after a reload.
  - The 20k-row caps are unchanged. The scheduled monitoring run is already off-request and calls the same code directly.
- Lifecycle:
  - Draft, then run, then finalize. Finalizing needs results and a conclusion.
  - A final report is frozen: any later change answers 409 `valreport_final_immutable`.
  - On finalize, a sha256 of the canonical JSON is stored and checked again on every read (`integrity_ok`).
  - Every report is tied to the sha256 of the model file.
  - New versions copy the texts and settings.
- Exports: PDF (via `model_report/pdfdoc`, which gained `table()` and `max_pages`) and JSON. Both are audited (`validation_report.export`), and an oversized PDF gives 413.
- Monitoring:
  - Scheduled job kind `validation_monitor`, monthly or quarterly.
  - Sources: the deployment's scored rows plus outcomes matched by id, or a labelled data source with an optional decision column for the override rate.
  - Each run stores a final monitoring version.
  - When the result is amber or red, it sends the `validation.monitoring` webhook and an email to the owner.
  - "Make a report now" endpoint.
- Plumbing:
  - Table `validation_reports`, migration `b7d2e4f6a813` (parent f1a3c5e7b9d2, single head).
  - Rate limits: valreport 10 per 10 min, export 30 per 10 min.
  - Demo accounts are blocked from monitoring.
  - 24 `valreport_*` error codes in en and es (5 new for jobs: already_running, job_failed, job_not_found, job_stale, report_gone).

MCP: `list_validation_reports` and `get_validation_report`, both read scope.

Web:
- The trial Validation tab gains a "Validation report" sub-tab.
- Deployments get a new Validation tab: reports for the served model, monitoring reports, and a monitoring schedule card for admins.
- Code in `components/valreport/`; i18n namespace `valreport` (en/es, 165 keys); help area `valreport` (13 HelpTips, each 320 characters or fewer).

Docs: new section "Model validation" with page `model-validation/validation-report` (en/es; es stamped with sourceHash). The `validation.monitoring` event was added to the webhooks docs (en/es). No release-notes entry: the edit under `docs/revamp/` was reverted on the controller's instruction. The integration adds release notes in the proper place.

## Tests written (not run)

- `services/api/tests/test_valreport.py`, 26 tests. Runs go through the job: the helper polls `GET /validation-report-jobs/{id}`. The 22 original tests cover metric math against hand-computed values, lights and threshold validation, lifecycle, immutability, tamper detection, permissions, bad input, positive-class flip, out-of-time sample, regression, multiclass refusal, PDF/JSON export with audit rows, export rate limit, deployment scope, monitoring on outcomes with notification, too few outcomes, data source with overrides, scheduler handler errors, and openapi/demo/event registration.
  - 4 new tests for jobs: 202 + progress + one at a time + finalize and delete refused + cancel writes nothing + phase order; failed and stale jobs shown with their code; an unexpected error becomes `valreport_job_failed`; monitoring now runs as a job, one per deployment, with admin-only cancel.
- `packages/mcp-server/tests/test_tools.py`: one new test plus READ_ONLY updated.
- `apps/web/src/components/valreport/ValidationReportPanel.test.tsx`, 6 tests (2 new: running job with phase, progress and cancel; failed job with its localized code).

Local static checks done on every changed file: ast.parse of all `.py` files, json.load of all locale JSON files, no control bytes, LF only, no Spanish `_many` error keys, HelpTip bodies of 320 characters or fewer, en/es key parity, and every `valreport_*` code checked with the `_error_codes` AST scanner (raised literally, placeholders match the params).

## Risks for the integration run

- The TypeScript has never been typechecked. The new `useReportJob.ts` writes a ref during render (`settledRef.current = onSettled`). The repo uses eslint-plugin-react-hooks 5, which should allow it. Expect small fixes, for example narrowing of optional fields in `ResultsView.tsx`/`MonitoringCard.tsx` and the `PERF_KEYS[results.task]` index.
- The vitest selectors (table aria-labels, button names, the "Too few rows to compare." text) were written from my own locale strings and have not been checked against the DOM.
- `test_public_api.py` builds its route-scope table from the app, so the new routes fall under the method rule: GET needs read, POST/PATCH/PUT/DELETE need write. Its `len(table) > 150` assertion is unaffected.
- `test_error_codes` should pass, because all 19 codes are in en and es.
- The PDF test checks the PDF header and the page cap, not the layout.

## Decisions the owner should know

1. **Computation runs on the background job queue** (changed at the controller's request). Caps stay at 20k rows per sample, 5 segment columns and 5 sensitivity drivers, plus the rate limit. Progress is by phase, not by row.
2. **Default positive class** comes from the deployment's action rule first, then the model's saved decision, then the rarer class. The user can change it.
3. **Stability baseline**: development is compared with out-of-time when one is chosen, otherwise with the holdout. Grey is shown with a reason when neither is possible.
4. **Monitoring sources**:
   - Option 1 is the actmon scored rows plus outcomes. A score only exists when the deployment has an action rule; rows without one are counted, and the light goes grey.
   - Option 2 is a labelled data source scored at run time.
   - CSI in option 1 uses the logged request samples.
5. **Only drafts can be deleted.** Final reports are kept forever.
6. **Monitoring reports are final immediately**, so they can serve as an audit trail. They have no validator conclusion; the conclusion field says the report was generated by the schedule.
7. **No regulator compliance is claimed.** The UI, PDF and docs say the report "helps you produce the evidence your regulator/auditor asks for" and carry a disclaimer.
8. **Integration note:** evalfix's `runs/holdout.py` (if it merges) could replace `valreport/compute.split()`, so that both use one holdout definition.
9. The `docs/revamp/release_notes_pycaret4.md` edit was reverted; the branch no longer touches `docs/revamp/`.

## Not done

- No tests run (owner decision).
- No screenshots or visual check of light/dark or the 375 px layout.
- No DECISIONS.md ADR; the design note in the ledger covers it. The design note still describes a synchronous run; this report supersedes it on that point.
- No release-notes entry (left to the integration).
- Batch-scored rows from before this branch have scores only if an action rule existed then.
