# Task CHARTS report (branch feat/studio-v2-charts, final commit ed461c46)

Built: Charts tab (run page and pipeline Results step) with one chart kind for every successful model (name, recipe chip, rank, main metric, best trophy, enlarge dialog, link to model); per-row quick charts in the ranking; API caching for every task, per-user rate limit on cache misses, render concurrency cap, coded reasons for charts that cannot be made. Design: design-charts.md.

Tests (VPS, final commit): vitest ALL 196 files / 1763 tests passed, tsc 0, eslint 0; pytest test_plots_endpoints 17 passed, test_time_series_plots 6 passed, test_error_codes 7 passed.

Merged feat/studio-v2-polish (conflicts in RunResults.tsx sticky cell and both runs.json resolved) and feat/studio-v2-int7.

Not verified: no visual check in a browser (light/dark, 375 px); not run against a real 30-model run. Learning/elbow/silhouette curves and data-only charts are deliberately not in the grid.
Owner decisions: cached figures (holdout predictions) live in plot-cache and are purged with the trial; defaults 300 renders / 10 min per user, 3 concurrent renders, wait 45 s then 503 (settings rate_limit_trial_plots*, plot_render_*). Cache is not invalidated if a data source file is replaced under the same id.

## Follow-up: controller must-fix (final commit 4ad65376)
- render_trial_plot reads run/trial values, then closes the request session before the rate limit, the slot wait and the render; `_render_trial_envelope` takes plain values and opens its own short session only to read the frame.
- Slot wait is now 2 s (`plot_render_wait_seconds`), then 503 `chart_renderer_busy_try_again` with Retry-After; per-user in-flight cap `plot_render_per_user` = 2 besides the global 3.
- Browser: `fetchChart` retries a 503 up to 5 times with exponential, jittered back-off (waiting outside the queue), still 3 requests in flight.
- Tests: per-user cap, burst of uncached requests above the cap gets 503 quickly while the first render proceeds and holds no pooled connection at the slot, back-off unit tests.
- Verification (lane 1): pytest test_plots_endpoints 19 passed, test_time_series_plots 6 passed, test_error_codes 7 passed; vitest ALL 196 files / 1767 tests passed, tsc 0, eslint 0.
