# WL2 report (lessons batch L2)

Branch feat/studio-v2-wl2, commit 46199b43. 8 lessons written (status: complete, updated 2026-11-22), 3 quiz questions each, 862-1,050 words of body each:
data/outliers, data/data-leakage, data/train-test-split, data/imbalanced-data, features/scaling, features/encoding, features/imputation, features/transformations.

8 new diagrams in apps/learn/components/diagrams: OutlierFences, LeakageFlow, DataSplitBar, ClassImbalanceBars, ScalingNumberLines, EncodingTable, ImputationShrink, SkewTransform (labels as props).

Verification: no build (per brief). `scripts/sync-catalogs.mjs` could not run (apps/learn has no node_modules in this worktree). Manually checked: prerequisites and in-lesson links resolve to existing lessons; docs slugs exist in apps/site/content/docs/en. Worked-example numbers computed with NumPy/scikit-learn/SciPy. Controller should run `npm run build && npm run catalogs` at integration (KaTeX formulas and SVGs not compiled).

## Code-vs-spec discrepancies and gaps
- Imputation: the step has no missing-indicator option (spec objective mentions it); lesson teaches it as a concept and says mlflow does not add the flag.
- Transformations: no binning step and no non-time-series target transform in Pipeline Studio; lesson says so. Target transforms exist only for time-series (step note in studio.json).
- Imbalanced data: no resampling/SMOTE step; class_weight exists only as an algorithm hyperparameter (param_knowledge). Threshold Sweep plot exists.
- Encoding: engine step description for Ordinal/Label says "in the order they're first seen", but OrdinalEncoder sorts categories alphabetically; lesson documents sorted order. Suggest fixing the step description.
- Train/test split: the Train / test split slider (default 70%) lives only in the quick train wizard (experiments/new); Pipeline Studio's Model selection has CV only. The spec try-it hint for splitting was adapted accordingly.
- Outliers: Outlier Treatment step supports clip only; row removal is the wizard "Remove outliers" toggle (isolation forest, off by default).
- Leakage UI path: Data > Explore > Quality tab (Target leakage card), threshold 0.80, min 20 rows.

## Skipped
Nothing. Spanish files, nav and components untouched.
