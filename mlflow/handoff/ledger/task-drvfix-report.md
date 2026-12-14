# drvfix report (BIZFIX-DRIVERS) - branch feat/studio-v2-drivers, worktree sv2-drivers

Base e1916533, final commit f8eaf2cc. Submitted drvfix-py1 (test_drivers.py + test_error_codes.py) and
drvfix-ci1 (ALL), awaiting controller. Not run on the VPS yet. The pure-analysis tests (not the HTTP
ones) were run locally as plain python calls: all 13 passed. No pytest, tsc or vitest was run locally.

## Findings -> changes

BA-P7 / H8 (a) comparison basis
- `compare.basis`: `auto` (default for last_period), `previous`, `year_ago`. trailing accepts `previous` (default) or `year_ago`.
- auto picks year_ago only when the data has 13 or more distinct months and reaches back to the start of the year-ago period; otherwise previous.
- Year-ago periods: month and quarter shift by 1 year; week shifts 364 days so weekdays line up; trailing shifts 364 days.
- When the basis is previous period, the same move a year earlier is checked: same direction and at least half the size gives `seasonality.repeats`, the warning `seasonal_repeat` and a narrated sentence.
- Saved summaries with no `basis` key now resolve as `auto`, so they switch to year-over-year once the data has 13 months. This is intended but changes their wording.

(b) ratio KPIs
- New `metric.agg = "ratio"`. `column` / `denominator`, or the mean of `column` per row when there is no denominator (average ticket). Margin % and conversion use two columns.
- Exact midpoint split per segment: `rate_effect = (w0+w1)/2 * (r1-r0)` and `mix_effect = (w1-w0) * ((r0+r1)/2 - mean total)`. Over a partition they add to the total change with no interaction leftover. Segments are ranked by rate + mix, and the waterfall closes.
- A segment missing on one side has all of its move counted as mix. A zero denominator on a side raises the coded error `drivers_ratio_denominator_zero` (en and es).

(c) price-volume-mix
- New optional config `pvm: {quantity, product}` on a `sum` metric. The result has `pvm` with price, volume, mix, new, lost and residual. They add to the revenue change, and the residual is the revenue of products with no quantity on either side. Without a product column, mix is 0.
- `describe_columns` now returns `quantity_columns` and `product_columns` hints, and the UI turns the bridge on by default when a quantity column exists.

(d) narration
- Every summary (template, LLM and the e-mail digest path) states the basis first: previous period, same period last year, or custom.
- The deterministic basis, bridge and seasonal sentences are added even to LLM text. The LLM facts include a `comparison` string, a "P" bridge fact and from_own_value / from_weight per ratio segment. The numbers check still applies.
- Numbers are all computed by the analysis. The LLM only narrates.

## Commits
- c087ae67 analysis, narrative and tests (basis, ratio, PVM, narration)
- 72ffcb87 test fixtures: full months
- 53314f1e coded error (en/es), API docs (docs/api/README.md), OpenAPI description
- f8eaf2cc web: "Compare with" select, "Measure it as" and bridge selects in Advanced, basis line, bridge card, rate/mix columns, seasonal warning, HelpTips and en/es strings, vitest

## Tests
- services/api/tests/test_drivers.py, new (known answers): January against January gives -10 % where against December it would give -70 %; auto stays on the previous period under 13 months; seasonal repeat flagged (-66.7 % last year); week and trailing year-ago alignment; basis text in en and es.
- Ratio: every segment's ticket rises (10->11 and 30->31) while the average falls 26->15. rate +1.0, mix -12.0, sum equals the change. Margin is the ratio of sums (14 %), not the mean of row ratios. Zero denominator is coded.
- PVM: planted A/B/C/D case gives price +120, volume -300, mix -300, new +500, lost -100, residual 0 (total -80). A product with revenue but no quantity gives residual 60. No product column means mix 0.
- Config validation cases in test_ratio_config_is_validated. test_error_codes covers the new code.
- apps/web: drivers.helpers.test.ts (basis, ratio, pvm config) and DriversPanel.test.tsx (basis line, bridge card, rate/mix columns, Compare-with select). One thing to watch: the combobox query `/⟦Compare with⟧/`.

## Open questions for the owner
1. Should saved summaries keep the old previous-period behaviour (pin `basis: previous` on existing rows by migration), or follow the new default? I left the new default.
2. Business days and holidays (H8 last bullet) are not done: it needs the H7 calendar, which is not in this branch.
3. Budget comparison is not done.
4. The PVM bridge is on by default in the UI when a column named like quantity/units/unidades exists. It stays off otherwise.
