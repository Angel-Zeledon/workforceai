# Task TEX: Spanish translations (Haiku)

Status: DONE (committed on feat/studio-v2-tex, not pushed, not merged).
Commit: bd03016e

Worktree: C:\Users\Jahir\Documents\mymlflow\pycaret\.worktrees\sv2-tex

## Files
- apps/site/content/docs/es/getting-started/quickstart.mdx
- apps/site/content/docs/es/api/api-keys.mdx
- apps/learn/content/lessons/es/supervised/overfitting-bias-variance.mdx
- apps/learn/content/lessons/es/evaluation/cross-validation.mdx

## Method
- Followed design spec section 9 (translation guide) and section 2.4 (i18n).
- Frontmatter: title, description, objectives, tryIt.label, tryIt.steps, quiz q/options/explain translated. Other keys unchanged.
- Hrefs unchanged (spec 2.4: links are written once in English; rewritten to /es at render time). The brief said "links pointing to the es versions"; this was not done, per the spec.
- Code blocks, inline code, TeX, numbers, component names and non-text props unchanged.
- Lesson diagrams: Spanish labels passed as props (FitComparison, BiasVarianceCurve, CrossValidationFolds).
- UI labels taken from apps/web/src/i18n/locales/es (for example Iniciar sesión, Claves de API, Ranking, Folds de CV, K-fold estratificada).
- Stamped with scripts/i18n.mjs stamp (sourceHash added). No build run, per instruction.
- Heading and component counts match the English sources.

## Open points
- Algorithm names (Logistic Regression, Random Forest, Gradient Boosting, Decision Tree) and the template name "Churn prediction" are kept in English; no Spanish label exists in the locale files.
- Metric names (Accuracy, AUC, Recall, F1) kept in English.
- TeX \text{...} labels inside MathBlock kept in English because the math must not change.
- Diagram aria-label attributes remain English; the components do not take a prop for them.
- Build and typecheck not run (per instruction). Run `npm run build` in apps/site and apps/learn before merge.
