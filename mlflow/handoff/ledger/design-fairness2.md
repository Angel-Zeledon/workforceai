# Design: Fairness at the decision (lending / fraud) — branch feat/studio-v2-fairness2

Base int20 1a8672bb. Extends the existing fairness feature (design-fairness.md); nothing is rebuilt.

## Gap audit (verified against the code)
| Gap | Status on base | Action |
|---|---|---|
| Group table, parity measures, verdicts, proxies, what-if, PDF, MCP `check_fairness` | exists (`fairness/`, `api/fairness.py`, `trials.fairness`) | keep, untouched |
| Age bands (`AGE_BANDS`), sex/region (sensitive-name hint), categorical grouping | exists (`metrics.assign_groups`) | reuse |
| Metrics at the deployment's cut-off (approval rate, AIR + 80% rule, approval difference) | MISSING (selection rate uses the model's own predict, no cut-off, no CI) | NEW `fairness/decision_level.py` |
| Error-rate parity at the cut-off (FNR/FPR per group, equal opportunity difference) with CIs | partly (TPR/FPR at model default predict, point estimates only) | NEW, with Wilson / Newcombe CIs |
| Small groups not flagged on noise | partly (min 30 rows = never compared) | NEW: a flag needs the CI to exclude parity ("inconclusive" otherwise) |
| Test-only protected columns joined by ID from a separate data source | MISSING (column must be in the training frame) | NEW `test_only` spec |
| User-defined groups | MISSING | NEW `custom_groups` (rule based) |
| Fairness over time + alerts | MISSING. Scheduler exists (`scheduler.py`, `ScheduledJob`, webhooks, `notifications.py`) | NEW schedule kind `fairness_check`, table `fairness_checks`, webhook `fairness.flag` |
| Stable JSON summary per model version | MISSING | NEW `fairness/summary.py` + `GET .../fairness/summary` + MCP read tool |
| Mitigation | advisory kinds exist; no auto reweighting exists | unchanged; decision-level adds advisory kinds only |

## What the decision-level analysis computes
Inputs: a trial (holdout, labelled) or a deployment (production rows, optional outcomes).
- Cut-off: explicit `threshold` > deployment `decision_rule` (when it belongs to this trial) > saved `TrialDecision.threshold` > the model's own prediction. Source is recorded (`explicit | deployment_rule | saved_decision | model_default`). "yes" = P(positive class) >= cut-off (same comparison as `runs/decision.py`).
- `favourable`: `yes` or `no`. For a "will default" model the favourable decision is `no` (approve). All metrics are in terms of the favourable outcome (approval).
- Per group: n, approved, approval rate + Wilson 95% CI, AIR = rate / reference rate (reference = highest-rate eligible group unless `reference_group` is given) + log-ratio CI, approval difference + Newcombe CI.
- Labelled (holdout, or production rows with an outcome): among those who should be approved: FNR (wrongly denied) and TPR; among those who should be denied: FPR (wrongly approved); equal opportunity difference = ref TPR - group TPR (ref = highest eligible TPR); FPR difference (ref = lowest eligible FPR), each with Newcombe CI. A cell needs >= 10 rows.
- Status per group and measure: `insufficient` (n < min group rows, default 30, or cell < 10), `ok`, `inconclusive` (point estimate past the limit but the CI still contains parity: noise), `flag` (past the limit and the CI excludes parity). Four-fifths: AIR < 0.80 and CI upper < 1.00 = flag; also `four_fifths_point` (plain point-estimate rule) is returned so an auditor can see both. Gap limit 0.10 (same as existing ok limit).
- Overall status of an attribute: flag > inconclusive > ok > insufficient.

## Groups
Dataset column (age banded automatically with `AGE_BANDS`, custom bins allowed), test-only column, or custom group: `{name, groups:[{label, all:[{column, op, value}]}]}`, ops `eq ne lt le gt ge in`, first matching group wins, the rest `(other)`. Max 5 attributes, 12 groups each.

## Test-only columns
`test_only = {data_source_id, id_column, join_column?, columns[]}`. The data source must be in the run's workspace. It is joined to the scored rows AFTER prediction (holdout: on `join_column` of the dataset, default = `id_column`; production: on the scored row `business_id`). Never added to the training or prediction frame, so it cannot influence the model. Duplicate ids in the source are refused (`fairness_test_only_duplicate_ids`); a low match rate is a warning (`test_only_low_match`), reported with `matched_rows` / `match_rate`.

