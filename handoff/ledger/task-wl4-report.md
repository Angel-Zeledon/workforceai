# Task WL4 report (L4 algorithm lessons)

Branch feat/studio-v2-wl4 (worktree .worktrees/sv2-wl4). 9 lessons, status: complete, ~880-1130 body words each:
linear-regression, logistic-regression, decision-trees, random-forests, gradient-boosting, support-vector-machines, k-nearest-neighbors, naive-bayes, neural-networks.

New diagrams (apps/learn/components/diagrams): LeastSquaresLine, SigmoidCurve, DecisionTreeSplits, ForestVote, BoostingStages, MarginDiagram, NeighborsDiagram, BayesBars, NetworkForward (labels as props).

Numbers: hand examples verified with scikit-learn (OLS/ridge/lasso, tree gini splits, boosting stumps, linear SVC, forward pass). Comparison tables use datasets/diabetes.csv (768 rows), 5-fold stratified CV, seed 42, accuracy, scikit-learn defaults; labelled as such. Logistic weights and the kNN/NB toy rows are labelled illustrative or computed by hand.

Verification: node_modules absent in both worktrees, so no build, no catalogs script, no KaTeX compile. Instead a Python check of frontmatter (3 quizzes, 4 options, answer range), prerequisites vs curriculum.json, docs slugs vs apps/site/content/docs/en, H2 order, diagram tags vs files, internal links, stray < { }. All passed. KaTeX not compiled: controller should confirm at integration (formulas use only standard macros).

Code vs spec discrepancies / notes:
- Spec says svm id covers "svm, rbfsvm": classification svm is SGDClassifier (hinge) with alpha/penalty/l1_ratio, not C; rbfsvm is SVC (C=1, gamma=auto, probability on). Lesson says so. Regression svm is "Support Vector Regression" (C, epsilon, shrinking).
- nb is Gaussian only; no naive Bayes for regression. Only tunable param var_smoothing.
- MLP tune space is hidden_layer_size_0..2, activation, alpha, learning_rate (not hidden_layer_sizes); torch_mlp/keras_mlp are optional (default hidden_layers "64,32").
- xgboost/lightgbm/catboost only appear when installed (catalogue behaviour). Lr regression has no tunable params.
- Try-it steps use UI labels "Model selection", "Train N algorithms", Automatic/Manual, algorithm display names from the engine containers.
- Lessons cannot link to docs pages inline (links are lesson-relative); docs cards come from frontmatter.
Skipped: nothing.
