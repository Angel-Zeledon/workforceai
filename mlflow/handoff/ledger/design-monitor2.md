# Design: production monitoring v2 + explainability for every model + Responsible AI (WAVE12-MONITOR2)

Branch feat/studio-v2-monitor2 (from int20 dc771df7). Migration `b8d4f2a6c1e9` after `f1a3c5e7b9d2` (single head).
Own implementation from the behaviour described in public docs of SageMaker Model Monitor/Clarify, Azure ML model
monitoring + Responsible AI dashboard, Vertex Model Monitoring, Databricks data profiling, DataRobot monitoring.
No code, text or UI copied. No new dependency (`shap` stays an optional engine extra, MIT, used only when present).

## What exists (checked) and how it is extended
| Piece | Where | Reuse |
|---|---|---|
| Input drift PSI / Cramer's V, pinned reference, DriftAlert with hysteresis | `drift_monitor.py`, `api/drift_alerts.py` | kept as is; v2 reuses its PSI maths (`_psi_categorical`, `_bucketize`) for the window series |
| Prediction logs (first 50 rows of request/response per call, record-keeping masks) | `PredictionLog`, `api/deployments.py::_execute_prediction` | the raw material of every window; `prediction_id = <request_id>:<index>` returned per row |
| Outcomes by business id for batch/scheduled lists | `PredictionOutcome`, `ScoredRow`, `action_monitor.py` | lists keep their page; v2 adds ground truth by prediction id for online calls (`monitor_ground_truth`) |
| AlertRule + MetricPoint + delivery (slack/email/webhook) | `api/monitoring.py`, `monitoring/delivery.py` | v2 alerts deliver through `deliver_fired_rule` (same channels, same destination checks); each window also writes `MetricPoint` rows (`m2:<metric>`) so the old charts/rules can read them |
| Guarded retrain (deployment_retrain schedule, RetrainDecision) | `retraining.py::start_retrain` | retrain hook of an alert rule calls it on the deployment's existing `deployment_retrain` schedule (never promotes by itself) |
| Scheduler (`ScheduledJob`, APScheduler) | `scheduler.py` | new job kind `model_monitor` (target = deployment) |
| Global explain (permutation importance, SHAP only for trees, 200 rows) | `runs/explain.py`, `trial.explain` | kept; v2 adds model-agnostic Shapley for any model |
| What-if (predict + occlusion reasons, ICE line of one row, grid search on <=3 features) | `whatif/engine.py`, `api/whatif.py` | v2 builds on its `Context` (profiles, typed frames, scoring); adds `/whatif/explain` and `/whatif/counterfactuals` |
| Fairness (group parity) on `trial.fairness` | `fairness/` | scorecard reads it through `rai/interfaces.py::fairness_summary` (uses FAIRNESS2 `fairness.summary.build_summary` when merged) |
| PDF writer without dependency | `model_report/pdfdoc.py` | scorecard PDF |
| Uplift (treatment effect from an experiment) | `api/uplift.py` | RAI shows the "treatment effect" note + link only when the run's data has treatment-like columns |

Parallel branches (not on the base): BACKTEST (one-off check on a new labelled file), REASONCODES (adverse-action
reasons), FAIRNESS2 (decision-level fairness, summary JSON), VALREPORT (validation report, PSI/CSI). Not duplicated:
- REASONCODES computes sampled permutation Shapley for adverse rows. `xai/shapley.py::explain_rows` is a general
  Shapley core (kernel / permutation / tree); integration can point reasoncodes at it (thin interface, noted).
- VALREPORT's "monitoring report" can read `monitor_windows` (prediction PSI, feature PSI, performance per window)
  via `monitor2.engine.window_series(db, deployment_id, granularity)`.
- FAIRNESS2 summary consumed through `rai/interfaces.py::fairness_summary(db, trial)`; falls back to `trial.fairness`.
- BACKTEST stays the one-off check; the monitoring page links to it when present (no code dependency).

