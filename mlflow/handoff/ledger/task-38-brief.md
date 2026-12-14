## Task 38: Parameter help tooltips ("?" next to every hyperparameter)

**Owner request (2026-11-11):** every model-parameter input gets a small
circled "?" that, on hover (and keyboard focus), explains (1) what the
parameter is, (2) within what range its value should move, and (3) what
increasing or decreasing it does.

**Do:**
1. Engine (`packages/engine/pycaret/api/`): extend `ParameterCard` with
   `long_description: str` (the full first paragraph of the estimator's
   numpydoc parameter entry, cleaned of RST markup — not only the first
   sentence), `valid_range: str | None` (the allowed domain when derivable,
   e.g. "> 0", "0 – 1", "integer ≥ 1", or the enum choices; from the
   docstring's type line or sklearn's `_parameter_constraints` when the
   estimator has it — prefer `_parameter_constraints`), and
   `effect: {increase: str, decrease: str} | None`.
2. New module `packages/engine/pycaret/api/param_knowledge.py`: deterministic,
   hand-written effect notes keyed by **parameter name** (shared across
   models), with optional per-family overrides where the meaning differs
   (e.g. `alpha` in linear models vs. `alpha` in MLP). Cover at least these
   names: n_estimators, max_depth, min_samples_split, min_samples_leaf,
   max_features, max_leaf_nodes, min_impurity_decrease, ccp_alpha, bootstrap,
   max_samples, criterion, learning_rate, subsample, colsample_bytree,
   num_leaves, min_child_samples, min_child_weight, reg_alpha, reg_lambda,
   gamma (trees) / gamma (SVM kernel), C, alpha, l1_ratio, penalty,
   fit_intercept, tol, max_iter, solver, kernel, degree, epsilon,
   n_neighbors, weights, p, leaf_size, var_smoothing, hidden_layer_sizes,
   activation, learning_rate_init, batch_size, n_clusters, eps,
   min_samples (DBSCAN), linkage, contamination, class_weight, random_state.
   Each note: one or two plain-English sentences for "Increasing…" and
   "Decreasing…", written for users who don't know ML (mention the
   overfitting/underfitting and speed trade-off where relevant). Parameters
   not covered get `effect = None` (the UI then shows only what/range).
   This is a knowledge base of meanings, not a list of models or parameters:
   which parameters appear still comes entirely from the engine registries.
3. Server: `GET /describe/models/{id}` already serialises ParameterCard —
   confirm the new fields flow through.
4. Web (`apps/web`): a reusable `InfoTooltip` component in
   `src/components/ui/` — lucide `CircleHelp` 14px, muted, next to every
   parameter name in `ParameterField`; opens on hover AND keyboard focus
   (button with aria-describedby → tooltip role="tooltip"), closes on Escape
   and blur, positioned to stay inside the viewport (flip above/below), max
   width ~320px, works in dark mode and on touch (tap toggles). Content
   sections: **What it is** (long_description), **Range** (valid_range, plus
   "Suggested search range a – b" from minimum/maximum when present, plus
   the default), **Effect** ("Increasing: …" / "Decreasing: …" when present).
   Remove the now-redundant inline description line if it duplicates the
   tooltip, keeping the one-line hint (range · default) visible.
5. Tests: engine — rf n_estimators has an effect note and a valid_range;
   a parameter without a note gets effect None; long_description longer than
   the first sentence for a multi-sentence docstring. Web — tooltip opens on
   hover and focus, shows the three sections, closes on Escape; a param
   without effect shows no Effect section.
6. Release-notes text in the report (do not edit docs/revamp).

**Depends on:** Tasks 1, 5 (both merged).
