# task-eufix report (BIZFIX-EUPACK, BA-P10 + compliance-copy part of GTM-9)

Branch feat/studio-v2-eupackfix (worktree sv2-eupackfix), from INT19 bb5097d5.
Commits: c2e895f2 (backend + tests), 11f9c682 (web UI, trust docs en+es).
VPS: submitted eufix-py1 and eufix-ci1 (ALL), awaiting controller. Nothing was run locally.

## Finding -> change

(a) Role. `deployment_compliance.ai_role` (provider|deployer, nullable) + `PUT /deployments/{id}/compliance/role`.
`questionnaire.describe(..., role=)` returns only the obligations that fall on that role (`items` with `since` and `roles`; `obligations` kept as plain strings). With no role all are listed and a note asks. The old "if you only use a system..." line is now a deployer-only item. UI: role selector in the risk card.

(b) Dates. Each obligation has `since`: Art. 4/5 2025-02-02; Art. 50 2026-08-02 (synthetic-content marking 2026-12-02); Annex III high risk 2027-12-02; Annex I products 2028-08-02 (note). VERSION bumped to 2026-12-07. Art. 4 reworded: "take measures to support AI literacy", no guaranteed level. Verified on EUR-Lex Regulation (EU) 2026/1744 (OJ 24 Jul 2026, in force 27 Jul 2026): Annex III 2 Dec 2027, Annex I 2 Aug 2028, new Art. 4 wording, 4-month transition for Art. 50(2). Cited in trust.mdx and in the questionnaire links (`omnibus`). Not verified: exact end date of the Art. 50(2) transition; I used 2 Dec 2026 (4 months from 2 Aug 2026), matching the audit.

(c) Art. 21 opt-out. Tables `suppression_entries` (workspace_id, salted SHA-256 of normalised email/id; unique) and `suppression_exclusions` (audit rows) + `ai_role` columns in one reversible migration f3a9c5e1b7d2 (down_revision e8b2d4f6a1c3).
Shared helper `compliance/suppression.py`: `filter_frame(db, ws, df, source=)` and `mask_rows(...)`; matches columns named like email/correo/customer_id/client_id/etc.; writes an audit count per output.
Call sites (one line each): scheduled lists (`pred_schedules/runner.py::score_and_shape`, before `output.apply`, not audited on preview; `Shaped.suppressed` added), batch predictions (`batch_predictions.py`), prediction-record export (`compliance/records.py`), Sheets/Excel functions (`api/deployments.py::_execute_prediction`, only for the spreadsheet-shaped payload `columns/values`; opted-out rows get `prediction: null, suppressed: true`).
API: `GET/POST /workspaces/{id}/opt-outs`, `POST .../opt-outs/remove` (admin); returns `count` and `excluded_rows`. Errors coded en+es: compliance_bad_role, opt_out_too_many, opt_out_list_full. UI: opt-out card with counts under the risk section, GDPR block, "from <date>" per obligation, HelpTips.
Coordination with ACTMON: the filter is one call placed before `output.apply`; if thresholds change the plumbing, keep that call before any column selection/top-N.

(d) Wording. Disclaimer now says it is not a certification and using it does not make you compliant. Every `describe()` result carries the LatAm note (LFPDPPP, LGPD, Ley 1581, Ley 21.719 not covered). trust.mdx en+es: "the AI Act rarely affects a shop; GDPR does".

## Tests
`services/api/tests/test_eu_optout.py` (new): role filtering and dates, wording/LatAm, role endpoint, hashing, opt-out endpoints and roles, filter_frame exclusion + audit count, empty list is a no-op, records export, Sheets blanking (and plain rows untouched), migration shape. `test_compliance.py` adjusted (notes assertion, openapi routes). Submitted: eufix-py1 (these + test_pred_schedules, test_batch_predictions, test_error_codes), eufix-ci1 ALL. No frontend test added for the new cards (relying on existing CompliancePanel test not breaking; new state fields are optional).

## Open questions / not done
- CRM push and customer-pack/uplift list exports do not exist on this branch; they must call `suppression.filter_frame` before delivering (merge note for the owners of those branches).
- Opted-out Sheets rows are still scored and logged server-side (only the returned score is blanked). Skipping the scoring entirely would need a larger change.
- Records export drops a whole record if any of its rows matches (conservative).
- Batch predictions: the `n_rows` counter still counts rows scored, output file excludes opted-out people; no dedicated batch test.
- Owner decision: matching is by columns named email/id; a workspace using other column names gets no filtering until we add a configurable column list.

## Round 2 (controller decisions), commit 0427ca7c; submitted eufix-py2 and eufix-ci2 (ALL), awaiting controller
(eufix-py1/ci1 are superseded; cancel them if still queued.) The ast.parse check from brief-common passed on all changed .py files before submitting.

1. Identity columns. Per-workspace mapping stored in `workspaces.config["opt_out_columns"]` (no migration), `PUT /workspaces/{id}/opt-outs/columns` (writer; up to 10 names; empty = name auto-detection), returned as `columns` in the opt-out state. While the list is not empty, an output with no matchable column is refused, never delivered unchecked:
   - scheduled lists: RunError `opt_out_no_identity_column` (also on preview);
   - batch: failed job with `error_details.code = opt_out_no_identity_column`;
   - records export: 422 before streaming (checked on the newest stored input in the range);
   - Sheets/Excel: 422 with the same code; both scripts map it to a fixed cell message (en+es: "Not scored: ... map the column in Compliance").
   Codes en+es in errors.json: opt_out_no_identity_column, opt_out_columns_invalid. UI: identity-columns input in the new `OptOutCard.tsx`.
2. Sheets/Excel: opted-out rows are removed before the model call (no scoring, no PredictionLog row, not counted in inference_count); they are put back as `{index, prediction: null, suppressed: true}`. If every row is opted out the model is not called and nothing is logged.
3. Tests: batch (`test_batch_predictions.py`: opted-out person left out of the output and counted; no identity column -> failed job, then mapped column works), `test_eu_optout.py` (configured mapping, sheets no-model-call/no-log, sheets and export coded refusals, columns endpoint validation/roles), vitest `OptOutCard.test.tsx` (counts, paste split, save columns, read-only/hidden). No scheduled-run-level test beyond the shared helper tests.
Notes: batch scoring happens before the check, so a refused batch has already used compute; records export check looks only at the newest record in range.

## Round 3, submitted eufix-py3 and eufix-ci3 (ALL), awaiting controller
py2/ci2 results: all pytest files passed except `test_eu_optout.py::test_filter_frame_excludes_and_audits` (my test expected 2 excluded rows; the later mapped-column check adds a third, now asserts 3); vitest 2217 passed, 1 failed: the es/en errors catalogue test drops keys ending in `_many` (Spanish plural rule), so `opt_out_too_many` vanished from es. Renamed the code to `opt_out_over_limit` (backend, tests, both errors.json). py3 reruns only the EU files plus test_error_codes (the other py2 files passed unchanged).
