# Task 38 report: parameter help tooltips

Commits: engine (0fa299a4) + web (see git log on feat/studio-v2-t38).

## Engine
- ParameterCard gains long_description, valid_range, effect ({increase, decrease} | None); flows through to_dict and the server describe endpoint unchanged (describe tests pass).
- param_knowledge.py: ~55 name-keyed notes plus family overrides (alpha: NN/NB; gamma: trees/SVM; learning_rate, tol, max_iter, n_neighbors per family). effect_for(name, family).
- param_ranges.py: renders sklearn _parameter_constraints ("> 0", "integer >= 1", "one of: ..."), falls back to the docstring type line, else None.
- catalogue.py: docstring parser now also returns the cleaned first paragraph (RST roles/backticks stripped, capped at 700 chars) and the type line.
- Tests: packages/engine/tests/test_param_help.py (7), test_catalogue.py still green.

## Web
- ui/InfoTooltip.tsx: CircleHelp 14px button, aria-describedby -> role=tooltip, hover/focus open, Escape/blur/outside-tap close, touch tap toggles, portal + viewport flip/clamp, max 320px, dark mode.
- ParameterField: tooltip next to the name (What it is / Range / Effect); inline description line removed, "range a-b - default x" hint kept.
- Tests: ParameterField.test.tsx (4).

## Verification
engine catalogue + new tests 16 passed; server describe 5 passed; ruff clean; web typecheck, lint, 203 tests, build all green.

## Sample tooltips
[rf n_estimators]
What it is: The number of trees in the forest.
Range: Allowed: integer >= 1; Suggested search range 10 - 300; Default: 100
Increasing: Uses more trees, which usually makes predictions more stable and slightly more accurate, but training and predicting get slower and the model takes more memory. Gains flatten out after a while.
Decreasing: Uses fewer trees, so it trains and predicts faster, but results are noisier and can be less accurate.

[lr C]
What it is: Inverse of regularization strength; must be a positive float. Like in support vector machines, smaller values specify stronger regularization.
Range: Allowed: > 0; Suggested search range 0.001 - 10; Default: 1
Increasing: Trusts the training data more and fits it tightly. Good if the model is too simple, but it can overfit noise.
Decreasing: Applies stronger regularisation (a simpler, smoother model). Helps against overfitting, but too low underfits.

[knn n_neighbors]
What it is: Number of neighbors to use by default for kneighbors queries.
Range: Allowed: None or integer >= 1; Suggested search range 1 - 51; Default: 5
Increasing: Averages over more nearby rows, giving smoother, more stable predictions; too high blurs real patterns (underfitting).
Decreasing: Looks at fewer nearby rows, so predictions follow local detail closely but are noisy and can overfit.

## Release notes text (for the orchestrator to append)
- ADDED: Every model hyperparameter in the Algorithms step has a "?" tooltip explaining what it is, its allowed and suggested range, and what raising or lowering it does. ParameterCard gains long_description, valid_range and effect.
- INTERNAL: new pycaret.api.param_knowledge (plain-English effect notes) and param_ranges (sklearn constraint renderer).

## Concerns
- Range strings for multi-type params can be long (rf max_features: "None or one of: log2, sqrt or integer >= 1 or > 0 and <= 1").
- xgboost/lightgbm/catboost get no sklearn constraints; ranges come from docstring type lines only when simple, else null.
- Tooltip is not covered by a real-browser viewport test (jsdom has no layout); flip logic verified by reading only.

# Fix round 1

