# Batch L6 report (ensembles and unsupervised)

Branch feat/studio-v2-wl6, commit 203cc489. 8 lessons (English) complete, status: complete, 3-question quizzes.
Pages: ensembles/{why-ensembles-work,bagging,boosting,blending-and-stacking}, unsupervised/{clustering,evaluating-clusters,anomaly-detection,dimensionality-reduction}.
New diagrams (apps/learn/components/diagrams): EnsembleAveraging, BootstrapBagging, BoostingSequence, StackingFlow, KMeansClusters, SilhouetteIllustration, IsolationPath, EmbeddingComparison.

## Not verified (needs controller build)
- No build, typecheck or `npm run catalogs` run: apps/learn has no node_modules (sync-catalogs failed on missing module). Frontmatter, 3-quiz shape, H2 order and internal lesson links were checked with a Python script. Diagram TSX and KaTeX are unbuilt; please build.
- Body docs links were removed (only frontmatter `docs:` links) since /docs/... is another origin.

## Code vs spec facts
- Bagging/boosting UI path is Improve > Ensemble > Method (Bagging|Boosting) > "Start bagging/boosting"; only a base-estimator count is exposed (hint text), not other params. Tryit steps rewritten accordingly.
- Blend/stack: 2-10 members, classification and regression only, no nesting, "Combine..." bar with Blend/Stack; soft blocked when a model lacks probabilities; Auto voting exists in the trial-actions dialog. Meta-learners as in spec (lr, rf, dt / lr, ridge, rf).
- 2-D embedding plot: engine supports pca (default), tsne, umap only if umap-learn installed; I did not verify the UI exposes a method selector, so lessons only claim the engine capability.
- Anomaly "contamination" is in hyperparameter help text; no dedicated UI label verified.
- "Silhouette score" plot (silhouette_curve) described as score across numbers of clusters: inferred from the id, not confirmed.
- Tryit step labels for PCA ("Dimensionality" group, "Add PCA") come from catalog i18n; the New pipeline > Task: Anomaly detection click path is taken from the stub and unverified.
- Worked-example numbers are computed by hand (checked in Python for silhouette, c(256)); stacking coefficients and the t-SNE/PCA eigenvalues are labelled illustrative.
