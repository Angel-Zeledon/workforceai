# Task IMPACT report (branch feat/studio-v2-impact, worktree sv2-impact)

## What shipped
- API `GET /runs/{run}/trials/{trial}/impact[?positive_class=]` (`api/impact.py`, aggregates in `runs/impact.py`).
  Viewer access (same as the trial). Returns counts only: classification = TP/FP at 101 thresholds + n_pos/n_neg +
  the run's baseline model counts; regression / time series = sums of over/under error (model and mean / naive baseline).
  Bounded to 50,000 holdout rows (sampled, `rows_scored` vs `rows_total`). 422 codes: `impact_not_available_for_task`
  (clustering, anomaly), `impact_needs_probabilities`, `impact_unknown_class`. Binary default positive = last class;
  multiclass = rarest class, one-vs-rest via `positive_class`.
- my-state key pattern extended with `impact:<id>` (<=40 chars of `[A-Za-z0-9_-]`); one key per user + pipeline
  (experiment id when the run has no pipeline). Draft eviction untouched (only `draft:`).
- Web: `components/impact/` (math, state hook, chart, panel, best-model line, export). Tab "Impact"/"Impacto" in
  `TrialView` (so it covers trial detail and the pipeline Results model view), `ImpactLine` on the best-model card.
  HelpTip on every input with an example, en+es, Intl currency, SVG chart with title/desc, table, phone grid.
- Math is client-side (instant, no request per keystroke): net = N*p*TPR*(sV+M-C) - N*(1-p)*FPR*C - N*p*M.
  References: do nothing, act on everyone, baseline model. Range: Wilson 95% on TPR and FPR, extremes at rectangle
  corners (exact, since net is linear). Regression: normal approx from sums (variance from squared sums).
  Warnings: holdout < 200, < 30 positives or negatives, range wider than estimate.
- Export: copy text, CSV (summary + curve). PNG not done.
- Threshold is shown as recommendation only; no serving change.

## Tests
- `tests/test_impact_math.py` (hand-computed), `tests/test_impact_api.py` (real run: counts, class switch, viewer 200,
  outsider 403/404, anonymous 401), `tests/test_project_state.py` (impact key), `test_error_codes.py` passes.
- Web: `impactMath.test.ts` (hand-computed: 6300 / -2000 / 5000, Wilson 5/10, error costs), `ImpactPanel.test.tsx`.

## Not covered / notes
- Regression and time-series API path has no end-to-end API test (only the aggregate math is unit tested).
- The saving range for error tasks is conservative (model worst vs baseline best) because paired variance is not in the sums.
- Prevalence in production is assumed equal to the holdout's.