## 1. Monitoring v2 (per deployment)
Config (`model_monitors`, one row per deployment, JSON `config`, plus cached `baseline` and alert `state`):
- `enabled`, `granularity` `hour|day|week`, `lookback_windows` (default 24/30/12, max 90).
- `baseline`: `{"kind": "training"}` (default: the model's holdout rows scored by the model) or
  `{"kind": "reference_window", "start", "end"}` (logged traffic between two instants).
- `label_delay_hours` (0..2160, default 0): a window's performance is `provisional` until `window_end + delay`;
  provisional windows are recomputed on every tick and never alert.
- `min_labelled` (default 30): fewer labelled rows -> performance `insufficient`.
- `segments`: up to 3 input columns (top 8 levels, numbers in baseline quartiles) for per-segment volume, prediction
  rate and performance.
- `custom_metrics`: up to 10 `{name, formula}` (see below).
- `rules`: up to 20 alert rules (see below).
- `explain_sample_rate` 0..0.2 (default 0) and `explain_max_per_day` (default 200): share of online rows whose
  explanation is computed in the background and stored (`prediction_explanations`); feeds attribution drift.

Window computation (`monitor2/engine.py::compute_window`), from the online logs (`source IS NULL`) of the window,
at most `monitor_max_logs_per_window` (5000) logs, rows = logged request/response samples:
- Prediction (output) drift: classification -> class shares + PSI + Jensen-Shannon distance over classes, and PSI of the
  positive-class score when probabilities exist; regression -> PSI + JS over baseline decile buckets, mean shift.
  Metrics `prediction_psi`, `prediction_js`, `score_psi`, `prediction_mean`.
- Input drift series: per-feature PSI against baseline buckets -> `feature_psi_max`, top features.
- Data quality on live requests: missing rate per feature vs baseline (`dq_missing_rate` = worst increase),
  out-of-range (numbers outside baseline min/max widened by 5% of the range) `dq_out_of_range_rate`, new categories
  (level never seen in the baseline; columns with <= 200 baseline levels) `dq_new_category_rate`, schema violations
  (a row missing an expected column, a non-number in a numeric column, an unknown column) `dq_schema_violation_rate`,
  failed calls `error_rate` (status=error logs / all logs), volume `predictions`.
- Performance once ground truth arrives: join `monitor_ground_truth.prediction_id` to `<request_id>:<index>` (or a
  caller id sent in `prediction_ids` with the predict call), labels observed any time later. Classification:
  `accuracy`, `precision`, `recall`, `f1` (positive class = decision rule's, else the second sorted class; macro for
  multiclass), `auc` (binary with probabilities), `log_loss`; regression: `mae`, `rmse`, `mape`, `r2`, `bias`.
  `label_coverage` = labelled / logged rows. Segments: per level n, prediction rate / mean, main metric.
- Feature attribution drift: baseline mean |phi| per feature (computed with the baseline, <= 60 rows, cost capped)
  vs mean |phi| of the window's stored explanations (>= 20 rows): `attribution_ndcg` (NDCG of the live ranking scored by
  baseline importance; 1 = same order) and `attribution_shift_max` (largest change of a feature's share of total
  attribution).
- Custom metrics: `custom:<name>`.
Stored in `monitor_windows` (unique deployment+granularity+start): flat `metrics` dict + detail JSON per family.
Each computed (non-provisional or not) window also upserts `MetricPoint` rows `m2:<metric>`.

Custom metric formulas: safe AST evaluator (no `eval`), <= 300 chars, <= 120 nodes. Outside a function, names are
window metrics (`accuracy`, `prediction_psi`, ...). Aggregates over logged rows: `count()`, `mean(x)`, `sum(x)`,
`min(x)`, `max(x)`, `median(x)`, `std(x)`, `quantile(x, q)`, `rate(cond)`, `missing(col)`; inside them names are
row columns: any input, `prediction`, `score`, `label` (labelled rows only). Operators `+ - * / %`, comparisons,
`and or not`, numbers, strings, `True/False/None`. Division by zero / no rows -> `null`.
Example: `rate(prediction == "yes") * mean(amount)`; `accuracy - 0.8`.

Alert rules: `{id, name, metric, comparator gt|gte|lt|lte, threshold, recovery_threshold?, breach_windows (1-10,
default 2), clear_windows (1-10, default 2), channels: [{kind slack|email|webhook, config}], retrain: bool,
enabled}`. Hysteresis: a rule opens after `breach_windows` consecutive closed windows past the threshold and resolves
after `clear_windows` consecutive windows on the safe side of `recovery_threshold` (default = threshold). A window
with no value (insufficient data, provisional performance) leaves the streaks unchanged. Each window is evaluated once
per rule (state per rule in `model_monitors.state`). Opening notifies every channel once (and the existing webhook
event `monitor.alert`); repeats bump `occurrences`. `retrain: true` calls `start_retrain` on the deployment's
`deployment_retrain` schedule (guarded: promotes only on a win); without one the alert records `retrain: no_schedule`.
Alerts: `monitor_alerts` (open | acknowledged | resolved).

