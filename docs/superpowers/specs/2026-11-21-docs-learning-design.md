# Docs on mymlflow.com and the learning site learning.mymlflow.com — design

*Written 2026-11-21 on `feat/studio-v2-docs` (Phase 1, DOCSFOUND). Phase 1 built
the machinery, the sitemap, the curriculum, stubs for every page and four
complete exemplars. Phase 2 fans out to writers (Sonnet) and translators
(Haiku) using the batches in section 5.*

## 1. Goals and owner decisions

Owner request (2026-11-21, translated): the docs should live on the landing and
be very extensive; a subdomain `learning.mymlflow.com` should teach machine
learning theory so the app also teaches the data-scientist craft.

Binding decisions:

| Decision | Consequence |
|---|---|
| Docs on the landing | `apps/site` serves `/docs/...` (MDX). Header and footer link **Docs** and **Learn**. |
| Learning on its own subdomain | New static app `apps/learn` for `learning.mymlflow.com`, same brand. |
| English and Spanish from now | `/docs` + `/es/docs`; `learning.mymlflow.com/` + `/es/`. English is the source; Spanish is translated by Haiku agents from the English MDX. |
| Both sites are public (SEO) | sitemap.xml, robots.txt, canonical, hreflang alternates and Open Graph per page; unfinished stubs and untranslated fallbacks are `noindex` and stay out of the sitemap. |
| Light mode only (both sites) | No `dark:` variants, no theme toggle, light-only screenshots. The app keeps its dark mode. |
| Brand | "mlflow". Never PyCaret, GitHub or open source in user-facing text. |

## 2. Architecture

### 2.1 Docs in `apps/site`

```
content/docs/en/<slug>.mdx        English source; index.mdx is /docs/
content/docs/es/<slug>.mdx        Spanish, same path, same frontmatter keys (+ sourceHash)
lib/docs/nav.ts                   sections (titles en/es) and page order
lib/docs/content.ts               loader, English fallback, headings (github-slugger), prev/next
lib/docs/search.ts                search entries (title, description, section, headings, text)
app/docs/[[...slug]]/page.tsx     en route         app/es/docs/[[...slug]]/page.tsx   es route
app/search/[file]/route.ts        /search/docs-en.json, /search/docs-es.json (static files)
components/docs/                  DocsShell, DocsSidebar (drawer < 1024px), DocsSearch (Ctrl K), Toc, DocsPage
components/mdx/                   the MDX kit (shared, see 2.3)
lib/learn-catalog.json            lesson titles for "Learn the theory" cards (generated)
scripts/i18n.mjs                  translation status / stamp
```

Every page renders: breadcrumbs (Docs > Section), title, description, status
notices (stub; "not translated yet"), the MDX body, **Learn the theory** cards
(from frontmatter `lessons`), prev/next (nav order), "Updated" date, and an
"On this page" column with scroll-spy at >= 1280px. Search loads the static
JSON on first open and ranks title > headings > description > body, accent
insensitive, deep-linking to a heading when the match is in one.

A nav entry without `content/docs/en/<slug>.mdx` fails the build on purpose.

### 2.2 Learning site `apps/learn`

```
content/curriculum.json                       modules (slug, titles en/es, descriptions en/es, lesson order)
content/lessons/<locale>/<module>/<lesson>.mdx
app/page.tsx, app/[module]/page.tsx, app/[module]/[lesson]/page.tsx   (+ the same under app/es/)
components/lesson/LessonPage.tsx              the lesson template (2.2.1)
components/lesson/CurriculumPages.tsx         home and module pages
components/lesson/Quiz.tsx                    client-side quiz
components/lesson/ProgressWidgets.tsx         done button, module progress bars, lesson sidebar
components/diagrams/<Name>.tsx                one inline SVG per file; index generated at build
components/mdx/Math.tsx                       <M tex> and <MathBlock tex> (KaTeX at build time)
lib/progress.ts                               localStorage progress (try/catch everywhere)
lib/urls.ts                                   appLink(section) -> https://app.mymlflow.com/go/<section>
lib/docs-catalog.json                         docs titles for "Read in the docs" (generated)
scripts/gen-diagrams.mjs  sync-catalogs.mjs  check-shared.mjs  i18n.mjs
```

URLs: `learning.mymlflow.com/<module>/<lesson>/` and `/es/<module>/<lesson>/`.
Slugs stay English in both locales, so translation never renames files.

#### 2.2.1 Lesson template

Rendered from frontmatter around the MDX body, in this order:

1. Breadcrumb (Learn > Module), title, description, "Lesson n of 66", minutes, level.
2. **You will learn to** (objectives) and **Before this lesson** (prerequisite links).
3. MDX body with exactly these H2 sections: **Intuition**, **Picture it** (a
   diagram), **The math**, **Worked example**, **Common mistakes** (optional extra
   H2 such as "How mlflow does it" before Common mistakes).
4. **Try it in mlflow**: label, numbered steps, button to `app.mymlflow.com/go/<section>`.
5. **Read in the docs**: cards to mymlflow.com docs pages (frontmatter `docs`).
6. **Check your understanding**: 3 multiple-choice questions, checked client-side,
   explanation per question, best score saved; a perfect score marks the lesson done.
7. **Mark lesson as done** toggle, previous/next lesson.

Progress lives in `localStorage` key `mlflow-learn:progress:v1`
(`{ [slug]: { done, quiz, at } }`); every access is wrapped in try/catch and the
pages render identically without it.

### 2.3 Shared MDX kit

