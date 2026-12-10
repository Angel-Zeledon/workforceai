# Task td4: Spanish translation of batch D4 (10 docs pages)

Status: done. Branch feat/studio-v2-td4 (worktree sv2-td4), HEAD aea28a4a.

Pages translated (apps/site/content/docs/es/, each stamped with sourceHash via scripts/i18n.mjs):
- tasks/classification, tasks/regression, tasks/clustering (commit 1b973aa6)
- tasks/anomaly-detection, tasks/time-series, modeling/preprocessing (commit ced6e788)
- modeling/algorithms, modeling/hyperparameters, modeling/metrics, modeling/cross-validation (commit aea28a4a)

Notes:
- Links kept as in the English source and as in the es exemplars (/docs/...).
- UI labels taken from apps/web/src/i18n/locales/es/*.json where present; algorithm names kept in English (no es equivalent found).
- The tab label "Raw" in the English clustering and anomaly pages was rendered as "Proyección" (no es UI label found).
- i18n status: the 10 D4 pages are up to date (0 stale). Build not run, per brief.
