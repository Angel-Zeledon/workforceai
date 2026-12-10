# DOCSFOUND — docs on mlflow.es + learning.mlflow.es (Phase 1) — report

Status: **DONE_WITH_CONCERNS** (concerns at the end). Branch `feat/studio-v2-docs`
(worktree `.worktrees/sv2-docs`), not pushed, not merged.

## Commits

- `a5daf8a0` feat(site): MDX docs at /docs and /es/docs with search, TOC, tabs, callouts (+ 63 docs stubs, 2 complete pages, in-app "Deploy on PyCaret" -> "Deploy on mlflow")
- `15682af0` merge `feat/studio-v2` (light-only landing, stacked ml/flow icons)
- `1fbb71f7` feat(learn): apps/learn, curriculum, 66 lessons (2 complete), spec, ADR, release notes
- `a75869f5` build(infra): learn service, Dockerfile.learn, Caddy host, deploy notes

## What exists now

**Docs (`apps/site`)** — `/docs/...` (en) and `/es/docs/...` (es, English fallback with
notice + `noindex`). Sidebar from `lib/docs/nav.ts` (12 sections, 65 pages), per-page
"On this page" with scroll-spy, breadcrumbs, prev/next, client search over static
`/search/docs-<locale>.json` (Ctrl K), Shiki code blocks + copy, Note/Tip/Warning,
Tabs (group-synced: Python SDK / curl / MCP), Steps, Screenshot slots (placeholder until
the PNG exists), Cards, Endpoint, Kbd/Badge, "Learn the theory" cards to lessons.
Canonical, hreflang, OG and robots per page; sitemap lists written pages only.
Header/footer: Docs + Learn links, EN/ES switch on docs pages, labels localised.
Light mode only.

**Learning (`apps/learn`, learning.mlflow.es)** — static export, same brand, light only,
`/` and `/es/`. 13 modules / 66 lessons; home with per-module progress, module pages,
lesson template (objectives, prerequisites, Intuition / Picture it / The math / Worked
example / Common mistakes, Try it in mlflow -> `app.mlflow.es/go/<section>`, Read in the
docs, 3-question client quiz, Mark done, next lesson). KaTeX at build time
(`<M tex>`, `<MathBlock tex>`), diagrams = one SVG component per file (index generated),
progress in localStorage with try/catch. Scripts: `i18n.mjs status|stamp`,
`sync-catalogs.mjs` (cross-site titles + broken-link check: 0 broken),
`check-shared.mjs` (MDX kit identical in both apps: in sync).

**Exemplars (complete, checked against code):** docs `getting-started/quickstart`
(Churn prediction use case -> train 3 -> leaderboard -> Deploy on mlflow -> Test tab ->
curl/SDK), `api/api-keys`; lessons `supervised/overfitting-bias-variance` (numbers
computed with scikit-learn), `evaluation/cross-validation` (mlflow facts from
ValidationSettings/cv_settings/group_cv; worked example labelled illustrative).

**Spec:** `docs/superpowers/specs/2026-11-21-docs-learning-design.md` — decisions,
architecture, i18n approach (locale folder, same keys, `sourceHash`, href localisation),
full sitemap table (slug, title, purpose, outline, sources, lessons, batch), full
curriculum table (objectives, prereqs, writer notes, try-it section, docs, batch),
batches, code-vs-docs facts, docs/lesson authoring guides, Haiku translation guide,
SEO checklist, infra, follow-ups.

**Infra (not deployed):** `infra/docker/Dockerfile.learn`, `learn` service in
`docker-compose.prod.yml` (`PYCARET_LEARN_DOMAIN`, Caddy block, unrouted default),
alias `pycaret-learn` in shared-host compose, `NEXT_PUBLIC_LEARN_URL` for the site,
`.env.example`/INSTALL/infra README. Production steps + faro-caddy snippet
(`learning.mlflow.es { reverse_proxy mlflow-es-learn:8080 }`) in
`docs/infra/learning-mlflow-es.md`. **DNS needed: A `learning` -> 179.236.228.223.**

**ADR + release notes:** new ADR at top of `docs/revamp/DECISIONS.md`; 4 entries at the
top of the Studio v2 block in `release_notes_pycaret4.md`.

## Writer batches (Sonnet) — files exist as stubs with briefs