`components/mdx/` is an identical copy in both apps (`apps/learn` adds
`Math.tsx`): `MdxContent` (compile + plugins), `CodeBlock` + `CopyButton`
(Shiki `github-light`, ```` ```lang title="file" ````), `Callout`/`Note`/`Tip`/`Warning`,
`Tabs`/`Tab` (group-synced, remembered), `Steps`, `Screenshot` (placeholder until the
file exists), `Card`/`CardGrid`, `Kbd`, `Badge`, `Endpoint`, `Figure`. The long-form
CSS block (`.docs-prose`, tables, steps rail, callouts) is identical in both
`globals.css`. `npm run check-shared` (apps/learn) fails on drift.

### 2.4 i18n approach (how Spanish is added without moving files)

- **Locale folder, same relative path**: `content/docs/es/api/api-keys.mdx`
  mirrors `content/docs/en/api/api-keys.mdx`; lessons likewise.
- **Same frontmatter keys**; translate only `title`, `description`, `objectives`,
  `tryIt.label`, `tryIt.steps`, quiz `q`/`options`/`explain`. Never change `status`,
  `lessons`, `docs`, `prerequisites`, `tryIt.section`, quiz `answer`, `level`, `minutes`.
- **Links are written once in English**: root-relative links (`/docs/...` in docs,
  `/<module>/<lesson>/` in lessons) are rewritten to `/es/...` at render time
  (`localizeHref`), so translators never edit hrefs.
- **UI strings** live in `lib/i18n.ts` (`DICT.en` / `DICT.es`) in each app; section
  titles in `lib/docs/nav.ts`; module titles in `content/curriculum.json`. All done
  for es in Phase 1.
- **Fallback**: a missing es file renders the en page with a notice, canonical to
  the English URL and `noindex`.
- **Staleness**: after translating, run `node scripts/i18n.mjs stamp <slug>`; it writes
  `sourceHash` (sha1 of the English file). `node scripts/i18n.mjs status` lists
  missing and stale pages per locale (`--strict` exits 1).
- `<html lang>`: one root layout per app; an inline script sets `lang="es"` on `/es/`
  pages and the content wrapper carries `lang` of the rendered file.

### 2.5 Cross-site links

- Docs -> lessons: frontmatter `lessons: [module/lesson]` -> cards to
  `learning.mymlflow.com[/es]/<module>/<lesson>/` with titles from `lib/learn-catalog.json`.
- Lessons -> docs: frontmatter `docs: [slug]` -> cards to `mymlflow.com[/es]/docs/<slug>/`
  with titles from `lib/docs-catalog.json`.
- `apps/learn: npm run catalogs` regenerates both JSON files from the MDX frontmatter
  and exits 1 on an unknown lesson, docs page or prerequisite. Run it after each batch
  merges.
- Lessons -> app: `tryIt.section` in `overview | data | pipelines | runs | models |
  deployments | use-cases | settings | account` -> `https://app.mymlflow.com/go/<section>`.
  **Needs the W-GO route in apps/web (section 12) before the learning site goes live.**

### 2.6 Dependencies

`apps/site`: `gray-matter`, `next-mdx-remote-client`, `remark-gfm`, `rehype-slug`,
`github-slugger`, `shiki`. `apps/learn`: the same plus `katex` (+ `@types/katex`).
ADR: `docs/revamp/DECISIONS.md` 2026-11-21.

## 3. Docs sitemap (65 pages)

Writers fill the stub at `apps/site/content/docs/en/<slug>.mdx` (the stub already
carries title, description, `lessons`, the H2 outline and a WRITER BRIEF comment
with these sources). URL = `/docs/<slug>/`.

### Getting started / Primeros pasos

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `(index)` | mlflow documentation | Everything you need to build, deploy and monitor machine learning models with mlflow. | Start here; Build models; Ship and monitor; For developers; Run mlflow yourself; Learn machine learning | `docs/superpowers/specs/2026-11-21-navigation-design.md`<br>`apps/site/app/(home)/sections/Features.tsx` | `craft/ml-workflow` | D1 |
| `getting-started/what-is-mlflow` | What is mlflow | What mlflow does, who it is for, and how its pieces fit together. | The workflow in one picture; What you can build; Ways to use mlflow; Where it runs; What mlflow is not | `apps/site/app/(home)/sections/Features.tsx`<br>`apps/site/app/(home)/sections/Faq.tsx`<br>`docs/superpowers/specs/2026-11-11-studio-v2-design.md`<br>`docs/superpowers/specs/2026-11-21-navigation-design.md (section 2.2)` | `craft/what-is-machine-learning`, `craft/ml-workflow` | D1 |
| `getting-started/sign-in` | Sign in and your account | Sign in, reset a forgotten password, verify your email and understand how accounts are created. | Sign in; Where you land after signing in; Forgot your password; Verify your email; How accounts are created; Sessions and signing out | `apps/web/src/pages/Login.tsx`<br>`apps/web/src/pages/Signup.tsx`<br>`apps/web/src/pages/ForgotPassword.tsx`<br>`apps/web/src/pages/VerifyEmail.tsx`<br>`services/api/pycaret_server/api/auth.py`<br>`services/api/pycaret_server/email_verification.py`<br>`apps/web/src/i18n/locales/en/auth.json` | - | D1 |
| `getting-started/tour` | Tour of the app | The two levels of the app, the sidebar, breadcrumbs, search and the workflow stepper. | Workspace and project; The sidebar and the context switcher; Breadcrumbs and page headers; The project Overview; Search and shortcuts; The user menu; On a phone | `apps/web/src/nav/routes.ts`<br>`apps/web/src/components/Layout.tsx`<br>`apps/web/src/components/ContextSwitcher.tsx`<br>`apps/web/src/components/MobileTabBar.tsx`<br>`apps/web/src/components/CommandPalette.tsx`<br>`apps/web/src/pages/ProjectDetail.tsx`<br>`apps/web/src/i18n/locales/en/nav.json`<br>`docs/superpowers/specs/2026-11-21-navigation-design.md` | `craft/ml-workflow` | D1 |
| `getting-started/quickstart` | Quickstart: your first model | Complete exemplar | see page | see page | see page | EXEMPLAR |

### Concepts / Conceptos

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `concepts/workspaces-and-projects` | Workspaces and projects | How workspaces and projects organise people, data, pipelines and models. | Workspaces; Projects; What lives at which level; Starting points: use cases and samples; Plans and limits | `services/api/pycaret_server/api/workspaces.py`<br>`services/api/pycaret_server/api/projects.py`<br>`services/api/pycaret_server/db/models.py`<br>`apps/web/src/pages/WorkspaceDetail.tsx`<br>`apps/web/src/pages/ProjectDetail.tsx`<br>`docs/superpowers/specs/2026-11-21-navigation-design.md (section 2.2)` | `craft/problem-framing` | D1 |
| `concepts/data` | Data: datasets and sources | Datasets, uploads, database connections, versions and the data profile. | Datasets and sources; Uploads and connections; Versions; The profile and data signals; Sample datasets | `services/api/pycaret_server/datasources/factory.py`<br>`services/api/pycaret_server/api/data_sources.py`<br>`services/api/pycaret_server/api/connections.py`<br>`services/api/pycaret_server/api/profile_signals.py`<br>`apps/web/src/pages/AllDatasets.tsx`<br>`apps/web/src/pages/Datasets.tsx`<br>`apps/web/src/pages/DataProfile.tsx` | `data/data-types`, `data/exploratory-data-analysis`, `data/data-leakage` | D1 |
| `concepts/pipelines` | Pipelines | A pipeline is a versioned recipe: dataset, target, preprocessing steps and algorithms. | What a pipeline contains; Steps are fitted inside each fold; Every save is a new version; Pipelines and runs; Recommendations | `services/api/pycaret_server/api/pipeline_specs.py`<br>`services/api/pycaret_server/api/pipeline_steps.py`<br>`packages/engine/pycaret/steps/base.py`<br>`packages/engine/pycaret/steps/compiler.py`<br>`apps/web/src/pages/PipelineStudio.tsx`<br>`services/api/pycaret_server/api/recommendations.py` | `craft/ml-workflow`, `data/data-leakage`, `features/scaling` | D1 |
| `concepts/runs-and-model-candidates` | Runs and model candidates | A run trains one or more algorithms on a pipeline; each trained result is a model candidate. | Runs; Run states; Model candidates; The leaderboard and the best model; Baselines; Reproducibility | `services/api/pycaret_server/api/runs.py`<br>`services/api/pycaret_server/api/trials.py`<br>`services/api/pycaret_server/runs/orchestrator.py`<br>`services/api/pycaret_server/runs/leaderboard.py`<br>`apps/web/src/pages/RunDetail.tsx`<br>`apps/web/src/pages/runResults.helpers.ts`<br>`apps/web/src/pages/TrialDetail.tsx` | `evaluation/cross-validation`, `craft/baselines`, `tuning/hyperparameters` | D1 |
| `concepts/models-and-registry` | Models and the registry | Registered models, versions, production status, approvals and lineage. | From candidate to registered model; Versions and statuses; Approvals; Lineage; Model cards | `services/api/pycaret_server/api/registry.py`<br>`services/api/pycaret_server/api/governance.py`<br>`apps/web/src/pages/RegisteredModels.tsx`<br>`apps/web/src/pages/RegisteredModelDetail.tsx`<br>`apps/web/src/pages/Approvals.tsx`<br>`apps/web/src/pages/Lineage.tsx` | `mlops/reproducibility`, `responsible-ml/model-documentation` | D1 |
| `concepts/deployments-and-monitoring` | Deployments and monitoring | Endpoints, access modes, versions, monitoring, drift and retraining in one mental model. | Deployments and endpoints; Access modes; Versions and rollback; On mlflow or anywhere else; Monitoring, drift and retraining | `services/api/pycaret_server/api/deployments.py`<br>`services/api/pycaret_server/serving.py`<br>`services/api/pycaret_server/drift_monitor.py`<br>`services/api/pycaret_server/retraining.py`<br>`apps/web/src/pages/DeploymentDetail.tsx`<br>`apps/web/src/pages/Deployments.tsx` | `mlops/deployment`, `mlops/monitoring`, `mlops/drift` | D1 |
| `concepts/roles-and-permissions` | Roles and permissions | Workspace roles, project roles, private projects and what each role can do. | Workspace roles; Project roles; How your effective role is decided; Private projects; Read-only roles; API keys act as their owner | `services/api/pycaret_server/api/workspaces.py (ADMIN_ROLES, VALID_ROLES)`<br>`services/api/pycaret_server/api/project_access.py`<br>`services/api/pycaret_server/api/project_members.py`<br>`services/api/pycaret_server/api/members.py`<br>`services/api/pycaret_server/config.py (project_default_role)`<br>`services/api/pycaret_server/auth/scopes.py` | `responsible-ml/privacy` | D1 |

### Guides / Guías

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `guides/data/add-data` | Add data | Upload a CSV, Excel or Parquet file, or add a sample dataset to your workspace. | Upload a file; Formats and limits; Add a sample dataset; Names and versions; If an upload fails | `apps/web/src/components/AddDataDialog.tsx`<br>`apps/web/src/components/addData.helpers.ts`<br>`apps/web/src/components/SampleDatasetsBrowserModal.tsx`<br>`services/api/pycaret_server/api/data_sources.py`<br>`services/api/pycaret_server/api/sample_data.py`<br>`datasets/index.csv`<br>`apps/web/src/i18n/locales/en/data.json` | `data/data-types`, `data/train-test-split` | D2 |
| `guides/data/connections` | Connect a database | Connect PostgreSQL, MySQL and other sources, store credentials as secrets and query tables read-only. | Supported sources; Create a connection; Secrets; Query a table; Limits; Network access | `services/api/pycaret_server/datasources/factory.py`<br>`services/api/pycaret_server/api/connections.py`<br>`services/api/pycaret_server/datasources/sql_guard.py`<br>`apps/web/src/pages/Connections.tsx`<br>`apps/web/src/pages/Secrets.tsx`<br>`services/api/pycaret_server/config.py (sql_query_max_rows)`<br>`services/api/pycaret_server/security/egress.py` | `data/exploratory-data-analysis` | D2 |
| `guides/data/explore` | Explore a dataset | Read the data profile: quality score, columns, correlations, missing values and data signals. | Open the profile; Overview and quality score; Columns; Correlations; Missing values; Data signals; Versions | `apps/web/src/pages/DataProfile.tsx`<br>`apps/web/src/pages/Datasets.tsx`<br>`services/api/pycaret_server/api/profile_signals.py`<br>`services/api/pycaret_server/api/plots.py (eda plots)`<br>`apps/web/src/i18n/locales/en/data.json` | `data/exploratory-data-analysis`, `data/missing-values`, `data/outliers`, `data/imbalanced-data`, `data/data-leakage` | D2 |
| `guides/pipelines/pipeline-studio` | Build a pipeline in Pipeline Studio | Create a pipeline, add preprocessing steps on the canvas, pick algorithms and train. | Create a pipeline; The canvas; Add and configure steps; Recommendations and the assistant; Validate; Choose algorithms; Cross-validation settings; Train; Versions | `apps/web/src/pages/PipelineStudio.tsx`<br>`apps/web/src/pages/PipelineStudioList.tsx`<br>`apps/web/src/components/PipelineStudioCanvas.tsx`<br>`apps/web/src/components/StepCatalogPanel.tsx`<br>`apps/web/src/components/AlgorithmsStep.tsx`<br>`apps/web/src/components/ValidationSettings.tsx`<br>`apps/web/src/components/TrainingOverlay.tsx`<br>`services/api/pycaret_server/api/pipeline_specs.py`<br>`apps/web/src/i18n/locales/en/studio.json` | `features/scaling`, `features/encoding`, `features/imputation`, `evaluation/cross-validation` | D2 |
| `guides/pipelines/templates-and-wizard` | Use cases, templates and the quick wizard | Start faster from a use case, a pipeline template, a sample or the Quick train wizard. | Start from a use case; Pipeline templates; Try a sample dataset; Quick train wizard | `apps/web/src/pages/UseCaseTemplates.tsx`<br>`services/api/pycaret_server/api/use_case_templates.py`<br>`services/api/pycaret_server/api/pipeline_templates.py`<br>`apps/web/src/pages/NewExperiment.tsx`<br>`apps/web/src/pages/ExperimentTemplates.tsx`<br>`apps/web/src/components/GetStartedChecklist.tsx` | `craft/baselines`, `craft/problem-framing` | D2 |
| `guides/runs/read-a-run` | Read a run | Follow training live, read the leaderboard, compare candidates and inspect the log. | The Runs list; While a run trains; The leaderboard; The best model; Compare two candidates; Plots; Log and event log; When a model fails | `apps/web/src/pages/RunDetail.tsx`<br>`apps/web/src/pages/RunResults.tsx`<br>`apps/web/src/pages/runResults.helpers.ts`<br>`apps/web/src/pages/TrialCompare.tsx`<br>`apps/web/src/pages/ProjectRuns.tsx`<br>`apps/web/src/components/RunRunningCard.tsx`<br>`services/api/pycaret_server/api/runs.py`<br>`services/api/pycaret_server/api/plots.py`<br>`apps/web/src/i18n/locales/en/runs.json` | `evaluation/classification-metrics`, `evaluation/regression-metrics`, `evaluation/confusion-matrix`, `evaluation/roc-auc` | D2 |
| `guides/runs/improve-a-model` | Improve a model | Tune hyperparameters, blend or stack candidates, and read the model candidate page. | The model candidate page; Tune; Blend and stack; Bagging and boosting one model; Model card; Download the model | `apps/web/src/pages/TrialDetail.tsx`<br>`apps/web/src/pages/ModelCard.tsx`<br>`services/api/pycaret_server/api/model_selection.py`<br>`services/api/pycaret_server/tuning_limits.py`<br>`packages/engine/pycaret/core/optuna_search.py`<br>`services/api/pycaret_server/api/ensembles.py`<br>`services/api/pycaret_server/runs/ensembles.py` | `tuning/search-strategies`, `ensembles/blending-and-stacking`, `ensembles/bagging`, `interpretability/feature-importance` | D2 |
| `guides/models/registry` | Register and manage models | Register a candidate, manage versions, request approvals, follow lineage and roll back. | Register a model; Versions and statuses; Promote to production; Approvals; Lineage; Roll back | `apps/web/src/pages/RegisteredModels.tsx`<br>`apps/web/src/pages/RegisteredModelDetail.tsx`<br>`apps/web/src/pages/Approvals.tsx`<br>`apps/web/src/pages/Lineage.tsx`<br>`services/api/pycaret_server/api/registry.py`<br>`services/api/pycaret_server/api/governance.py`<br>`apps/web/src/i18n/locales/en/models.json` | `mlops/reproducibility`, `responsible-ml/model-documentation` | D2 |
| `guides/deployments/deploy-and-test` | Deploy and test a model | Create an endpoint, choose its access mode, send a test prediction and call it from code. | Deploy the best model of a run; Deploy a registered version; Endpoint slug and access mode; Test a prediction; Call the endpoint; Versions and rollback; The Deployments list | `apps/web/src/components/deploy/DeployFromPipelineDialog.tsx`<br>`apps/web/src/components/deploy/DeployAnywhereTab.tsx`<br>`apps/web/src/pages/DeploymentDetail.tsx`<br>`apps/web/src/pages/Deployments.tsx`<br>`services/api/pycaret_server/api/deployments.py`<br>`services/api/pycaret_server/serving.py`<br>`apps/web/src/i18n/locales/en/deploy.json` | `mlops/deployment` | D3 |
| `guides/deployments/batch-predictions` | Batch predictions | Score a whole CSV, Excel or Parquet file against a deployment and download the results. | Score a file; Job status and download; Limits; From the API | `services/api/pycaret_server/api/batch_predictions.py`<br>`services/api/pycaret_server/batch_predictions.py`<br>`apps/web/src/components/deploy/ (BatchPredictPanel)`<br>`services/api/pycaret_server/idempotency.py`<br>`docs/api/README.md` | `mlops/deployment` | D3 |
| `guides/notebooks-and-analyses` | Notebooks and analyses | Open a JupyterLab notebook next to your project and run statistical analyses on a dataset. | Notebooks; Start and stop a session; Analyses; Available procedures; Where results are stored | `services/api/pycaret_server/api/notebooks.py`<br>`services/api/pycaret_server/notebooks/docker.py`<br>`services/api/pycaret_server/notebooks/local.py`<br>`services/api/pycaret_server/api/analyses.py`<br>`services/api/pycaret_server/analyses/procedures.py`<br>`apps/web/src/pages/Notebooks.tsx`<br>`apps/web/src/pages/Analyses.tsx` | `data/exploratory-data-analysis` | D2 |
| `guides/ai-advisor` | The AI advisor | Ask the advisor to review a dataset, suggest a pipeline or explain a run; you approve every change. | What the advisor can do; Advisory only; Where it appears; Set it up (admins); Privacy and limits | `services/api/pycaret_server/llm/router.py`<br>`services/api/pycaret_server/llm/consultations/`<br>`services/api/pycaret_server/api/llm.py`<br>`apps/web/src/pages/LLMSettings.tsx`<br>`AGENTS.md (LLM is advisory)` | `craft/working-with-stakeholders` | D2 |
| `guides/settings/workspace-settings` | Workspace settings | General settings, members and roles, usage and plan, model library and templates. | Open Settings; General; Members and roles; Usage and plan; Model library; Templates | `apps/web/src/pages/WorkspaceSettings.tsx`<br>`apps/web/src/nav/settingsSections.ts`<br>`apps/web/src/pages/AdminWorkspace.tsx`<br>`apps/web/src/pages/WorkspaceMembers.tsx`<br>`apps/web/src/pages/UsagePlan.tsx`<br>`services/api/pycaret_server/api/members.py`<br>`services/api/pycaret_server/api/billing.py`<br>`services/api/pycaret_server/billing/plans.py`<br>`services/api/pycaret_server/api/model_library.py` | - | D3 |
| `guides/settings/integrations-and-automation` | Integrations and automation | Connect an AI provider, webhooks and Git, and schedule drift checks, retraining and batch jobs. | Integrations; AI provider; Webhooks; Git; Schedules; Schedule kinds | `apps/web/src/pages/LLMSettings.tsx`<br>`apps/web/src/pages/Webhooks.tsx`<br>`apps/web/src/pages/GitRepositories.tsx`<br>`apps/web/src/pages/Schedules.tsx`<br>`services/api/pycaret_server/api/webhooks.py`<br>`services/api/pycaret_server/api/schedules.py`<br>`services/api/pycaret_server/api/git_repos.py` | `mlops/retraining` | D3 |
| `guides/account` | Your account | Profile, password, notifications, data export and API keys. | Profile; Change your password; Notifications; Export or delete your data; API keys | `apps/web/src/pages/AccountSettings.tsx`<br>`apps/web/src/pages/ApiKeysScreen.tsx`<br>`services/api/pycaret_server/api/auth.py`<br>`apps/web/src/i18n/locales/en/account.json` | - | D3 |

### Machine learning tasks / Tareas de machine learning

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `tasks/classification` | Classification | Predict a category: set-up, metrics, plots and algorithms for binary and multiclass problems. | When to use it; Set it up; Metrics; Plots; Algorithms; Imbalanced classes; Probabilities and thresholds | `packages/engine/pycaret/classification/__init__.py`<br>`packages/engine/pycaret/containers/models/classification.py`<br>`packages/engine/pycaret/containers/metrics/classification.py`<br>`services/api/pycaret_server/api/plots.py`<br>`services/api/pycaret_server/api/cv_settings.py` | `supervised/classification-basics`, `evaluation/classification-metrics`, `evaluation/roc-auc`, `data/imbalanced-data` | D4 |
| `tasks/regression` | Regression | Predict a number: set-up, metrics, residual plots and algorithms. | When to use it; Set it up; Metrics; Plots; Algorithms; Skewed targets | `packages/engine/pycaret/regression/__init__.py`<br>`packages/engine/pycaret/containers/models/regression.py`<br>`packages/engine/pycaret/containers/metrics/regression.py`<br>`services/api/pycaret_server/api/plots.py`<br>`services/api/pycaret_server/api/cv_settings.py` | `supervised/regression-basics`, `evaluation/regression-metrics`, `algorithms/linear-regression` | D4 |
| `tasks/clustering` | Clustering | Group similar rows without a target: set-up, algorithms, and how to judge the clusters. | When to use it; Set it up; Algorithms; Choosing the number of clusters; Plots; Using the result | `packages/engine/pycaret/clustering/__init__.py`<br>`packages/engine/pycaret/containers/models/clustering.py`<br>`packages/engine/pycaret/containers/metrics/clustering.py`<br>`services/api/pycaret_server/api/plots.py` | `unsupervised/clustering`, `unsupervised/evaluating-clusters`, `features/scaling` | D4 |
| `tasks/anomaly-detection` | Anomaly detection | Flag unusual rows without labels: set-up, algorithms and anomaly scores. | When to use it; Set it up; Algorithms; Scores and the contamination rate; Plots | `packages/engine/pycaret/anomaly/__init__.py`<br>`packages/engine/pycaret/containers/models/anomaly.py`<br>`services/api/pycaret_server/api/plots.py` | `unsupervised/anomaly-detection` | D4 |
| `tasks/time-series` | Time series forecasting | Forecast future values: date column, horizon, time-ordered folds, models and the forecast view. | When to use it; Set it up; Forecast horizon and folds; Algorithms; Metrics; The Forecast tab; Target transforms | `packages/engine/pycaret/time_series/__init__.py`<br>`packages/engine/pycaret/containers/models/time_series.py`<br>`packages/engine/pycaret/steps/time_series.py`<br>`packages/engine/pycaret/core/experiment.py (time-series folds)`<br>`apps/web/src/pages/ForecastWorkbench.tsx`<br>`apps/web/src/components/ValidationSettings.tsx` | `time-series/components`, `time-series/stationarity`, `time-series/forecasting-models`, `time-series/backtesting` | D4 |

### Modeling reference / Referencia de modelado

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `modeling/preprocessing` | Preprocessing steps | Every preprocessing step in Pipeline Studio: what it does, its parameters and when to use it. | Structural; Imputation; Scaling and transforms; Encoding; Outliers; Date and time; Text; Dimensionality and feature selection; Time series rules | `services/api/pycaret_server/api/pipeline_steps.py`<br>`packages/engine/pycaret/steps/`<br>`packages/engine/pycaret/steps/recommender.py`<br>`apps/web/src/components/StepCatalogPanel.tsx`<br>`apps/web/src/i18n/locales/en/studio.json` | `features/scaling`, `features/encoding`, `features/imputation`, `features/transformations`, `features/pca`, `features/feature-selection` | D4 |
| `modeling/algorithms` | Algorithms catalog | Every algorithm per task, with its id, family and when it tends to work well. | How to read the catalog; Classification; Regression; Clustering; Anomaly detection; Time series; Optional algorithms; Model library | `packages/engine/pycaret/api/catalogue.py`<br>`packages/engine/pycaret/containers/models/`<br>`services/api/pycaret_server/api/model_library.py`<br>`apps/web/src/components/AlgorithmsStep.tsx` | `algorithms/linear-regression`, `algorithms/decision-trees`, `algorithms/random-forests`, `algorithms/gradient-boosting` | D4 |
| `modeling/hyperparameters` | Hyperparameters and tuning | Automatic and manual parameters, the help tooltips, allowed ranges and the tuning methods. | Automatic or manual; Reading a parameter tooltip; Tuning methods; Limits; When tuning does not help | `packages/engine/pycaret/api/param_ranges.py`<br>`packages/engine/pycaret/api/param_knowledge.py`<br>`services/api/pycaret_server/tuning_limits.py`<br>`packages/engine/pycaret/core/optuna_search.py`<br>`apps/web/src/components/AlgorithmsStep.tsx`<br>`apps/web/src/i18n/locales/en/hyperparams.json` | `tuning/hyperparameters`, `tuning/search-strategies`, `tuning/validation-overfitting` | D4 |
| `modeling/cross-validation` | Cross-validation and group folds | Folds, fold strategies, keeping groups together with a group column, and time-ordered folds. | Hold-out and folds; Fold strategies; Group column; Time series folds; Choosing the number of folds | `services/api/pycaret_server/api/cv_settings.py`<br>`packages/engine/pycaret/core/group_cv.py`<br>`packages/engine/pycaret/core/experiment.py (lines ~300-330, ~1320-1420)`<br>`apps/web/src/components/ValidationSettings.tsx`<br>`apps/web/src/components/ValidationSettings.helpers.ts` | `evaluation/cross-validation`, `data/data-leakage`, `time-series/backtesting` | D4 |
| `modeling/metrics` | Metrics reference | Every metric on the leaderboard per task, what it measures and which direction is better. | Classification; Regression; Clustering; Time series; Which metric ranks the leaderboard | `packages/engine/pycaret/containers/metrics/`<br>`services/api/pycaret_server/runs/plans.py`<br>`apps/web/src/pages/runResults.helpers.ts` | `evaluation/classification-metrics`, `evaluation/regression-metrics`, `evaluation/roc-auc`, `unsupervised/evaluating-clusters` | D4 |

### Deploy anywhere / Despliega donde quieras

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `deploy/overview` | Choose where to deploy | Run a model on mlflow, in your own cloud with a deployment kit, or download it as a file. | Three ways to ship a model; Comparison; The deployment kit; Monitoring models deployed elsewhere | `apps/web/src/i18n/locales/en/deploy.json (exportPanel, anywhere)`<br>`apps/web/src/components/deploy/`<br>`services/api/pycaret_server/exports/kit.py`<br>`services/api/pycaret_server/exports/serving/templates.py`<br>`services/api/pycaret_server/api/runs.py (export route)` | `mlops/deployment` | D5 |
| `deploy/docker` | Deploy with Docker | Build the deployment kit into a container image and run it anywhere Docker runs. | Download the Docker kit; What is inside; Build and run; Send a prediction; Health check | `services/api/pycaret_server/exports/kit.py (KIT_TARGETS)`<br>`services/api/pycaret_server/exports/serving/templates.py` | `mlops/deployment` | D5 |
| `deploy/aws` | Deploy to AWS | Run the kit on Amazon ECS or SageMaker. | Choose ECS or SageMaker; Push the image to ECR; Deploy on ECS; Deploy on SageMaker; Call the endpoint | `services/api/pycaret_server/exports/kit.py (aws-ecs, aws-sagemaker)`<br>`services/api/pycaret_server/exports/serving/templates.py`<br>`infra/terraform/aws/` | - | D5 |
| `deploy/azure` | Deploy to Azure | Run the kit on Azure Container Apps. | Push the image to Azure Container Registry; Create the container app; Call the endpoint | `services/api/pycaret_server/exports/kit.py (azure-containerapps)`<br>`services/api/pycaret_server/exports/serving/templates.py`<br>`infra/terraform/azure/` | - | D5 |
| `deploy/gcp` | Deploy to Google Cloud | Run the kit on Cloud Run. | Push the image to Artifact Registry; Deploy to Cloud Run; Call the endpoint | `services/api/pycaret_server/exports/kit.py (gcp-cloudrun)`<br>`services/api/pycaret_server/exports/serving/templates.py`<br>`infra/terraform/gcp/` | - | D5 |
| `deploy/kubernetes` | Deploy to Kubernetes | Run the kit on any Kubernetes cluster with the generated manifests. | Download the Kubernetes kit; Apply the manifests; Scale and update; Call the endpoint | `services/api/pycaret_server/exports/kit.py (kubernetes)`<br>`services/api/pycaret_server/exports/serving/templates.py` | - | D5 |
| `deploy/download-model` | Download the model | Export a model as a Python script, notebook, joblib, pickle, ONNX, MLflow format or a bundle. | Export formats; Load the model in Python; ONNX; Python script and notebook; Version compatibility | `services/api/pycaret_server/api/runs.py (/export/{fmt})`<br>`services/api/pycaret_server/api/trials.py (download)`<br>`apps/web/src/pages/TrialDetail.tsx`<br>`apps/web/src/i18n/locales/en/deploy.json` | `mlops/reproducibility` | D5 |

### Monitoring / Monitorización

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `monitoring/drift-and-alerts` | Drift and alerts | How mlflow measures data drift (PSI, Cramer's V), thresholds, alerts and notifications. | The Monitor tab; How drift is measured; Thresholds and windows; Alerts; Notifications; Live endpoint metrics | `services/api/pycaret_server/drift_monitor.py`<br>`services/api/pycaret_server/api/drift.py`<br>`services/api/pycaret_server/api/drift_alerts.py`<br>`apps/web/src/pages/DriftDashboard.tsx`<br>`apps/web/src/pages/Monitoring.tsx`<br>`apps/web/src/components/monitoring/`<br>`services/api/pycaret_server/notifications.py` | `mlops/drift`, `mlops/monitoring` | D3 |
| `monitoring/retraining` | Retraining | Guarded retraining: rerun a recipe on new data and promote only when it beats the current model. | How guarded retraining works; Margins; Schedule it; Decisions and rollback | `services/api/pycaret_server/retraining.py`<br>`services/api/pycaret_server/api/retraining.py`<br>`services/api/pycaret_server/api/schedules.py`<br>`apps/web/src/pages/DeploymentDetail.tsx (Monitor tab)` | `mlops/retraining` | D3 |
| `monitoring/external-models` | Monitor models deployed elsewhere | Send predictions and actuals from a model you run outside mlflow and monitor it here. | Register an external deployment; The monitor key; Send predictions and actuals; Read the results | `services/api/pycaret_server/api/external_deployments.py`<br>`packages/sdk-python/monitor/` | `mlops/monitoring` | D3 |

### REST API / API REST

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `api/overview` | REST API overview | Base URL, versioning, the interactive reference at /api/docs and your first request. | Base URL and versions; Interactive reference; Your first request; Conventions; Clients | `docs/api/README.md`<br>`services/api/pycaret_server/app.py` | - | D6 |
| `api/authentication` | Authentication | Session tokens (JWT) for people, API keys for code, and which one wins when both are sent. | Two ways to authenticate; Session tokens; API keys; Precedence; Email verification; Errors | `services/api/pycaret_server/auth/deps.py`<br>`services/api/pycaret_server/auth/tokens.py`<br>`services/api/pycaret_server/api/auth.py`<br>`docs/api/README.md` | - | D6 |
| `api/api-keys` | API keys and scopes | Complete exemplar | see page | see page | see page | EXEMPLAR |
| `api/errors-and-rate-limits` | Errors and rate limits | The error body, status codes you should handle, plan limits and the per-key rate limit headers. | Error body; Status codes; Structured errors; Rate limits; Retrying safely | `services/api/pycaret_server/ratelimit.py`<br>`services/api/pycaret_server/config.py (rate_limit_*)`<br>`services/api/pycaret_server/billing/plans.py`<br>`services/api/pycaret_server/auth/deps.py`<br>`docs/api/README.md` | - | D6 |
| `api/pagination-and-idempotency` | Pagination and idempotency | Page through long lists with limit and offset, and retry writes safely with Idempotency-Key. | Pagination; Idempotency keys; Which endpoints accept them; Replays and conflicts | `services/api/pycaret_server/idempotency.py`<br>`services/api/pycaret_server/api/runs.py (list + create)`<br>`services/api/pycaret_server/api/batch_predictions.py`<br>`docs/api/README.md` | - | D6 |
| `api/webhooks` | Webhooks | Receive run, deployment, drift and retraining events over HTTP. | Create a webhook; Events; Payload; Verify the signature; Retries and testing | `services/api/pycaret_server/api/webhooks.py`<br>`services/api/pycaret_server/notifications.py`<br>`apps/web/src/pages/Webhooks.tsx` | - | D6 |

### SDK and MCP / SDK y MCP

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `sdk/python` | Python SDK | Install mlflow-es, authenticate, and drive datasets, runs, models and deployments from Python. | Install; Authenticate; Train a model; Deploy and predict; Errors and retries; Reference | `packages/sdk-python/README.md`<br>`packages/sdk-python/mlflow_es/client.py`<br>`packages/sdk-python/mlflow_es/resources.py` | - | D6 |
| `mcp/server` | MCP server for AI assistants | Let Claude and other MCP clients list data, train, deploy and predict with mlflow-es-mcp. | What it does; Install for Claude Code and Claude Desktop; Remote (HTTP) mode; Tools; Confirmations and scopes | `packages/mcp-server/README.md`<br>`packages/mcp-server/mlflow_es_mcp/server.py` | - | D6 |

### Self-hosting / Autoalojamiento

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `self-hosting/install` | Install with Docker Compose | Run the full platform on your own server with the production compose file. | Requirements; Get the release; Configure; Start the stack; Create the first admin; Verify | `INSTALL.md`<br>`infra/README.md`<br>`infra/docker/docker-compose.prod.yml`<br>`compose.yml`<br>`.env.example` | - | D5 |
| `self-hosting/configuration` | Configuration reference | The environment variables that matter: secrets, database, storage, email, sign-up, limits. | Required secrets; Database and queue; Artifact storage; Email; Sign-up and verification; Limits and rate limits; Network egress | `.env.example`<br>`infra/docker/.env.example`<br>`services/api/pycaret_server/config.py` | - | D5 |
| `self-hosting/domains-and-tls` | Domains, TLS and reverse proxies | Serve the app and landing on your domains with Caddy, or behind a proxy you already run. | Two hosts; Automatic TLS with Caddy; Behind an existing proxy; Forwarded headers; CORS | `infra/docker/Caddyfile`<br>`infra/docker/docker-compose.shared-host.yml`<br>`infra/docker/nginx.ui.conf`<br>`infra/README.md` | - | D5 |
| `self-hosting/backups-and-upgrades` | Backups and upgrades | Back up and restore the database and artifacts, and upgrade safely. | What to back up; Back up; Restore; Upgrade; Roll back an upgrade | `OPERATIONS.md (Backups, Upgrade runbook)`<br>`services/api/pycaret_server/api/backup.py`<br>`services/api/pycaret_server/cli.py` | `mlops/reproducibility` | D6 |
| `self-hosting/kubernetes` | Install on Kubernetes | Install the platform with the Helm chart. | Requirements; Install the chart; Values that matter; Ingress and TLS; Upgrades | `infra/helm/README.md`<br>`infra/helm/pycaret/values.yaml`<br>`infra/helm/pycaret/templates/` | - | D6 |
| `self-hosting/platform-admin` | Platform administration | Manage users, read the audit log, watch queues and workers. | Platform admin; Users; Audit log; Queues and workers; Health and metrics | `apps/web/src/pages/AdminUsers.tsx`<br>`apps/web/src/pages/AuditLogViewer.tsx`<br>`apps/web/src/pages/QueueAdmin.tsx`<br>`services/api/pycaret_server/api/admin.py`<br>`services/api/pycaret_server/api/audit.py`<br>`services/api/pycaret_server/api/queue_admin.py`<br>`OPERATIONS.md (Observability, Scaling)` | - | D6 |

### Security / Seguridad

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `security/overview` | Security overview | How mlflow authenticates users, protects secrets, limits network access and records an audit trail. | Authentication; Authorization; Secrets at rest; Network egress; Read-only SQL; Rate limits; Audit log; Reporting a vulnerability | `services/api/pycaret_server/auth/`<br>`services/api/pycaret_server/crypto.py`<br>`services/api/pycaret_server/security/egress.py`<br>`services/api/pycaret_server/datasources/sql_guard.py`<br>`services/api/pycaret_server/ratelimit.py`<br>`services/api/pycaret_server/audit.py`<br>`services/api/pycaret_server/redaction.py`<br>`OPERATIONS.md (Security)` | `responsible-ml/privacy` | D3 |

### Resources / Recursos

| Slug (`/docs/...`) | Title | Purpose | Outline (H2) | Read first | Lessons | Batch |
|---|---|---|---|---|---|---|
| `resources/faq` | FAQ | Answers to common questions about data, training, deployment, pricing and hosting. | Data; Training; Deployment; Accounts and pricing; Self-hosting | `apps/site/app/(home)/sections/Faq.tsx`<br>`all docs pages` | - | D3 |
| `resources/glossary` | Glossary | Short definitions of the terms used across mlflow and these docs. | A to Z | `docs/superpowers/specs/2026-11-21-navigation-design.md (section 2.8 naming)`<br>`all docs pages` | `craft/what-is-machine-learning` | D3 |
| `resources/changelog` | Changelog | What changed in mlflow, newest first. | 2026-11 | `docs/revamp/release_notes_pycaret4.md (Studio v2 session block; rewrite in product language)` | - | D6 |

## 4. Learning curriculum (13 modules, 66 lessons)

Writers fill `apps/learn/content/lessons/en/<module>/<lesson>.mdx` (stub has the
frontmatter: objectives, prerequisites, docs, tryIt; and a WRITER BRIEF). URL =
`learning.mymlflow.com/<module>/<lesson>/`. Order inside a module is the order in
`content/curriculum.json`.

### 1. `craft` — The data-scientist craft / El oficio del científico de datos

How data scientists frame problems, plan the work and talk about results.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `craft/what-is-machine-learning` | What machine learning is (and is not) | beginner, 10 | Explain the difference between rules and learned models<br>Name the main kinds of ML problems<br>Recognise problems ML should not be used for | - | Diagram: rules vs learned function. Supervised vs unsupervised. Examples per task type in mlflow. | `use-cases`: Browse the use-case gallery | `getting-started/what-is-mlflow` | L1 |
| `craft/problem-framing` | Framing a problem for machine learning | beginner, 10 | Define a target and the unit of prediction<br>Choose a task type from the question<br>Write a success criterion before modeling | `craft/what-is-machine-learning` | Worked example: churn. Pitfall: predicting something you cannot act on. | `pipelines`: Create a pipeline and pick the task | `concepts/workspaces-and-projects`, `guides/pipelines/templates-and-wizard` | L1 |
| `craft/ml-workflow` | The machine learning workflow | beginner, 10 | Describe each stage of the workflow<br>Explain why the loop never really ends<br>Map each stage to a screen in mlflow | `craft/what-is-machine-learning` | Diagram: the six-step loop (matches the Overview stepper). | `overview`: Open your project Overview | `getting-started/tour`, `concepts/pipelines` | L1 |
| `craft/working-with-stakeholders` | Working with stakeholders | beginner, 10 | Translate a metric into business impact<br>Set expectations about uncertainty<br>Present results with a baseline and caveats | `craft/problem-framing` | Cost matrix example; one-page model summary; model card as communication. | `runs`: Open a run and its model card | `guides/runs/read-a-run`, `guides/ai-advisor` | L1 |
| `craft/baselines` | Baselines: start simple | beginner, 10 | Build a majority-class and a mean baseline<br>Use a baseline to judge whether ML adds value<br>Avoid comparing against straw men | `craft/ml-workflow` | mlflow trains a dummy baseline in compare runs (baseline row on the leaderboard). | `runs`: Find the baseline on a leaderboard | `concepts/runs-and-model-candidates` | L1 |

### 2. `data` — Data / Datos

Know your data before you model it: types, exploration, missing values, outliers, leakage and splits.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `data/data-types` | Data types: numbers, categories, text and dates | beginner, 10 | Tell numeric, categorical, ordinal, text and date columns apart<br>Spot numbers that are really categories<br>Choose a first preprocessing step per type | - | Examples from the juice and titanic samples; IDs and zip codes as traps. | `data`: Open a dataset profile | `concepts/data`, `guides/data/explore` | L1 |
| `data/exploratory-data-analysis` | Exploratory data analysis | beginner, 10 | Read distributions and summary statistics<br>Use correlations without over-trusting them<br>Write down questions EDA raises | `data/data-types` | Checklist of EDA questions; correlation is not causation; Anscombe-style diagram. | `data`: Read the data profile | `guides/data/explore`, `guides/notebooks-and-analyses` | L1 |
| `data/missing-values` | Missing values | beginner, 10 | Distinguish the three missingness mechanisms<br>Measure missingness per column<br>Decide between dropping, imputing and flagging | `data/exploratory-data-analysis` | Link forward to features/imputation for strategies. | `data`: Check the Missing tab | `guides/data/explore`, `modeling/preprocessing` | L1 |
| `data/outliers` | Outliers | beginner, 10 | Detect outliers with IQR and z-scores<br>Separate data errors from real extremes<br>Choose between clipping, winsorizing, transforming and keeping | `data/exploratory-data-analysis` | mlflow steps: winsorization, outlier_treatment (clip); profile 'many outliers' signal. | `pipelines`: Add a winsorization step | `modeling/preprocessing`, `guides/data/explore` | L2 |
| `data/data-leakage` | Data leakage | intermediate, 12 | Recognise target leakage and train-test contamination<br>Explain why preprocessing must be fit per fold<br>Use the leakage signal in the data profile | `data/train-test-split` | Profile leakage signal (association >= 0.80); steps fit inside each fold; group leakage. | `data`: Look for leakage warnings | `concepts/pipelines`, `modeling/cross-validation`, `guides/data/explore` | L2 |
| `data/train-test-split` | Splitting data: train, validation and test | beginner, 10 | Explain the role of train, validation and test sets<br>Choose a split size<br>Pick stratified, grouped or time-ordered splits | `data/data-types` | mlflow default train_size 0.7; folds inside the training part; link to CV lesson. | `pipelines`: Open the cross-validation settings | `modeling/cross-validation` | L2 |
| `data/imbalanced-data` | Imbalanced classes | intermediate, 12 | Measure class imbalance<br>Pick metrics that respect the minority class<br>Compare class weights, resampling and threshold moves | `evaluation/classification-metrics` | Profile imbalance signal (ratio 3 warn, 10 severe). | `data`: Check the imbalance signal | `tasks/classification`, `guides/data/explore` | L2 |

### 3. `features` — Feature engineering and preprocessing / Ingeniería de variables y preprocesamiento

Turn raw columns into inputs a model can learn from.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `features/scaling` | Scaling and normalization | beginner, 10 | Apply standard, min-max, robust and max-abs scaling<br>Know which algorithms care about scale<br>Fit scalers on training data only | `data/data-types` | mlflow steps: standard_scaler, minmax_scaler, robust_scaler, maxabs_scaler. | `pipelines`: Add a scaler step | `modeling/preprocessing` | L2 |
| `features/encoding` | Encoding categorical variables | beginner, 10 | Choose an encoding by cardinality and model type<br>Avoid target-encoding leakage<br>Handle unseen categories | `data/data-types` | mlflow steps: one_hot, ordinal, label, frequency, target, binary encoding. | `pipelines`: Add an encoding step | `modeling/preprocessing` | L2 |
| `features/imputation` | Imputation strategies | beginner, 10 | Choose an imputation strategy per column<br>Explain how imputation shrinks variance<br>Add a missing-indicator when missingness is informative | `data/missing-values` | mlflow step: imputation (mean, median, most_frequent, constant + fill_value). | `pipelines`: Add an imputation step | `modeling/preprocessing` | L2 |
| `features/transformations` | Transformations: log, power and binning | intermediate, 12 | Use log and power transforms on skewed data<br>Know when binning helps or hurts<br>Transform a regression target and invert predictions | `features/scaling` | mlflow steps: log_transform, power_transformer; time-series target transforms. | `pipelines`: Add a power transform | `modeling/preprocessing`, `tasks/regression` | L2 |
| `features/feature-engineering` | Creating features | intermediate, 12 | Extract date parts and encode cycles<br>Build ratio and interaction features<br>Turn text into numbers (TF-IDF, embeddings) | `features/encoding` | mlflow steps: date_extraction, cyclical_encoding, tfidf, bag_of_words, svd_text_features. | `pipelines`: Add date features | `modeling/preprocessing` | L3 |
| `features/pca` | Principal component analysis (PCA) | intermediate, 14 | Explain components as directions of maximum variance<br>Read explained variance<br>Decide when PCA helps a model | `features/scaling` | Diagram: 2D cloud with principal axes. mlflow step: pca. | `pipelines`: Add a PCA step | `modeling/preprocessing` | L3 |
| `features/feature-selection` | Feature selection | intermediate, 12 | Apply low-variance and correlation filters<br>Use model-based importance for selection<br>Select features inside cross-validation | `features/pca` | mlflow steps: low_variance_removal, correlation_removal (0.95), feature_selection (ExtraTrees median). | `pipelines`: Add a feature selection step | `modeling/preprocessing` | L3 |

### 4. `supervised` — Supervised learning / Aprendizaje supervisado

Regression, classification, loss functions, overfitting and regularization.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `supervised/regression-basics` | Regression | beginner, 10 | Define regression with inputs, target and loss<br>Read residuals<br>Pick a first regression metric | `craft/problem-framing` | Diagram: fitted line and residuals. Juice? Use diamond price sample. | `pipelines`: Train a regression pipeline | `tasks/regression` | L3 |
| `supervised/classification-basics` | Classification | beginner, 10 | Define binary and multiclass classification<br>Explain scores, probabilities and thresholds<br>Read a decision boundary | `craft/problem-framing` | Diagram: 2D boundary. Juice sample (Purchase). | `pipelines`: Train a classification pipeline | `tasks/classification` | L3 |
| `supervised/loss-functions` | Loss functions and gradient descent | intermediate, 14 | Define squared, absolute and log loss<br>Explain gradient descent and the learning rate<br>Relate loss to metric | `supervised/regression-basics` | Diagram: loss bowl with steps. Learning rate too big/small. | `runs`: Look at a model's parameters | `modeling/hyperparameters` | L3 |
| `supervised/overfitting-bias-variance` | Overfitting and the bias-variance trade-off | intermediate, 15 | see lesson | see lesson | Complete exemplar | see lesson | see lesson | EXEMPLAR |
| `supervised/regularization` | Regularization | intermediate, 14 | Explain L1 and L2 penalties<br>Predict the effect of the penalty strength<br>Use L1 for sparse feature selection | `supervised/overfitting-bias-variance` | mlflow algorithms: ridge, lasso, en; C in logistic regression. | `pipelines`: Compare ridge and lasso | `modeling/algorithms`, `modeling/hyperparameters` | L3 |

### 5. `algorithms` — Algorithms explained / Algoritmos explicados

How the most used algorithms work, what they assume and when to pick them.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `algorithms/linear-regression` | Linear regression | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `supervised/regression-basics` | mlflow algorithm ids: lr, ridge, lasso, en. Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |
| `algorithms/logistic-regression` | Logistic regression | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `supervised/classification-basics` | mlflow algorithm ids: lr (classification). Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |
| `algorithms/decision-trees` | Decision trees | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `supervised/classification-basics` | mlflow algorithm ids: dt. Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |
| `algorithms/random-forests` | Random forests | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `algorithms/decision-trees` | mlflow algorithm ids: rf, et. Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |
| `algorithms/gradient-boosting` | Gradient boosting (XGBoost, LightGBM, CatBoost) | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `algorithms/decision-trees` | mlflow algorithm ids: gbc, gbr, xgboost, lightgbm, catboost. Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |
| `algorithms/support-vector-machines` | Support vector machines | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `supervised/classification-basics` | mlflow algorithm ids: svm, rbfsvm. Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |
| `algorithms/k-nearest-neighbors` | k-nearest neighbours | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `features/scaling` | mlflow algorithm ids: knn. Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |
| `algorithms/naive-bayes` | Naive Bayes | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `supervised/classification-basics` | mlflow algorithm ids: nb. Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |
| `algorithms/neural-networks` | Neural networks: the basics | intermediate, 14 | Explain how the algorithm makes a prediction<br>Name its key hyperparameters and their effect<br>Say when it is a good or bad first choice | `supervised/loss-functions` | mlflow algorithm ids: mlp, torch_mlp, keras_mlp. Diagram of the mechanism. Hyperparameter tooltips come from param_knowledge.py. | `pipelines`: Add this algorithm to a pipeline | `modeling/algorithms`, `modeling/hyperparameters` | L4 |

### 6. `evaluation` — Evaluation / Evaluación

Measure what matters: metrics per task, curves, calibration and cross-validation.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `evaluation/regression-metrics` | Regression metrics: MAE, RMSE, R2 and MAPE | beginner, 10 | Compute MAE, RMSE, R2 and MAPE<br>Explain why RMSE punishes large errors<br>Avoid MAPE traps near zero | `supervised/regression-basics` | Leaderboard columns for regression; lower-is-better flags. | `runs`: Sort a regression leaderboard | `modeling/metrics`, `tasks/regression` | L5 |
| `evaluation/classification-metrics` | Classification metrics: accuracy, precision, recall, F1 | beginner, 10 | Compute accuracy, precision, recall and F1<br>Pick a metric from the cost of each error<br>Read macro and weighted averages | `supervised/classification-basics` | Leaderboard columns for classification (Accuracy, AUC, Recall, Prec., F1, Kappa, MCC). | `runs`: Sort a classification leaderboard | `modeling/metrics`, `tasks/classification` | L5 |
| `evaluation/confusion-matrix` | The confusion matrix | beginner, 10 | Read true/false positives and negatives<br>Derive precision and recall from the matrix<br>Read a multiclass confusion matrix | `evaluation/classification-metrics` | mlflow plot: confusion_matrix. | `runs`: Open the confusion matrix plot | `guides/runs/read-a-run` | L5 |
| `evaluation/roc-auc` | ROC curves and AUC | intermediate, 12 | Build a ROC curve from thresholds<br>Interpret AUC as a ranking probability<br>Know when ROC AUC is too optimistic | `evaluation/confusion-matrix` | mlflow plot: roc_curve. | `runs`: Open the ROC curve | `modeling/metrics`, `tasks/classification` | L5 |
| `evaluation/precision-recall-curves` | Precision-recall curves and thresholds | intermediate, 12 | Read a precision-recall curve<br>Choose a threshold from business costs<br>Compare PR AUC and ROC AUC on imbalanced data | `evaluation/roc-auc` | mlflow plots: pr_curve, threshold_curve. | `runs`: Open the threshold plot | `tasks/classification` | L5 |
| `evaluation/calibration` | Calibration: can you trust the probabilities | advanced, 12 | Read a calibration (reliability) curve<br>Explain Platt scaling and isotonic calibration<br>Know when calibration matters | `evaluation/roc-auc` | mlflow plot: calibration_curve; CalibratedCV container. | `runs`: Open the calibration curve | `tasks/classification` | L5 |
| `evaluation/cross-validation` | Cross-validation (k-fold, stratified, group, time series) | intermediate, 15 | see lesson | see lesson | Complete exemplar | see lesson | see lesson | EXEMPLAR |

### 7. `tuning` — Hyperparameter tuning / Ajuste de hiperparámetros

Search for better settings without fooling yourself.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `tuning/hyperparameters` | Parameters and hyperparameters | beginner, 10 | Tell learned parameters from hyperparameters<br>Read a hyperparameter tooltip<br>Explain why defaults are a strong baseline | `supervised/overfitting-bias-variance` | mlflow Automatic vs Manual mode; tooltips (what, range, effect). | `pipelines`: Switch an algorithm to Manual | `modeling/hyperparameters` | L5 |
| `tuning/search-strategies` | Grid, random and Bayesian search | intermediate, 14 | Compare grid, random and Bayesian (TPE) search<br>Size a search budget<br>Read a tuning history | `tuning/hyperparameters`, `evaluation/cross-validation` | mlflow tuning: random (10 iters default), grid, optuna TPE (20 trials, 600 s). | `runs`: Tune a model candidate | `modeling/hyperparameters`, `guides/runs/improve-a-model` | L5 |
| `tuning/validation-overfitting` | Overfitting the validation set | advanced, 12 | Explain selection bias from many trials<br>Keep a final hold-out<br>Use nested cross-validation when it matters | `tuning/search-strategies` | mlflow hold-out (train_size) vs CV score on the leaderboard. | `runs`: Compare CV and hold-out scores | `modeling/cross-validation` | L5 |

### 8. `ensembles` — Ensembles / Ensambles

Combine models: bagging, boosting, blending and stacking.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `ensembles/why-ensembles-work` | Why ensembles work | intermediate, 10 | Explain error reduction from diverse models<br>Tell variance reduction from bias reduction<br>Know when an ensemble is not worth it | `supervised/overfitting-bias-variance` | Diagram: several noisy fits averaging to a smooth one. | `runs`: Select candidates for an ensemble | `guides/runs/improve-a-model` | L6 |
| `ensembles/bagging` | Bagging | intermediate, 10 | Describe bootstrap sampling<br>Explain why bagging cuts variance<br>Relate bagging to random forests | `ensembles/why-ensembles-work` | mlflow: Bagging on a single trial (n_estimators). | `runs`: Bag a model candidate | `guides/runs/improve-a-model` | L6 |
| `ensembles/boosting` | Boosting | intermediate, 10 | Explain sequential error correction<br>Compare AdaBoost and gradient boosting<br>Control boosting overfitting with learning rate and depth | `ensembles/why-ensembles-work` | mlflow: Boosting on a single trial; ada, gbc/gbr algorithms. | `runs`: Boost a model candidate | `guides/runs/improve-a-model`, `modeling/algorithms` | L6 |
| `ensembles/blending-and-stacking` | Blending and stacking | advanced, 14 | Blend with soft, hard or average voting<br>Stack with a meta-learner trained out of fold<br>Avoid stacking leakage | `ensembles/why-ensembles-work`, `evaluation/cross-validation` | mlflow: Blend/Stack 2-10 members; meta-learners lr, rf, dt (clf) and lr, ridge, rf (reg). | `runs`: Blend or stack from the leaderboard | `guides/runs/improve-a-model` | L6 |

### 9. `unsupervised` — Unsupervised learning / Aprendizaje no supervisado

Find structure without labels: clustering, anomalies and dimensionality reduction.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `unsupervised/clustering` | Clustering: k-means, hierarchical and density-based | intermediate, 14 | Explain k-means, hierarchical and DBSCAN<br>Know why scaling matters for clustering<br>Describe clusters in business terms | `features/scaling` | mlflow ids: kmeans, hclust, dbscan, optics, birch, ap, meanshift, sc, kmodes. | `use-cases`: Try the Customer segmentation use case | `tasks/clustering` | L6 |
| `unsupervised/evaluating-clusters` | Evaluating clusters | intermediate, 10 | Read silhouette scores and plots<br>Use the elbow method with care<br>Validate clusters with domain knowledge | `unsupervised/clustering` | mlflow plots: elbow_curve, silhouette_curve, silhouette_plot, cluster_distribution. | `runs`: Open the silhouette plot | `tasks/clustering`, `modeling/metrics` | L6 |
| `unsupervised/anomaly-detection` | Anomaly detection | intermediate, 10 | Explain isolation forest and LOF<br>Set a contamination rate<br>Evaluate anomalies without labels | `unsupervised/clustering` | mlflow ids: iforest, lof, knn, svm, pca, mcd, abod, cof, histogram, sod, sos, cluster. | `pipelines`: Create an anomaly detection pipeline | `tasks/anomaly-detection` | L6 |
| `unsupervised/dimensionality-reduction` | Dimensionality reduction for exploration | advanced, 10 | Compare linear and non-linear reduction<br>Read a 2D embedding with care<br>Use reduction for features versus for plots | `features/pca` | Contrast with features/pca (modeling use) - this lesson is about exploration. | `pipelines`: Add a PCA step and compare | `modeling/preprocessing` | L6 |

### 10. `time-series` — Time series / Series temporales

Trend, seasonality, stationarity, forecasting models and honest backtests.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `time-series/components` | Trend, seasonality and noise | intermediate, 10 | Identify trend, seasonality and residual<br>Choose additive or multiplicative decomposition<br>Read ACF and PACF plots | `data/exploratory-data-analysis` | mlflow plots: decomposition, acf, pacf. | `runs`: Open the decomposition plot | `tasks/time-series` | L7 |
| `time-series/stationarity` | Stationarity and differencing | advanced, 10 | Define stationarity<br>Use differencing and log transforms<br>Read a unit-root test result | `time-series/components` | mlflow target transforms for time series (scalers, power, log). | `pipelines`: Add a target transform | `tasks/time-series` | L7 |
| `time-series/forecasting-models` | Forecasting models | intermediate, 15 | Explain naive, ETS, ARIMA and Theta<br>Know when regression forecasters (cds_dt) help<br>Pick a horizon-appropriate model | `time-series/stationarity` | mlflow ids: naive, snaive, ets, arima, auto_arima, theta, prophet, *_cds_dt. | `pipelines`: Train a forecasting pipeline | `tasks/time-series`, `modeling/algorithms` | L7 |
| `time-series/backtesting` | Backtesting forecasts | intermediate, 10 | Run an expanding-window backtest<br>Compare expanding and sliding windows<br>Read MASE and why it beats MAPE | `time-series/forecasting-models`, `evaluation/cross-validation` | mlflow folds: expanding/rolling or sliding; MASE default metric. | `runs`: Open the Forecast tab | `modeling/cross-validation`, `tasks/time-series` | L7 |

### 11. `interpretability` — Interpretability / Interpretabilidad

Explain what a model learned and why it made a prediction.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `interpretability/feature-importance` | Feature importance | intermediate, 10 | Compare impurity and permutation importance<br>Spot importance artefacts from correlated features<br>Explain importance to a stakeholder | `algorithms/random-forests` | mlflow plots: feature_importance, permutation_importance. | `runs`: Open the feature importance plot | `guides/runs/improve-a-model` | L7 |
| `interpretability/shap` | SHAP values | advanced, 14 | Explain Shapley values intuitively<br>Read a SHAP summary and a single-row explanation<br>Know SHAP's cost and limits | `interpretability/feature-importance` | Check whether mlflow exposes SHAP; if not, say how to compute it from a downloaded model. | `runs`: Download a model to explain | `deploy/download-model` | L7 |
| `interpretability/partial-dependence` | Partial dependence and individual effects | advanced, 10 | Read partial dependence and ICE plots<br>Spot interactions<br>Avoid extrapolation in sparse regions | `interpretability/feature-importance` | Check whether mlflow has this plot; otherwise compute from a downloaded model. | `runs`: Explore a model candidate | `deploy/download-model` | L7 |

### 12. `mlops` — MLOps / MLOps

Ship, monitor and maintain models in production.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `mlops/deployment` | Deploying a model | beginner, 10 | Choose batch or real-time serving<br>Explain versioned, immutable deployments<br>Plan a rollback | `craft/ml-workflow` | mlflow: endpoints with slugs, auth modes, versions; deployment kits. | `deployments`: Deploy and test a model | `guides/deployments/deploy-and-test`, `deploy/overview` | L8 |
| `mlops/monitoring` | Monitoring models in production | beginner, 10 | List what to monitor and why<br>Separate service health from model health<br>Set alert thresholds that avoid noise | `mlops/deployment` | mlflow: Predictions, Errors, p50, p95; Monitor tab; external deployments. | `deployments`: Open the Monitor tab | `monitoring/drift-and-alerts`, `monitoring/external-models` | L8 |
| `mlops/drift` | Data drift and concept drift | intermediate, 14 | Tell data drift from concept drift<br>Compute and read PSI<br>Choose a baseline and a window | `mlops/monitoring` | mlflow: PSI 10 quantile buckets, threshold 0.2, buckets none/mild/moderate/severe, Cramer's V. | `deployments`: Read a drift report | `monitoring/drift-and-alerts` | L8 |
| `mlops/retraining` | Retraining strategies | intermediate, 10 | Compare scheduled and drift-triggered retraining<br>Use a champion-challenger margin<br>Keep every decision auditable and reversible | `mlops/drift` | mlflow guarded retrain: margin absolute/relative, RetrainDecision rows, rollback. | `deployments`: Set up retraining | `monitoring/retraining`, `guides/settings/integrations-and-automation` | L8 |
| `mlops/reproducibility` | Reproducibility and versioning | beginner, 10 | List what must be versioned<br>Use immutable artifacts and lineage<br>Reproduce a past result | `craft/ml-workflow` | mlflow: pipeline versions, dataset versions, registry versions, lineage. | `models`: Open a model's lineage | `guides/models/registry`, `concepts/models-and-registry` | L8 |

### 13. `responsible-ml` — Responsible ML / ML responsable

Fairness, privacy and documentation.

| Lesson | Title | Level, min | Objectives | Prereqs | Writer notes (outline specifics) | Try it (`/go/<section>`) | Docs | Batch |
|---|---|---|---|---|---|---|---|---|
| `responsible-ml/fairness` | Fairness | intermediate, 14 | Define group fairness metrics<br>Find bias sources in data and labels<br>Know mitigation options and their trade-offs | `evaluation/classification-metrics` | Use cohorts (trial cohorts endpoint) if exposed in UI; otherwise describe manual slicing. | `runs`: Compare metrics across groups | `guides/runs/read-a-run` | L8 |
| `responsible-ml/privacy` | Privacy and sensitive data | beginner, 10 | Identify personal and sensitive data<br>Apply data minimisation<br>Use roles, private projects and audit logs | `craft/problem-framing` | mlflow: roles, private projects (project_default_role none), audit log, secrets encryption. | `settings`: Review members and roles | `concepts/roles-and-permissions`, `security/overview` | L8 |
| `responsible-ml/model-documentation` | Documenting models | beginner, 10 | List the sections of a model card<br>Write intended use and limitations<br>Keep documentation next to the version | `craft/working-with-stakeholders` | mlflow: Model card page/tab for a model candidate. | `runs`: Open a model card | `guides/models/registry`, `guides/runs/improve-a-model` | L8 |

## 5. Writer and translator batches

Writers are **Sonnet**, one batch per agent, each in its own worktree off
`feat/studio-v2-docs`. Batches touch disjoint files (their own MDX pages; lesson
writers may add new files under `apps/learn/components/diagrams/`), so they merge
without conflicts. Translators are **Haiku**, one batch per agent, started after the
matching writer batch has merged; they only create files under `content/docs/es/` or
`content/lessons/es/`.

### 5.1 Docs writers (Sonnet)

| Batch | Pages (slug under /docs) |
|---|---|
| D1 Getting started and concepts (11) | `(index)`, `getting-started/what-is-mlflow`, `getting-started/sign-in`, `getting-started/tour`, `concepts/workspaces-and-projects`, `concepts/data`, `concepts/pipelines`, `concepts/runs-and-model-candidates`, `concepts/models-and-registry`, `concepts/deployments-and-monitoring`, `concepts/roles-and-permissions` |
| D2 Build guides (10) | `guides/data/add-data`, `guides/data/connections`, `guides/data/explore`, `guides/pipelines/pipeline-studio`, `guides/pipelines/templates-and-wizard`, `guides/runs/read-a-run`, `guides/runs/improve-a-model`, `guides/models/registry`, `guides/notebooks-and-analyses`, `guides/ai-advisor` |
| D3 Ship, settings, monitoring, security, resources (11) | `guides/deployments/deploy-and-test`, `guides/deployments/batch-predictions`, `guides/settings/workspace-settings`, `guides/settings/integrations-and-automation`, `guides/account`, `monitoring/drift-and-alerts`, `monitoring/retraining`, `monitoring/external-models`, `security/overview`, `resources/faq`, `resources/glossary` |
| D4 Tasks and modeling reference (10) | `tasks/classification`, `tasks/regression`, `tasks/clustering`, `tasks/anomaly-detection`, `tasks/time-series`, `modeling/preprocessing`, `modeling/algorithms`, `modeling/hyperparameters`, `modeling/cross-validation`, `modeling/metrics` |
| D5 Deploy anywhere and install (10) | `deploy/overview`, `deploy/docker`, `deploy/aws`, `deploy/azure`, `deploy/gcp`, `deploy/kubernetes`, `deploy/download-model`, `self-hosting/install`, `self-hosting/configuration`, `self-hosting/domains-and-tls` |
| D6 Developers and operations (11) | `api/overview`, `api/authentication`, `api/errors-and-rate-limits`, `api/pagination-and-idempotency`, `api/webhooks`, `sdk/python`, `mcp/server`, `self-hosting/backups-and-upgrades`, `self-hosting/kubernetes`, `self-hosting/platform-admin`, `resources/changelog` |
| Exemplars (done) | `getting-started/quickstart`, `api/api-keys` |

### 5.2 Lesson writers (Sonnet)

| Batch | Lessons |
|---|---|
| L1 Craft and data I (8) | `craft/what-is-machine-learning`, `craft/problem-framing`, `craft/ml-workflow`, `craft/working-with-stakeholders`, `craft/baselines`, `data/data-types`, `data/exploratory-data-analysis`, `data/missing-values` |
| L2 Data II and preprocessing (8) | `data/outliers`, `data/data-leakage`, `data/train-test-split`, `data/imbalanced-data`, `features/scaling`, `features/encoding`, `features/imputation`, `features/transformations` |
| L3 Features and supervised (7) | `features/feature-engineering`, `features/pca`, `features/feature-selection`, `supervised/regression-basics`, `supervised/classification-basics`, `supervised/loss-functions`, `supervised/regularization` |
| L4 Algorithms (9) | `algorithms/linear-regression`, `algorithms/logistic-regression`, `algorithms/decision-trees`, `algorithms/random-forests`, `algorithms/gradient-boosting`, `algorithms/support-vector-machines`, `algorithms/k-nearest-neighbors`, `algorithms/naive-bayes`, `algorithms/neural-networks` |
| L5 Evaluation and tuning (9) | `evaluation/regression-metrics`, `evaluation/classification-metrics`, `evaluation/confusion-matrix`, `evaluation/roc-auc`, `evaluation/precision-recall-curves`, `evaluation/calibration`, `tuning/hyperparameters`, `tuning/search-strategies`, `tuning/validation-overfitting` |
| L6 Ensembles and unsupervised (8) | `ensembles/why-ensembles-work`, `ensembles/bagging`, `ensembles/boosting`, `ensembles/blending-and-stacking`, `unsupervised/clustering`, `unsupervised/evaluating-clusters`, `unsupervised/anomaly-detection`, `unsupervised/dimensionality-reduction` |
| L7 Time series and interpretability (7) | `time-series/components`, `time-series/stationarity`, `time-series/forecasting-models`, `time-series/backtesting`, `interpretability/feature-importance`, `interpretability/shap`, `interpretability/partial-dependence` |
| L8 MLOps and responsible ML (8) | `mlops/deployment`, `mlops/monitoring`, `mlops/drift`, `mlops/retraining`, `mlops/reproducibility`, `responsible-ml/fairness`, `responsible-ml/privacy`, `responsible-ml/model-documentation` |
| Exemplars (done) | `supervised/overfitting-bias-variance`, `evaluation/cross-validation` |

### 5.3 Translators (Haiku)

| Batch | Source | Notes |
|---|---|---|
| T-D1 .. T-D6 | the pages of D1 .. D6 | T-D1 also `getting-started/quickstart`; T-D6 also `api/api-keys` (both can start now) |
| T-L1 .. T-L8 | the lessons of L1 .. L8 | T-L3 also `supervised/overfitting-bias-variance`; T-L5 also `evaluation/cross-validation` (both can start now) |

Each translator follows section 9 and finishes with `node scripts/i18n.mjs stamp <slug>`
per page and a build of the app it touched.

## 6. Facts writers must know (code vs. docs, found in Phase 1)

Write what the code does today; where the UI and the API disagree, document the
UI and mention the API in a note. Do not document a gap as a feature.

- **Navigation:** project nav Overview, Data, Pipelines, Runs, Models, Deployments;
  workspace nav Projects, Data, Models, Deployments + Settings; user menu Account,
  API keys, Platform admin, Sign out (`apps/web/src/nav/routes.ts`, `nav.json`).
- **Sign-up is off by default** (`PYCARET_ALLOW_PUBLIC_SIGNUP=false`); accounts come
  from an administrator.
- **Two ways to train in Pipeline Studio:** header **Execute** (runs the saved
  selection, stays on canvas) and **Train N algorithms** in the Model selection block
  (training overlay, then opens the run). Prefer "Train" in docs.
- **Pipeline Studio's New pipeline dialog lists only CSV-kind datasets**
  (`PipelineStudioList.tsx` filters `kind === 'csv_upload'`), although Add data accepts
  Excel and Parquet. Document it as a current limitation (web fix W-FIX1).
- **API key UI** only offers the **predict** and (superusers) **admin** checkboxes; no
  boxes = read + write + predict. Read-only keys need the API. The UI does not show
  `last_used_at` or scopes.
- **Docs location of API keys** is Account > API keys (`/account?tab=api-keys`); the SDK
  and MCP READMEs say "Settings > API keys" (stale).
- **Errors:** `{detail}`; structured `{code, message}` for `email_unverified` (403) and
  `plan_limit` (402). `docs/api/README.md` omits 402.
- **Pagination:** `limit` + `offset` only (no cursors yet); some lists return bare arrays.
- **Deployment detail tabs:** Overview, Test, Monitor, Versions. The test card is "Test a
  prediction", button "Send request" (there is no "Test endpoint" label).
- **Registry deploy dialog** labels api-key and public modes "(V2)" though the API
  supports them (web fix W-FIX2).
- **Leaderboard ranking metric:** engine rank when present; say "the caption states the
  metric it is ranked by" rather than naming a fixed metric.
- **`external_deployments.py` is monitoring for models served elsewhere**, not a deploy
  target. Kit targets: docker, aws-ecs, aws-sagemaker, azure-containerapps,
  gcp-cloudrun, kubernetes. Export formats: python_script, notebook, joblib, pickle,
  onnx, mlflow, bundle, kit.
- **CHANGELOG.md is legacy engine history** — do not use it for `resources/changelog`;
  use the Studio v2 block of `docs/revamp/release_notes_pycaret4.md`, rewritten in
  product language without internal names.
- Remaining "PyCaret" strings in the app UI (e.g. `workspaces.json` `emptyBody`) must not
  be quoted; describe the screen instead and list them for W-FIX3.

## 7. Docs authoring guide

**Frontmatter** (keys are fixed; same keys in every locale):

```yaml
---
title: "Connect a database"          # sidebar + H1 + <title>
description: "One sentence."          # under the H1, meta description, OG, search
status: complete                      # stub | draft | complete  (stub = noindex)
updated: "2026-11-22"
lessons:                              # learning lessons for "Learn the theory" (module/lesson)
  - "data/exploratory-data-analysis"
---
```

**Rules**

1. Accuracy first: read the files in the WRITER BRIEF; quote UI labels exactly from
   `apps/web/src/i18n/locales/en/*.json`, in **bold**. Never invent numbers, limits,
   or features; when the code has a default, say it is a default.
2. Product name "mlflow"; never PyCaret, GitHub, open source, internal ticket ids
   (T22, DEVAPI...) or file paths in reader-facing text.
3. Second person, present tense, short sentences, task first. One H1 (the title is
   rendered for you; start the body without `#`). Use `##` and `###` only.
4. Delete the `WRITER BRIEF` comment and every `{/* TODO */}`, set `status: complete`.
5. Links: root-relative to other docs (`/docs/api/api-keys/`, with trailing slash),
   absolute to the app (`https://app.mymlflow.com`). Never hard-code `/es/`.
6. MDX: escape `<`, `>` and `{` in prose (or put them in backticks). Put a blank line
   before and after every component tag that wraps Markdown.
7. Components:
   - `<Steps>` + `### Step title` for procedures.
   - `<Note>`, `<Tip>`, `<Warning title="...">` sparingly (max ~3 per page).
   - `<Tabs group="client"><Tab label="curl">...</Tab><Tab label="Python SDK">...</Tab><Tab label="MCP">...</Tab></Tabs>`
     for the same task in several clients; reuse the group name `client`.
   - Code fences with a language; ```` ```bash title="deploy.sh" ```` for a file name.
   - `<Endpoint method="POST" path="/api/v1/..." />` before a request example.
   - `<Screenshot src="/docs/img/<slug>-<what>.png" alt="What it shows" />`: images go to
     `apps/site/public/docs/img/`; until they exist a labelled placeholder renders.
     Capture at 1440 px wide, light mode, real data from the dev stack.
   - `<CardGrid><Card title="..." href="/docs/...">One line.</Card></CardGrid>` for "Next steps".
   - `<Kbd>`, `<Badge>`, Markdown tables for reference material.
8. End task pages with a short "Next steps" or "Related" card grid.
9. Verify: `cd apps/site && npm ci && npm run build` (Turbopack needs a real
   `node_modules`, not a junction) and `npm run typecheck`; then from `apps/learn`,
   `npm run catalogs` to check `lessons:` links.

Exemplars to match: `content/docs/en/getting-started/quickstart.mdx` (task page),
`content/docs/en/api/api-keys.mdx` (reference page).

## 8. Lesson authoring guide

**Frontmatter** (keys fixed; see the exemplars):

```yaml
---
title: "..."
description: "One sentence."
status: complete                # stub | draft | complete
updated: "2026-11-22"
level: beginner                 # beginner | intermediate | advanced
minutes: 12
objectives: ["...", "...", "..."]      # 3, each starting with a verb
prerequisites: ["module/lesson"]       # must exist in the curriculum
docs: ["modeling/cross-validation"]    # mymlflow.com docs slugs
tryIt:
  section: pipelines            # overview|data|pipelines|runs|models|deployments|use-cases|settings|account
  label: "What to try"
  steps: ["Click path 1", "Click path 2"]   # real UI labels
quiz:                           # exactly 3
  - q: "Question?"
    options: ["A", "B", "C", "D"]
    answer: 1                   # 0-based index of the correct option
    explain: "Why, in one or two sentences."
---
```

**Body**: exactly these H2 sections, in order: `## Intuition`, `## Picture it`,
`## The math`, `## Worked example`, optional `## How mlflow does it`,
`## Common mistakes`. Objectives, Try it, docs links, quiz and next lesson are
rendered from the frontmatter — do not write them in the body.

- **Intuition first**: an everyday analogy, then the idea in plain words, before any formula.
- **Picture it**: at least one diagram, wrapped in
  `<Figure caption="..."><MyDiagram /></Figure>`. Create
  `apps/learn/components/diagrams/MyDiagram.tsx` with a default export (inline SVG,
  `viewBox`, `className="h-auto w-full"`, `role="img"` + `aria-label`, Tailwind token
  classes such as `fill-accent-500`, `stroke-ink-300`, `fill-ink-500 text-[10px]`; labels as
  props with English defaults so translations can pass their own words). No client JS,
  no external images. The file name is the tag; the index is generated at build.
  Reuse existing diagrams with props when they fit (`CrossValidationFolds variant=...`).
- **The math**: KaTeX via `<M tex="..." />` inline and `<MathBlock tex="..." />` for
  display. Write TeX as-is inside the double quotes (backslashes are literal; avoid
  double quotes inside). An invalid formula fails the build. Define every symbol.
- **Worked example**: concrete numbers. Either computed (say how: dataset, model,
  settings; ideally reproducible with scikit-learn) or explicitly labelled illustrative.
  Tie it to an mlflow sample dataset or screen when natural.
- **How mlflow does it** (optional): facts from the code only (strategies, defaults,
  limits, labels), linking to the docs page.
- **Common mistakes**: 4-6 bullets, each "mistake. Why it hurts. What to do instead."
- Links to other lessons are root-relative: `/evaluation/cross-validation/`.
- Length: 900-1,600 words. Same MDX escaping rules as section 7.
- Verify: `cd apps/learn && npm ci && npm run build && npm run catalogs`.

Exemplars: `content/lessons/en/supervised/overfitting-bias-variance.mdx`,
`content/lessons/en/evaluation/cross-validation.mdx`.

## 9. Translation guide (Haiku)

1. Copy `content/<docs|lessons>/en/<slug>.mdx` to the same path under `es/`.
2. Translate into neutral Latin-American/European Spanish (tú form, no regionalisms):
   prose, headings, table text, callout titles, card titles/text, alt text, captions,
   and frontmatter `title`, `description`, `objectives`, `tryIt.label`, `tryIt.steps`,
   quiz `q`, `options`, `explain`.
3. Do **not** translate or change: slugs, links/hrefs, code blocks, inline code, API
   paths, header names, JSON keys, frontmatter keys, `status`, `updated`, `lessons`,
   `docs`, `prerequisites`, `tryIt.section`, quiz `answer`, `level`, `minutes`, component
   names and their non-text props (`variant`, `group`, `src`, `tex`).
4. UI labels: use the Spanish label from `apps/web/src/i18n/locales/es/*.json` when the
   app has one (find the key of the English label in `en/*.json`), so docs match what
   Spanish users see. Product terms stay as in the app: pipeline, endpoint, leaderboard
   when the es locale keeps them.
5. Diagrams: pass Spanish labels through props, e.g.
   `<BiasVarianceCurve xLabel="Complejidad del modelo" ... />`.
6. Keep the heading structure identical (same count and order of `##`/`###`).
7. Run `node scripts/i18n.mjs stamp <slug>` (writes `sourceHash`), then build the app.

## 10. SEO checklist (both sites)

- `metadataBase` = public origin; every page sets `title`, `description`, canonical,
  Open Graph (`og:url`, `og:title`, `og:description`, `og:locale`), and inherits the
  site OG image (`app/opengraph-image.tsx`, prerendered PNG).
- hreflang alternates (`en`, `es`, `x-default`) only when a real translation exists.
- `robots.txt` allows everything (the site disallows `/search/`); `sitemap.xml` lists
  written pages only, with `lastmod` from `updated` and hreflang alternates.
- Stubs and fallbacks: `<meta name="robots" content="noindex, follow">`, canonical to
  the English page for fallbacks.
- Descriptions: 120-160 characters, unique per page.

## 11. Infra and deploy (prepared, not deployed)

- `infra/docker/Dockerfile.learn` (reuses `nginx.site.conf`), `learn` service in
  `docker-compose.prod.yml` (`PYCARET_LEARN_DOMAIN`, Caddy block, unrouted
  `http://learn.invalid` when unset), alias `pycaret-learn` in
  `docker-compose.shared-host.yml`, `NEXT_PUBLIC_LEARN_URL` build arg for the site.
- Production (shared faro-caddy) steps and the Caddy snippet:
  `docs/infra/learning-mlflow-es.md`. **DNS: A `learning` -> 179.236.228.223.**

## 12. Follow-ups (outside Phase 1)

| Id | What | Size | Model |
|---|---|---|---|
| W-GO | `apps/web`: route `/go/:section` that resolves the reader's last project (`nav/lastProject.ts`) and redirects to that section (`overview`, `data`, `pipelines`, `runs`, `models`, `deployments`, `use-cases`, `settings`, `account`); falls back to `/workspaces`; unauthenticated -> login with return path. Blocks going live with "Try it in mlflow". | S | Sonnet |
| W-FIX1 | Pipeline Studio "New pipeline" dataset picker should accept Excel/Parquet/database sources or say why not. | S | Sonnet |
| W-FIX2 | Registry deploy dialog: drop "(V2)" from api-key/public auth modes. | XS | Haiku |
| W-FIX3 | Remove remaining "PyCaret" strings from app UI locales. | XS | Haiku |
| W-FIX4 | API keys UI: read/write scope choices, show scopes and last used. | S | Sonnet |
| D-SHOTS | Capture the screenshots referenced by `<Screenshot>` slots from the dev stack. | M | Sonnet |
| CI | `.github/workflows/site.yml` still runs removed PyCaret-era scripts (gen_api_tree, sync-content); replace with `npm ci && npm run build` for site and learn, plus `npm run catalogs` and `check-shared`. | S | Sonnet |
| LINT | `next lint` was removed in Next 16: the `lint` scripts of both apps fail (pre-existing on site). Switch to `eslint .` with a flat config. | S | Sonnet |
