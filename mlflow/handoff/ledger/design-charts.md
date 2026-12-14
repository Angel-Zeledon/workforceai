# Design: charts of every model (CHARTS)

What: a Charts view in Results (run page and pipeline Results step, tab next to Compare) showing one chart kind for every successful model of a run, plus a per-row quick view in the ranking.

API (no new route): `GET /runs/{run}/trials/{trial}/plots/{kind}` now
- caches every task's rendered figure per (trial, kind) under `artifact_dir/plot-cache/<trial>/` (was anomaly only). Trials are immutable, key carries the artifact sha256 (+ row cap for anomaly), never invalidated; purged with the trial; total size still capped by `plot_cache_max_bytes`. Theme and language are not part of the key: figures are JSON, colours/locale are applied in the browser.
- rate limit per user on renders that miss the cache only: `rate_limit_trial_plots` (300) per `..._window_seconds` (600). Cache hits are free.
- `plot_render_concurrency` (3) renders at once; others wait up to `plot_render_wait_seconds` (45) then 503 `chart_renderer_busy_try_again`.
- Any engine exception becomes coded 400 `could_not_compute_the_kind_plot_exc`; binary-only kinds on a multiclass target give `plot_kind_needs_two_classes`. Existing anomaly row cap kept.

UI (new components in `components/charts/`): kind picker (`?kind=`), responsive grid (1 col on phone), card = name + recipe chip + rank + main metric + best trophy, enlarge dialog, link to model. Lazy: fetch only once a card was near the viewport, figure drawn only while near; browser-wide cap of 3 requests in flight. Error card = one line with the reason + retry. Alt text "<chart> of <model>". Row quick view: bar-chart button in each ranking row expands a chart picker inline.

Kinds offered per task exclude charts identical for all models (class_distribution, decomposition, acf, pacf) and ones that refit (learning, elbow, silhouette curves).

Open questions: cache holds row-level holdout predictions (same sensitivity as the existing anomaly cache, purged with trial); a cache entry is not invalidated if a data source file is replaced under the same id.