## Changes
1. Touch tap: InfoTooltip now opens on hover only for pointerType mouse (onPointerEnter/Leave), opens on focus only when the focus is not caused by a press, and click is the sole toggle for touch/pen. Test covers pointerDown(touch) -> mouseenter -> focus -> click (stays open), second tap closes.
2. Wrong notes: effect_for(name, family, class_name) resolves class override (may be None = no note), then family override, then name note. Class overrides added: PassiveAggressiveRegressor C; AutoARIMA/GBR/GBC/CBLOF/SOD/HBOS alpha -> none; HBOS/PCA/LinearRegression tol -> none; SOS eps -> none; Lars/LassoLars eps -> note; Huber epsilon (larger = less robust); MLP epsilon and SGD epsilon -> note; LDA/QDA tol -> note (rank threshold); OMP tol (residual stop); RANSAC min_samples (subset size); GPC kernel -> none; IForest max_features; BaseCdsDtForecaster/PolynomialTrendForecaster degree; SGD learning_rate (schedule); LR/SGD l1_ratio (elasticnet only). Removed the sloppy Linear-family learning_rate note. Audit script listed (param, class, model id, range, effect kind) for every covered name across all five registries; every row was reviewed after the fixes (remaining generic uses are correct for their estimators: Ada/GB learning_rate and n_estimators, pyod contamination/leaf_size/p/n_neighbors, kernel gamma/degree for SVC/SVR/OCSVM/KernelRidge/SpectralClustering, OPTICS/DBSCAN eps/min_samples).
3. valid_range: Hidden/random_state-style constraints ignored; any other unparsed constraint appends "other forms" (or yields None when nothing else is known, e.g. GPC kernel); hidden_layer_sizes -> "tuple of integers >= 1". Test via model_card.
4. effect now has kind: numeric {increase, decrease} | choice {options} | toggle {on, off} | note {text}. criterion, penalty, solver, kernel, weights, activation, linkage, class_weight, learning_rate (NN, SGD) are choices (options trimmed to the estimator's real options, natural order); fit_intercept, bootstrap are toggles; random_state is a note. UI renders Options / On / Off / Note sections.
Minors: multi-type range text ("None, a choice (sqrt, log2), an integer >= 1, or a fraction in (0, 1]"), natural option order, docstring fallback drops bare type words/None, long_description cut at a sentence boundary with trailing intro-colon sentence dropped and :math:/:py: roles stripped, real task passed into hyperparameter_cards, tooltip hides on scroll/resize, max-height + overflow-y-auto, Escape stopPropagation (capture), icon and section titles ink-500. Tests added: model_card cases for each correction, tree vs SVM gamma, covered_names() brief coverage, web blur / outside tap / missing valid_range / choice / toggle / note / touch.

## Commands and output
- uv run pytest packages/engine/tests/test_param_help.py packages/engine/tests/test_catalogue.py -q -> 24 passed
- uv run ruff check / format --check on touched Python -> clean
- cd apps/web: npm run typecheck, npm run lint -> clean; npm test (full) -> 208 passed, 1 failed (the new touch test: jsdom drops pointerType from fireEvent init; fixed with a createEvent helper); ParameterField.test.tsx rerun -> 10 passed.

# Fix round 2

## Changes
Factual corrections (each with a model_card test): QDA tol (only controls a warning, does not change predictions); solver notes are now estimator-specific (Ridge/RidgeClassifier: lbfgs needs positive=True, no l1/shrinkage text; LDA: svd/lsqr/eigen with shrinkage; LogisticRegression: per-solver penalty support incl. newton-cg with no penalty, saga all penalties; MLP: lbfgs/adam/sgd) and the shared solver map was removed; IForest bootstrap (with vs without replacement of max_samples rows); OPTICS eps (only cluster_method=dbscan); SpectralClustering gamma/degree/n_neighbors (clustering framing, no boundary/overfitting language); OCSVM kernel (one-class framing, no precomputed); KernelRidge kernel (linear is the default); "precomputed" removed from the shared kernel map.
Conditions: effects may carry `condition`, rendered by the UI as a muted "Only used when ...". Attached to: GBC/GBR tol, KernelRidge gamma/degree, SVC/SVR/OCSVM gamma/degree, OMP tol, ExtraTrees and RandomForest max_samples, MLP learning_rate/learning_rate_init/batch_size/epsilon, LDA tol, LogisticRegression/SGD l1_ratio, SGD epsilon, OPTICS eps, SpectralClustering gamma/degree/n_neighbors.
Docstring sweep ("only used / ignored if / only if / no effect" in every covered parameter's first paragraph across all registries) found, beyond the list you gave: RF max_samples (bootstrap), MLP learning_rate_init (sgd/adam) and epsilon (adam), SGD epsilon (loss), SGD l1_ratio (elasticnet), SpectralClustering gamma (affinity) and n_neighbors, OPTICS eps; LinearRegression tol (no effect on dense data, already no note) and GBR alpha (loss, already no note). All attached or already suppressed.
Minors: IForest max_features no "slower"; time-series degree warns about wild extrapolation from degree 2; choice maps with no known option list are dropped unless they are class/family specific (is_specific_effect); InfoTooltip clears its press state on pointercancel, blur and shortly after pointerup.

## Commands and output
- uv run pytest packages/engine/tests/test_param_help.py packages/engine/tests/test_catalogue.py -q -> 27 passed
- ruff check / format --check on touched Python -> clean
- npx vitest run src/components/ParameterField.test.tsx -> 13 passed; npm run typecheck, npm run lint -> clean

# Fix round 3

## Changes
A. LR newton-cholesky: no "binary only"; now "memory grows quickly with many columns". liblinear note says the one-class-against-the-rest multiclass handling is deprecated.
B. Conditions added: Ridge/RidgeClassifier tol and max_iter (solver is sparse_cg, lsqr, sag, saga or lbfgs; svd and cholesky ignore it; auto usually picks cholesky); DBSCAN p (metric is minkowski). The widened sweep (no impact / has no effect / is ignored / not used / only relevant / ignored) found nothing further: its hits were SVC/SVR/OCSVM/KernelRidge degree and KernelRidge gamma (conditions already attached), LinearRegression tol (already no note), SGD epsilon (attached) and DBSCAN min_samples (no condition in the text).
C. Regression wording: SVR kernel options (linear = straight-line/flat relationship, rbf = smooth curve), SVR and KernelRidge gamma/degree ("fitted curve"). A scan of every regression, time-series, clustering and anomaly effect for boundary/separate/class/decision wording found only these plus OCSVM, where one-class "boundary" is correct.
D. InfoTooltip: onPointerUp timer removed; press state is cleared by blur, pointercancel and the next pointerdown.
Minors: QDA tol (nearly constant or duplicated/collinear columns); LDA tol (near-zero directions, not individual columns); SGD epsilon names all three losses; Spectral gamma (isolated rows become tiny clusters); IForest max_samples (isolation-tree wording, ~256 is usually enough); SVC/SVR/OCSVM max_iter explain -1 = no limit.

## Commands and output
- uv run pytest packages/engine/tests/test_param_help.py packages/engine/tests/test_catalogue.py -q -> 28 passed
- ruff check / format on touched Python -> clean
- npx vitest run src/components/ParameterField.test.tsx -> 13 passed; npm run typecheck, npm run lint -> clean
