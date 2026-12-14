# D4 report: tasks and modeling reference

Branch feat/studio-v2-wd4, commit 75e2a187. 10 pages done (status: complete), English only.

Pages: tasks/classification, regression, clustering, anomaly-detection, time-series; modeling/preprocessing, algorithms, hyperparameters, cross-validation, metrics.

## Checks
- No TODO/brief markers, no banned words. All `lessons:` slugs exist; all internal /docs links point to existing pages.
- `npm run catalogs` could not run (apps/learn has no node_modules); checked manually. No build run, per brief.

## Discrepancies / notes for the controller
1. Clustering and anomaly runs produce no leaderboard metrics (`create_model` returns metrics=None; `_cv_mean_metrics` gives {}), although the engine defines Silhouette/CH/Davies-Bouldin. Spec outlines "Choosing the number of clusters" and a clustering metrics section; documented as plots-based judging with a Note.
2. Model library Enabled toggles are not enforced by training (UI notice says so); documented as a Warning. The v1 notice in models.json is stale-looking English with "V2" wording.
3. Studio has no control for hold-out share; the 70/30 default is the engine default (train_size 0.7). Stated as "by default".
4. Pipeline Studio New pipeline dialog lists only CSV sources (known W-FIX1); noted on each task page.
5. Tuning only for classification and regression; Bayesian needs optional optuna.
6. Extras names (pip extras) deliberately not quoted; described as "optional components on the server".
7. The in-app anomaly contamination default was not verified (detector defaults come from the library); page gives no default value.
8. Spec lists model-library page source `apps/web AlgorithmsStep`; the Model library actually lives in Settings > General (AdminWorkspace).
9. Time-series seasonal models (snaive, stlf and others) are absent when the seasonal period is 1.

## Skipped
No screenshots added. Spanish untouched.
