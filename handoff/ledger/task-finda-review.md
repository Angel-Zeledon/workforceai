# Review: feat/studio-v2-finda (vs feat/studio-v2)

Verdict: CHANGES

Method: read the full diff (543 lines of source, plus the test diffs for academy and session26). Targeted greps on the SDK, docs, web and MCP/kit. One probe script for the imputer (no pytest run). `git merge-tree --write-tree` against feat/studio-v2 and against feat/studio-v2-findb is clean in both directions. findb merges clean onto studio-v2 too.

## Must fix

1. Information leak in `target_resolution` (Important/security).
   services/api/pycaret_server/api/recommendations.py:~64-95 (`resolve_target`), and its callers at recommendations.py:~150 and api/data_sources.py (`dataset_profile`).
   The query selects every Experiment bound to the data source. It does not filter by project visibility. Projects can be private: `project_default_role="none"` plus the `ProjectMember` roles. A workspace member with no role on project P can read the data source and so gets `experiment_id`, `experiment_name` and `candidates` (the label names) of experiments in P. The column name already leaked before this change. The experiment id and name are new, and the "latest wins" rule now lets a hidden project's experiment decide the target.
   Fix: restrict the query to experiments in projects the caller can at least view (reuse the project-access helper used by the experiments list), or drop experiment_id and name for callers without access. Add a test with a private project.

2. Mixed selection and backward compat in the imputation constant (Important).
   packages/engine/pycaret/steps/imputation.py:~37-55 (`ConstantTypedImputer.fit`).
   Probe results:
   - numeric col + "unknown" -> step_fill_value_type (OK, new coded error).
   - text col + "unknown" / "-1" / -1 -> filled as text, OK.
   - numeric col + "-1" / -1 -> -1.0, OK. Booleans stay on the text path, as before.
   - Mixed numeric+text with "unknown" -> now raises. Before, sklearn filled the whole object array, so a saved spec like that used to train and now fails at fit.
   - Mixed numeric+text with "-1" -> a single int -1 goes into the text column too (object column with mixed types).
   `any(num)` decides for the whole selection. Fix: split by column. Coerce the fill for numeric columns only and keep text for the rest. Or at least document the mixed case and test it. Datetime columns fail in sklearn whatever the fill (unchanged).
   What I could confirm as safe:
   - Old pickles hold a plain SimpleImputer, unaffected. No new attributes were added to the subclass.
   - `fit` restores `fill_value` in a `finally`, so `clone` and `get_params` stay stable.
   - Validation accepts numeric and text `fill_value`. `_is_number` excludes bool.
   - A text-only selection keeps its text.
   Minor: `StepValidationError("")` leaves step_id empty at fit time, so the message reads "step ''". Fill in the step id in the compiler, or catch and re-raise.

3. Batch `ignore_extra_columns` default flip: docs and UI contradict the behavior (Important).
   - apps/site/content/docs/en/guides/deployments/batch-predictions.mdx:30 and :90, and the es mirror (:91). They still say "When it is off, any extra column makes the job fail" and "Add ignore_extra_columns=true to allow extra columns".
   - apps/web `endpoints.ts:1303` sends the param only when true, and the "Ignore extra columns" toggle defaults to off. Off now means lenient, so the UI cannot request strict mode. "Run again ignoring extra columns" (batchPredict.helpers) no longer matches any failure path.
   - packages/sdk-python/mlflow_es/resources.py:713-726: `ignore_extra_columns: bool = False` sends nothing when False, so strict is unreachable. The docstring is silent. Make it `bool | None = None` and send "false" when it is False.
   - The `pagination-and-idempotency` docs list the option in the key. The key fingerprint changed from None/False to True. Replays of an old key with a new default may now conflict (minor, note it in the release notes).
   - mcp-server and deployment-kit: no references, nothing to change.
   The backend itself is fine: tri-state, `ignored_columns` exposed, extras stay in the output, legacy rows with the option absent are treated as lenient.
   Add the new `ignored_columns` field and the changelog note ("breaking: the default is now lenient") to the docs.

## Minor / OK

- ID-like rule (data_sources.py:~1090). Strings and categoricals count when all values are unique. Numeric counts only when integer-valued, and `unique == n_rows` rules out any column with NaN. That includes an integer column read as float (still counts if no NaN) and a plain float column (now excluded). Datetimes are now never ID-like, which is reasonable. Big ints are fine (`is_integer_dtype` or the %1 test). The engine recommender and profile_signals only consume `is_id_like`, so they stay consistent. Caveat that predates this change: small integer-valued measurements (whole-dollar salaries) with all-unique values still read as IDs, as does a NaN-free integer column.
- Drift `psi >= thr`. Every path validates thresholds as > 0 (`gt=0` in drift_alerts.py:69, `_positive_number` in schedules.py, `_num` in drift_monitor.py:~128-146 coerces <= 0 to the default). So threshold 0 and PSI 0 cannot create a permanent breach. `bucket_status` already used >= lower bounds (0.10/0.25/0.40), so labels are consistent. Hysteresis stays at `< resolve_ratio*thr`. Wording is stale ("goes above its threshold"): changelog.mdx:15, drift-and-alerts.mdx:71, locales monitoring.json:187 and :228. Change to "reaches or goes above".
- Academy 410: `JSONResponse` with `background=` gives the same body `{"detail":{code,message}}` as Starlette's default HTTPException handler. The CORS, audit and rate-limit middleware wrap both paths the same way. `_close_stale` and the submit path queue the mail once, so there is no double mail. The previously synchronous `_mail_certificate` in `submit_attempt` is now deferred, which is the intended fix. `# type: ignore[return-value]` is acceptable. The tests cover submit, save and late_submit with a failing mailer.
- OpenAPI: `RecommendationResponse.target_resolution` is an untyped dict, so the OpenAPI shape is loose. A small pydantic model would document `source`. The `/profile` response is a plain dict, so it is not documented at all. No new error codes except the existing `step_fill_value_type`, with en and es strings reported as present.
- Test evidence gaps: the first red run of the new tests was not recorded, and the 5-commit history mixes engine files into commit ecc122af. Neither blocks the merge.

## Merge
Clean (`merge-tree` rc=0, tree hash only, no conflict markers) against feat/studio-v2 and feat/studio-v2-findb.