## API (all under existing tags `runs` / `deployments`)
- `POST /runs/{run}/trials/{trial}/fairness/decision` (editor, shares the fairness rate limit): body `{columns[], custom_groups[], test_only?, favourable ("yes"|"no"), threshold?, use_deployment_rule?, positive_class?, reference_group?, min_group_rows?}`; stores on `trials.fairness_decision`, returns it.
- `GET .../fairness/decision` (viewer): stored result or null + the current cut-off candidates.
- `GET .../fairness/summary` (viewer): stable summary (below).
- `GET|PUT /deployments/{id}/fairness-monitor` (PUT admin): upserts the `ScheduledJob` of kind `fairness_check` (interval or cron, spec = columns, custom_groups, test_only, favourable, window_days, min_group_rows, min_rows).
- `POST /deployments/{id}/fairness-check` (admin): run now. `GET /deployments/{id}/fairness-checks`: history.
- New error codes (en+es): `fairness_test_only_not_found`, `fairness_test_only_column_missing`, `fairness_test_only_duplicate_ids`, `fairness_custom_group_invalid`, `fairness_no_decision_data`, `fairness_needs_yes_no_model`, `fairness_monitor_needs_columns`.
- Webhook event `fairness.flag` (+ email hook kind `fairness_flag`, "not_configured" until a mail module exists), fired when a check shows a flag key (attribute, group, measure) that the previous stored check did not have. Added to the allowed-events list.

## Production data (scheduled check)
Rows = latest `ScoredRow` per business id in the last `window_days` (default 30, max 20k) that have a `decision` and are not control rows. Protected columns come only from the test-only source joined on `business_id`. Outcomes = latest `PredictionOutcome` per id (value == positive class means "bad/yes"); rows without outcome are used for approval metrics only. Fewer than `min_rows` (default 100) joined rows: the tick is `skipped` with the reason, nothing stored.

## Data
Migration `d3a5c7e9b1f2` on head `f1a3c5e7b9d2` (single head; integration will re-chain): `trials.fairness_decision` JSON, table `fairness_checks` (id, workspace_id, deployment_id, trial_id, source `scheduled|manual`, status `ok|inconclusive|flag`, flags JSON, new_flags JSON, rows_scored, summary JSON, notifications JSON, created_at/updated_at). Reversible, batch-safe.

## Stable summary JSON (consumed by VALREPORT and EVIDENCE)
`schema = "mymlflow.fairness.summary"`, `schema_version = 1`, additive changes only (new keys may appear; existing keys keep type and meaning). Python entry point: `pycaret_server.fairness.summary.build_summary(db, trial)`; REST `GET /runs/{run_id}/trials/{trial_id}/fairness/summary`. A registered model version maps to its `trial_id`.
```
{
 "schema": "mymlflow.fairness.summary", "schema_version": 1, "generated_at": ISO,
 "model": {"trial_id","run_id","task","target"},
 "status": "flag"|"inconclusive"|"ok"|"insufficient"|"not_assessed",   // worst over the assessments present
 "assessments": {
  "group_parity":  null | {"computed_at","positive_class","rows_scored","attributes":[{"column","overall":"ok|review|risk|unknown","is_model_input"}]},
  "decision_level": null | {"computed_at","status","cutoff":{"source","threshold"},"favourable","positive_class","rows_scored",
                     "test_only":null|{"data_source_id","columns","matched_rows","match_rate"},
                     "attributes":[{"column","kind":"dataset|test_only|custom","status","reference_group",
                        "min_air","min_air_group","max_approval_difference","equal_opportunity_difference","fpr_difference","groups_compared","flags":[flag]}]},
  "monitoring": null | {"deployment_id","latest_check_at","status","checks_stored","history":[{"at","status","n_flags"}]}   // last 12
 },
 "flags": [flag],        // every flag of every assessment
 "advisory": [mitigation kinds],   // text only; nothing is applied
 "limitations": ["screening_not_legal_determination", ...]
}
flag = {"assessment","attribute","group","measure":"adverse_impact_ratio|equal_opportunity_difference|fpr_difference","value","ci_low","ci_high","status":"flag"}
```
Wording rule: "screening evidence, not a legal determination; helps you produce the evidence your regulator/auditor asks for". No claim of compliance with any regulator.

## UI
Fairness tab gets a second card "Fairness at the decision" under the existing analysis: cut-off line, favourable select, attribute picker incl. test-only data source + id column, result table with AIR, CI, status pills (HelpTips on AIR, four-fifths, equal opportunity, test-only, inconclusive). Deployment Monitor tab gets a "Fairness monitor" card (on/off, interval, last status, history list). en+es.

## Not built
Automatic reweighting / threshold application (none exists; advisory only). Per-workspace configurable limits. Intersectional groups beyond user-defined rules.

## Open questions
- Limits (0.80 / 0.10 / n >= 30 / cell >= 10) are screening defaults, not legal limits.
- Production protected attributes must be supplied by the customer as a test-only source; we never infer them.

## Round 2 additions (controller follow-ups)
- Custom-group UI: `CustomGroupsEditor` in the Fairness tab (name a grouping, groups with rules column/op/value, up to 5 groupings, 12 groups, 6 rules). New route `POST /runs/{run}/trials/{trial}/fairness/groups-preview` (viewer; body `custom_groups`, optional `test_only`, `min_group_rows`) returns, per grouping, the test rows in each group plus `(other)` and a `small` flag; nothing is stored. The monitor keeps only custom groups whose rules use test-only columns.
- Schedules page: `fairness_check` is listed with the label "Fairness check" / "Revisión de equidad", target = deployment, can be paused, run now and deleted. It is not offered in the new-schedule form (it needs the protected-columns file, so it is created from the Fairness tab, like the legacy drift snapshot). There are no per-kind icons on the page, so none was added.
