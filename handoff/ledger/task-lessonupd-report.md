# Task LESSONUPD report

Branch feat/studio-v2-lessonupd, commit 7a6a670b (not pushed). 80 files under apps/learn/content, en + es mirrored. ES sourceHash restamped; `i18n status` 66 up to date. apps/learn typecheck and `next build --webpack` pass.

## Foundations course (apps/learn/content/courses/foundations, en + es)
- navigation/open-the-demo: canvas -> recipe rail (dataset, step cards, Model selection card); checkpoint updated.
- navigation/tour-the-app: sidebar now Projects, Overview, Data, Pipelines, Runs, Models, Deployments + Settings; same list on every screen.
- navigation/workspaces-and-projects: removed "workspace sidebar shows fewer items"; items resolve to workspace page, last project or project picker.
- data/add-a-dataset: file types CSV, Excel, Parquet, JSON; note rewritten (non-CSV uploads are converted to CSV at ingest, behave like CSV in Pipeline Studio too).
- data/split-and-validate, training/start-a-run: Model selection block -> card; "flagged blocks" -> "flagged steps".
- pipelines/create-a-pipeline: canvas/catalog/config panel removed; recipe rail, 4-slide wizard, Save step (local) vs page-header Save (new version).
- pipelines/preprocessing-steps: steps rewritten to Add step -> Columns -> Transformation -> Settings ("?" help) -> Preview (before/after) -> Add to pipeline; drag mentioned only as card reorder; Save step vs Save; disabled columns with reason; compatible-only transformations (Tip).
- pipelines/why-preprocessing: "How mlflow helps" rewritten; added engine auto-prep (ordinal-encoded categories, date parts, 0/1 booleans, empty/free-text dropped) and predict-time auto-impute of numeric/boolean.
- pipelines/choose-algorithms: Model selection card at end of rail; Save in page header.
- Not changed (verified accurate): run tabs Leaderboard/Compare/Log in training steps, batch predict formats in test-predictions (UI still lists CSV, Excel, Parquet).

## Lessons (en + es)
- tryIt steps and "In Pipeline Studio, the X category of the step catalog" body lines rewritten to Add step -> Transformation slide group (scaling, encoding, feature-engineering, feature-selection, imputation, pca, transformations, outliers, dimensionality-reduction, stationarity). ES uses the exact UI labels (Agregar paso, Transformación, Ajustes, Vista previa, Agregar al pipeline, Dimensionalidad, Valores atípicos...).
- "Model selection block" -> "Model selection card" in ~30 lessons (algorithms/*, supervised/*, tuning/*, evaluation/cross-validation, data/train-test-split, unsupervised/anomaly-detection); cross-validation, hyperparameters, search-strategies now point at the Algorithms page opened from that card.
- Added one-sentence notes on engine/predict behaviour: encoding (auto ordinal), feature-engineering (auto date parts), imputation and data/missing-values (predict-time auto-impute is a generic safety net).
- data/imbalanced-data, features/transformations: "step catalog" wording removed.

## Quiz answers changed
None. All practice quizzes were checked (Studio/app-related ones: ml-workflow, deployment, drift); no answer or explanation depended on the old UI or the changed behaviours.

## Not touched
services/api/pycaret_server/academy/courses/* (exam bank). Lessons for ES hash-stamped via same sha1 scheme as scripts/i18n.mjs (courses too).

## Notes
- The "recipe rail" term is rendered in ES as "la receta" (fila horizontal de tarjetas); the UI has no ES name for it beyond aria "Pasos del pipeline".
- apps/learn/node_modules in this worktree is a junction to sv2-academy's (studio-v2 had none); not committed.