Scheduling: enabling creates/updates a `ScheduledJob(kind="model_monitor", target_id=deployment)`
(hour -> every hour, day -> every 3 h, week -> every 12 h); "Run now" does the same synchronously.

## 2. Explainability for every model (`pycaret_server/xai/`)
- `shapley.py`: own KernelSHAP (Shapley-kernel weighted least squares with the efficiency constraint, exact
  enumeration when 2^M - 2 <= samples, otherwise paired sampling by coalition size, seeded), sampled permutation
  Shapley (antithetic), Tree SHAP through `shap` when installed, the estimator is a tree ensemble and the
  preprocessor's output columns map back to the raw inputs (else falls back to kernel; the response names the method
  used). Model output explained: P(class) (predicted class unless `class` given) or the regression value.
  Contributions on the raw input columns; `base_value + sum(contributions) = value` (exact for kernel/tree,
  sampling noise for permutation, reported as `additivity_gap`).
- Background: up to 30 holdout rows of the model's run (seeded), never logged traffic.
- Cost cap: `explain_max_evals` model rows (default 60k) and `explain_max_seconds` (8 s); kernel samples adapt to
  the budget (>= 2M+2), coded 422 `explain_too_costly` when even that does not fit, 504-like `explain_timeout`.
- `pdp.py`: partial dependence + ICE (up to 50 rows, 40 grid points, centred option), 2-way PDP grid (<= 12x12).
- `importance.py`: global mean |phi| over up to 60 holdout rows for any model (+ permutation importance from
  `trial.explain` when stored).
- Predict API: `{"rows": [...], "explain": true}` (or `?explain=true`) adds `explanation` to the first
  `explain_max_rows` (10) predictions + `explanation_info` {method, rows_explained, background_rows, truncated};
  never fails the prediction: problems come back as `explanation_error` {code, detail}. Not for anonymous callers of a
  public deployment (model-extraction oracle; `explain_not_for_public`). Counts against an evaluation cap
  `max_explained_rows_per_day` (2,000) -> `explanation_error.code = explain_daily_limit`.
- Production sampling: `explain_sample_rate` of a deployment's monitor config; chosen rows (deterministic hash of the
  prediction id) are explained in a background thread after the response and stored in `prediction_explanations`
  (capped per day). Listed by `GET /deployments/{id}/explanations`.

## 3. Responsible AI (per trained model, `pycaret_server/rai/`)
- Overview `GET /runs/{run}/trials/{trial}/rai`: task, features (changeable/immutable defaults from what-if column
  rules), holdout size, data balance, fairness summary (interface), uplift note, last scorecard facts.
- Error analysis `POST .../rai/error-analysis`: holdout rows (<= 5000) scored; error = misclassified (classification)
  or |error| above `error_threshold` (default: 75th percentile of |error|). A shallow decision tree (sklearn, depth 1-4,
  min leaf rows default max(20, 2%)) learns where errors concentrate on the raw inputs (categories one level per code;
  rules rendered as `region in {north, east}` / `income <= 31.5`). Returns nodes (n, errors, error_rate,
  error_coverage), cohorts = leaves sorted by error rate, overall error rate, and a heatmap of error rate for 1 or 2
  chosen features (numbers in up to 8 quantile bins, categories top 8 + other).
- Counterfactuals `POST .../rai/counterfactuals` (also `/whatif/counterfactuals` on trials and deployments): row,
  goal (class, or at_least/at_most/about a number), `immutable` features, `ranges` ({min,max} or {choices}),
  `max_changes` 1-5, `count` 1-5. Nearest feasible changes: (a) holdout rows the model already puts in the goal, ordered
  by distance on the changeable features, have their changeable values copied onto the row (immutable kept, ranges
  respected), then sparsified (revert features while the goal still holds) and numbers pulled back toward the original
  by bisection; (b) a one-feature grid like the what-if search. Diverse set (distinct changed-feature sets first),
  ranked by cost = normalised distance + 0.1 per changed feature. Protected and id-like columns are always immutable.
  Bounded by the what-if time/eval caps; `truncated` says when cut.
- What-if extension: `/whatif/explain` (Shapley for the current what-if row), `/whatif/counterfactuals`.
- Explanations for a model: `POST .../rai/explain` (rows or holdout sample indices), `POST .../rai/pdp`,
  `GET .../rai/importance`.
- Data balance: target class shares (or target distribution), per categorical input (<= 20 columns, top 8 levels) the
  share of rows and the positive rate / mean target, with a flag on protected-looking columns whose smallest group is
  under 5% or whose rate gap exceeds 0.2.
