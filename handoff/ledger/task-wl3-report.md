# Task WL3 report (lessons batch L3)

Branch feat/studio-v2-wl3, commit ffba80aa. 7 lessons written (status: complete, updated 2026-11-22), 7 new diagrams in apps/learn/components/diagrams:
features/feature-engineering (CyclicalClock), features/pca (PcaAxes), features/feature-selection (FeatureFilters), supervised/regression-basics (RegressionResiduals), supervised/classification-basics (DecisionBoundary), supervised/loss-functions (LossBowl), supervised/regularization (RegularizationGeometry).
Length 1,250-1,630 words each (incl. frontmatter). All worked-example numbers computed with numpy (PCA eigenvalues, GD steps, residuals) or by hand and re-checked.

## Not verified (no node_modules in worktree; no build run as instructed)
- npm run catalogs / build / typecheck not run (gray-matter missing). KaTeX formulas and TSX diagrams unbuilt: controller should build once. Docs slugs and lesson links were checked manually against existing files.
- Diagram labels use SVG class tokens (accent-100/200 exist in tailwind config).

## Code-vs-spec notes
- feature_selection step uses ExtraTreesClassifier (classification only), threshold median, no parameters; lesson says to use it on classification pipelines.
- Ratio/interaction features are NOT catalog steps (only date_extraction, cyclical_encoding, text steps); lesson says so.
- Lasso and Elastic Net exist only in the regression catalog; ridge in both (Ridge Classifier); logistic regression has C, penalty, l1_ratio.
- PCA step does not scale; n_components default 2. Correlation removal drops the later column of a pair. Low-variance uses population variance (sklearn VarianceThreshold).
- Try-it for loss-functions assumes Runs > run > Leaderboard > candidate > Model card > "Estimator hyperparameters" (labels from runs.json); click path not exercised in the app.
- Lessons claim PCA/selection are refit inside each CV fold when in a pipeline (standard sklearn behaviour); not verified in engine code.
- Juice dataset described as Purchase = which of two brands (from spec); diamond sample = "Price regression" use case, but regression example numbers are illustrative, labelled.