- **D1** (11): `(index)`, `getting-started/what-is-mlflow`, `getting-started/sign-in`, `getting-started/tour`, `concepts/workspaces-and-projects`, `concepts/data`, `concepts/pipelines`, `concepts/runs-and-model-candidates`, `concepts/models-and-registry`, `concepts/deployments-and-monitoring`, `concepts/roles-and-permissions`
- **D2** (10): `guides/data/add-data`, `guides/data/connections`, `guides/data/explore`, `guides/pipelines/pipeline-studio`, `guides/pipelines/templates-and-wizard`, `guides/runs/read-a-run`, `guides/runs/improve-a-model`, `guides/models/registry`, `guides/notebooks-and-analyses`, `guides/ai-advisor`
- **D3** (11): `guides/deployments/deploy-and-test`, `guides/deployments/batch-predictions`, `guides/settings/workspace-settings`, `guides/settings/integrations-and-automation`, `guides/account`, `monitoring/drift-and-alerts`, `monitoring/retraining`, `monitoring/external-models`, `security/overview`, `resources/faq`, `resources/glossary`
- **D4** (10): `tasks/classification`, `tasks/regression`, `tasks/clustering`, `tasks/anomaly-detection`, `tasks/time-series`, `modeling/preprocessing`, `modeling/algorithms`, `modeling/hyperparameters`, `modeling/cross-validation`, `modeling/metrics`
- **D5** (10): `deploy/overview`, `deploy/docker`, `deploy/aws`, `deploy/azure`, `deploy/gcp`, `deploy/kubernetes`, `deploy/download-model`, `self-hosting/install`, `self-hosting/configuration`, `self-hosting/domains-and-tls`
- **D6** (11): `api/overview`, `api/authentication`, `api/errors-and-rate-limits`, `api/pagination-and-idempotency`, `api/webhooks`, `sdk/python`, `mcp/server`, `self-hosting/backups-and-upgrades`, `self-hosting/kubernetes`, `self-hosting/platform-admin`, `resources/changelog`
- **L1** (8): `craft/what-is-machine-learning`, `craft/problem-framing`, `craft/ml-workflow`, `craft/working-with-stakeholders`, `craft/baselines`, `data/data-types`, `data/exploratory-data-analysis`, `data/missing-values`
- **L2** (8): `data/outliers`, `data/data-leakage`, `data/train-test-split`, `data/imbalanced-data`, `features/scaling`, `features/encoding`, `features/imputation`, `features/transformations`
- **L3** (7): `features/feature-engineering`, `features/pca`, `features/feature-selection`, `supervised/regression-basics`, `supervised/classification-basics`, `supervised/loss-functions`, `supervised/regularization`
- **L4** (9): `algorithms/linear-regression`, `algorithms/logistic-regression`, `algorithms/decision-trees`, `algorithms/random-forests`, `algorithms/gradient-boosting`, `algorithms/support-vector-machines`, `algorithms/k-nearest-neighbors`, `algorithms/naive-bayes`, `algorithms/neural-networks`
- **L5** (9): `evaluation/regression-metrics`, `evaluation/classification-metrics`, `evaluation/confusion-matrix`, `evaluation/roc-auc`, `evaluation/precision-recall-curves`, `evaluation/calibration`, `tuning/hyperparameters`, `tuning/search-strategies`, `tuning/validation-overfitting`
- **L6** (8): `ensembles/why-ensembles-work`, `ensembles/bagging`, `ensembles/boosting`, `ensembles/blending-and-stacking`, `unsupervised/clustering`, `unsupervised/evaluating-clusters`, `unsupervised/anomaly-detection`, `unsupervised/dimensionality-reduction`
- **L7** (7): `time-series/components`, `time-series/stationarity`, `time-series/forecasting-models`, `time-series/backtesting`, `interpretability/feature-importance`, `interpretability/shap`, `interpretability/partial-dependence`
- **L8** (8): `mlops/deployment`, `mlops/monitoring`, `mlops/drift`, `mlops/retraining`, `mlops/reproducibility`, `responsible-ml/fairness`, `responsible-ml/privacy`, `responsible-ml/model-documentation`

## Translator batches (Haiku) — es, after the matching writer batch merges

- **T-D1..T-D6** = pages of D1..D6; T-D1 adds `getting-started/quickstart`, T-D6 adds `api/api-keys` (these two can start now).
- **T-L1..T-L8** = lessons of L1..L8; T-L3 adds `supervised/overfitting-bias-variance`, T-L5 adds `evaluation/cross-validation` (can start now).
- Rules: spec section 9 (translate prose + listed frontmatter fields only, use es UI labels from `apps/web/src/i18n/locales/es`, never touch links/code/slugs, `node scripts/i18n.mjs stamp <slug>`).

## Verification

- `apps/site`: real `npm ci` + `npm run build` (Turbopack) OK — 138 static pages incl. 65 en + 65 es docs, 2 search JSON, sitemap/robots/OG; `npm run typecheck` OK.
- `apps/learn`: real `npm ci` + `npm run build` OK — home, 13 + 13 module pages, 66 + 66 lessons, sitemap (30 URLs: homes, modules, 2 written lessons), robots, OG; `npm run typecheck` OK; `catalogs` 0 broken links; `check-shared` in sync.
- Exported HTML checked: canonical + `index,follow` on complete pages, `noindex` on stubs and es fallbacks, heading ids match the TOC, KaTeX rendered server-side.
- Screenshots (light only, per owner): `qa-shots/docs-site-quickstart-1440.png`, `docs-site-quickstart-375.png`, `docs-site-apikeys-1440.png`, `docs-site-es-fallback-1440.png`, `docs-learn-cv-1440.png`, `docs-learn-cv-375.png`, `docs-learn-overfitting-1440.png`, `docs-learn-home-1440.png`.

## Concerns / follow-ups

1. **W-GO (blocks going live):** "Try it in mlflow" links go to `app.mlflow.es/go/<section>`; that route does not exist in apps/web yet (spec section 12).
2. `npm run lint` fails in both apps: `next lint` was removed in Next 16 (pre-existing on the site). CI workflow `site.yml` still calls removed PyCaret-era scripts.
3. App gaps found while writing (documented as current behaviour, fixes listed as W-FIX1..4): Pipeline Studio dataset picker lists CSV only; registry deploy dialog says "(V2)" for working auth modes; leftover "PyCaret" strings in app locales; API-keys UI has no read/write scopes and hides scopes/last-used.
4. The `DeployExportPanel.test.tsx` label change was not run (web test suite busy, low memory); it is a one-string rename matching the locale change.
5. Junction `node_modules` only work with `next build --webpack`; Turbopack builds need a real `npm ci` (done; both worktree apps now have real node_modules).
6. Screenshot slots in the docs render placeholders until D-SHOTS captures them from the dev stack.