- Treatment effect: shown only when the run's data has treatment-like two-valued columns (uplift candidates): a note
  and a link to the run's Uplift page. No causal claim is made by RAI itself.
- Scorecard: `GET .../rai/scorecard.json` and `.../rai/scorecard.pdf?lang=en|es` (pdfdoc): model, performance
  (holdout metrics), fairness (interface), explanations (global importance top 10), error analysis (worst cohorts),
  data balance, production monitoring (latest windows + open alerts when the model is deployed), treatment-effect note,
  and what was not assessed. Fixed templates, no LLM.

## API (new tags `model-monitoring`, `explanations`, `responsible-ai`)
Monitoring (viewer reads, workspace writer writes, admin for config with channels/retrain):
- `GET /deployments/{id}/model-monitor` -> config (defaults when none), metric catalog, schedule, last run.
- `PUT /deployments/{id}/model-monitor` (admin) -> save config; schedules the job.
- `POST /deployments/{id}/model-monitor/run` (writer; rate 6/min) -> compute pending windows + evaluate rules.
- `GET /deployments/{id}/model-monitor/windows?granularity=&limit=` -> windows (newest last) with metrics + details.
- `GET /deployments/{id}/model-monitor/alerts?status=` ; `POST /monitor-alerts/{id}/acknowledge` (writer).
- `POST /deployments/{id}/model-monitor/validate-formula` -> parse a custom formula (errors coded).
- `POST /deployments/{id}/ground-truth` (writer or API key `write`) `{items: [{prediction_id, value, observed_at?}]}`
  <= 5000 per call; upsert by prediction id. `GET /deployments/{id}/ground-truth/summary`.
Explanations:
- predict `explain` flag (above); `POST /deployments/{id}/explain` (members; rows <= 10; nothing logged);
  `GET /deployments/{id}/explanations?limit=` (stored production sample).
Responsible AI (trial viewer; heavy POSTs rate limited `rate_limit_rai` 20/min, demo 6/min):
- `GET /runs/{run}/trials/{trial}/rai`, `POST .../rai/explain`, `POST .../rai/pdp`, `GET .../rai/importance`,
  `POST .../rai/error-analysis`, `POST .../rai/counterfactuals`, `GET .../rai/scorecard.json`, `GET .../rai/scorecard.pdf`.
- What-if: `POST /runs/{run}/trials/{trial}/whatif/explain|counterfactuals`, same under `/deployments/{id}/whatif`.

## Data (migration b8d4f2a6c1e9, reversible, SQLite + Postgres)
`model_monitors` (deployment unique, config, baseline, state, last_run_at/status/error),
`monitor_windows` (deployment, granularity, window_start/end, status closed|open, perf_status, n_logs, n_rows,
n_labelled, metrics, details JSON; unique deployment+granularity+start), `monitor_ground_truth` (deployment,
prediction_id, value, observed_at; unique deployment+prediction_id), `monitor_alerts`, `prediction_explanations`.

## UI (en + es, HelpTips <= 320 chars)
- Deployment > Monitor tab: new "Model monitoring" card on top: switch, window size, baseline, label delay,
  segments, explanation sampling; dashboard of small charts per family (prediction drift, data quality, performance with
  label coverage, attribution drift, custom metrics); open alerts with acknowledge; rule editor (metric, comparison,
  threshold, windows to open/close, channels, retrain); custom metric editor with "check formula"; "how to send ground
  truth" snippet; "Run now". Existing drift/outcomes/retraining cards stay below.
- Trial page: new tab "Responsible AI": overview + data balance, explanation of a row (bar chart of contributions),
  global importance (all models), PDP/ICE chart, error analysis (cohort list + tree path + heatmap), counterfactuals
  (immutable/range controls), treatment-effect note, scorecard PDF download.
- Test tab: "Explain" checkbox on the prediction tester.

## Limits (evaluation accounts get everything with caps)
`max_explained_rows_per_day` 2,000 (on-demand + sampled), schedule cadence >= 1 h (existing `min_schedule_seconds`),
rules 20, custom metrics 10, segments 3, ground truth 5,000 per call, 5,000 logs per window.

## Not done / open
- Tree SHAP mapping covers one-hot / passthrough names only; other encoders fall back to kernel (said in `method`).
- Performance for batch files/scheduled lists stays on the Outcomes card (business ids); online only here.
- Only the first 50 rows of a call are logged, so only they can be joined to ground truth (existing log cap).
- Causal inference beyond the uplift link (EconML-like) is not built.
- LLM narration of the scorecard: not in this wave.
