# WAVE12-MONITOR2 report

Branch `feat/studio-v2-monitor2` (from int20 dc771df7), worktree `.worktrees/sv2-monitor2`.
Commits: `f48a01c3` (WIP, all of the work), `e6589c03` (ground-truth fix and API tests), then a WIP commit of the web tests. The session was wrapped up early at the coordinator's request. Design: `design-monitor2.md`.

**Tests:** none were run (pytest 0, vitest 0), per the owner's rule. Only static checks ran on the 77 changed or new files:
- ast.parse;
- json.load of the locales;
- the control-character scan;
- pyflakes on the new backend modules and tests.

All passed. No VPS runs.

## DONE (backend, complete)
- **Migration `b8d4f2a6c1e9`** follows f1a3c5e7b9d2, so there is a single head. It adds 5 tables:
  - model_monitors
  - monitor_windows
  - monitor_alerts
  - monitor_ground_truth
  - prediction_explanations
- **`monitor2/` (monitoring engine)**
  - `stats`: PSI and JS drift; data quality (missing, out-of-range, type and schema violations, new categories); NDCG for attribution drift.
  - `formula`: custom metrics on a safe AST with aggregates.
  - `config`: validation with bounded settings.
  - `metrics`: classification and regression metrics, with `label_key`.
  - `engine`: hourly, daily or weekly windows; training-holdout or reference-window baseline; labels joined by prediction id with a label delay (final, provisional or insufficient); segments; closed windows mirrored as `m2:*` MetricPoints.
  - `alerts`: hysteresis using breach, clear and recovery thresholds; channels through `deliver_fired_rule`; a `monitor.alert` webhook; a retrain hook through the `deployment_retrain` schedule.
- **Scheduler:** new job kind `model_monitor`.
- **`xai/` (explanations)**
  - KernelSHAP: exact by enumeration, or paired sampling plus constrained weighted least squares.
  - Permutation SHAP, and Tree SHAP through the optional `shap`.
  - PDP and ICE (1D, 2D, centered), global importance.
  - Budget caps on evaluations and seconds.
  - Sampled production explanations, deterministic by hashing the prediction id.
- **Predict changes**
  - `explain=true` on predict, with a cost cap.
  - A daily cap on explained rows (`require_explained_rows`; evaluation accounts get 2000 a day).
  - `prediction_ids` on predict.
- **`rai/` (responsible AI)**
  - Error analysis: a tree of error cohorts plus a heatmap.
  - Counterfactuals: inputs can be marked immutable or limited to a range; diverse results; sparsified to the fewest changes; bounded search.
  - Data balance.
  - Uplift note: a pointer to `/runs/{id}/uplift` (nothing duplicated).
  - Scorecard JSON and PDF, in en and es.
  - Thin interfaces to fairness, valreport and reasoncodes.
- **Routes**
  - `api/model_monitor.py`: config, run, windows, alerts and acknowledge, validate-formula, ground-truth and its summary, explanations, explain.
  - `api/rai.py`: overview, explain, pdp, importance, error-analysis, counterfactuals, scorecard.json and scorecard.pdf.
  - What-if explain and counterfactuals extensions.
  - OpenAPI tags `model-monitoring`, `explanations` and `responsible-ai`.
- **Error strings:** 44 error codes in `errors.json`, en and es.
- **Docs:** en+es (model-monitoring.mdx, responsible-ai.mdx, nav, MCP server tables).
- **Client methods:** `packages/sdk-python` resources, with respx tests.
- **MCP:** 6 MCP read tools, with tests.
- **Release notes:** a block appended at the end of `docs/revamp/release_notes_pycaret4.md`.
- **Unit tests written (not run):**
  - `test_xai_shapley.py`
  - `test_monitor2_engine.py`
  - `test_rai_units.py`

## NOT DONE / NOT VERIFIED
- **Web UI (WIP, partly written).** A Sonnet agent was still working when the session wrapped up. What was committed is partial:
  - api clients `modelMonitor.ts` and `rai.ts`;
  - components `modelmonitor/` and `rai/`;
  - edits to DeploymentDetail, TrialDetail, WhatIfPanel and PredictTester.

  `es/rai.json` and the vitest files exist as of `e80dd11b`, and the web agent may still be adding files after it. No typecheck or vitest was run. The UI may not compile.
- **API integration tests:** committed in `e6589c03`, 50 tests, not run.
  - `_monitor_kit.py`
  - `test_model_monitor_api.py`
  - `test_explain_api.py`
  - `test_rai_api.py`
- **Bug found by those tests and fixed:** a ground-truth item without `observed_at` hit the non-nullable column and returned a 500. It now defaults to the current time.
- **Contract doubts the test agent raised:**
  - `deployments/explain` drops unknown row keys, while `rai/explain` returns 422 for them.
  - `rai._explain` returns `explain_too_many_rows` for a bad `sample_indexes`, which is a misleading code.
  - The overview and scorecard tests assume fairness shows as `not_assessed`, because the fairness summary module is not in this branch.
  - **Uncommitted files may appear.** Both agents could not be stopped from this agent, so they may write files after `f48a01c3` and leave the worktree dirty. The main session should stop them, then commit or discard their output.
- **Nothing was executed.** That covers pytest, vitest, the migration upgrade, PDF rendering and the numeric assumptions in the unit tests. Expect some fixes on the first real run.
- **Contract points the docs agent flagged:**
  - The scorecard.pdf `lang` default is `es` in the API but `en` in the client.
  - The explain and RAI rate limits differ.
  - `goal` must be an object.
  - Ground-truth `rejected_indexes` count from the start of each call (each chunk when the client splits a large batch).

## Decisions for the owner
- **No new dependencies.** `shap` (MIT) stays optional and is only used for Tree SHAP when it is installed.
- **Daily cap on explained rows:** evaluation accounts get 2000 a day; other accounts have no limit. It applies to predict `explain=true`, the explain routes and the sample.
- **Production sampling:** at most 20% of rows and 2000 explained rows a day per monitor (default 200).
- **Baseline fallback:** if the training holdout is unavailable, the baseline is the first week of traffic, marked as a fallback.

## Final state (wrap-up)
- Last commit `e80dd11b`; the sv2-monitor2 worktree was clean when this was written.
- **Web UI DONE (written, not verified):**
  - Model monitoring card on the deployment Monitor tab: settings, dashboard with SVG charts, alerts, rules, custom metrics, real answers.
  - Responsible AI tab on the trial page.
  - What-if cards: "Explain this prediction" and "Counterfactual examples".
  - "Explain" checkbox in the predict tester.
  - i18n namespaces `modelmonitor` and `rai` in en+es, plus HelpTips.
  - Vitest files.
- **Web UI NOT DONE:**
  - Typecheck, lint, vitest and the 375 px check were not run (no node_modules).
  - The web agent was resumed by the harness after the wrap-up. Any file it writes after `e80dd11b` is uncommitted.
- **UI-reported mismatches:**
  - The uplift `route` is not a web route; the panel opens the trial tab instead.
  - The monitoring settings response lists no model inputs, so segment choices come from the endpoint `columns`.
