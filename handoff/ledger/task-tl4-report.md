# Task tl4: Spanish translation of L4 algorithm lessons

- Branch: feat/studio-v2-tl4 (worktree C:/Users/Jahir/Documents/mymlflow/pycaret/.worktrees/sv2-tl4)
- Commit: 23c00b12de517b8808d0dcc484adfc6b9b171c22
- Pages: 9 (apps/learn/content/lessons/es/algorithms/)
  - linear-regression, logistic-regression, decision-trees, random-forests,
    gradient-boosting, support-vector-machines, k-nearest-neighbors,
    naive-bayes, neural-networks
- Stamped with `node scripts/i18n.mjs stamp algorithms/<slug>`. `status`: 11 es up to date (2 exemplars + 9), 0 stale.
- Structure parity checked against English: same H2 count (6) and same math/Figure element counts per file.
- Not run: `npm run build` / `npm run catalogs` (brief says do not build the sites).

Notes:
- The translation guide in the spec has no glossary section. Terms follow the existing es exemplars
  (Intuición, Visualízalo, La matemática, Ejemplo resuelto, Cómo lo hace mlflow, Errores comunes).
- Algorithm and product labels kept in English (Linear Regression, Random Forest Classifier, SVM - Radial Kernel, XGBoost, etc.).
- No lesson passed English label props to diagrams (LeastSquaresLine, SigmoidCurve, DecisionTreeSplits, ForestVote, BoostingStages, MarginDiagram, BayesBars, NetworkForward, NeighborsDiagram), so none needed translating.
- Glossary-free: no `PyCaret` or `GitHub` in the text.
