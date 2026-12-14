# task-sitecontent report (2026-12-09)

Branch `feat/studio-v2-sitecontent` (worktree `.worktrees/sv2-sitecontent`), base int21 `8e3bde602`. Not pushed.

## Site (apps/site, en + es)
- `lib/capabilities.ts`: 13 capability groups (experiment tracking, notebooks and code jobs, AutoML, deep learning and GPU, HPO, feature store and data quality, registry and governance, deployment and serving, monitoring and responsible AI, pipelines, GenAI ops, scale and integrations, security and self-hosting), each with summary, bullets and links to existing docs pages. Also the comparison-free "For data scientists / For ML engineers" blocks.
- Home: `Features` section now renders the 13 groups with a "See every feature" link; new `Audiences` section; hero body, meta description, license "included" list and FAQ (3 new answers) rewritten for the DS/MLE positioning.
- New pages `/features/` and `/es/features/` (`components/FeaturesPage.tsx`), in the sitemap with hreflang.
- Same design system and components (tokens, lucide icons, light mode). License wording unchanged (Contact sales, evaluation = every feature with volume limits, no plans).
- MLflow wording: only "compatible with clients that speak the MLflow REST protocol" (as in docs `api/mlflow-protocol`), plus FAQ saying mymlflow is its own product.

## Learn (apps/learn)
New product-training course `dsmle` (en + es, app first, concepts second); see the commit "sitecontent: learn course dsmle" and the fork summary below.

## Accuracy notes for the owner
The int21 base does NOT yet contain the branches `scale`, `integrations`, `platform` (SAML, SCIM, 2FA, custom roles), `repro` (costs) and `automlplus`. The site text for those areas (AutoML modes/imbalance/backtest, large data and Dask/Ray/Spark, object storage / Databricks / Hugging Face / W&B, SSO-SAML/SCIM/2FA/custom roles) describes what those branches built, and links to no docs page that exists only on them. Publish after they are merged (int22), or trim those bullets in `lib/capabilities.ts` (groups automl, scale, security). Snowflake and BigQuery are labelled beta, as in the integrations report. Nothing was claimed about test status.
Coordinator update: repro is finished and all five branches merge into int21 for the same release, so reproducibility (tracking group) and cost showback with budgets (security group) are described too; the (unlisted) docs pages for them live on the repro branch, so the site links none.

## Validation
NOT YET VALIDATED. The Docker rig slot queue was full of other branches' runs for over an hour; `site-1` (apps/site: lint, typecheck, build) and `learn-1` (apps/learn: catalogs, check-shared, typecheck, lint, build) were still queued (no log file) when this report was written. Logs will appear in handoff/testrig/logs/site-1.txt and learn-1.txt (they test the HEAD at the moment they start; site HEAD includes commit 66fb34193). Expect possible first-run fixes (e.g. docs links in capabilities.ts, learn catalogs link check).

Learn: course `dsmle`, 9 modules, 26 steps, en+es, commit daeb4a986.
