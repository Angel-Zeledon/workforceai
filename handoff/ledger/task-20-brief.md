## Task 20: Baseline model in every comparison (API)

**Do:** Every compare run (including `model_selection.models` runs) adds one
extra trial `baseline` using `DummyClassifier(strategy="most_frequent")` /
`DummyRegressor(strategy="mean")` through the same create path, flagged
`is_baseline` on the Trial (migration), excluded from "best model" selection
and from promote, included in leaderboards. Not added for clustering /
anomaly / time series. Tests.
**Depends on:** Task 2.

