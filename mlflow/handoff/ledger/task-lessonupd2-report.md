# Task LESSONUPD2 report

Branch feat/studio-v2-lessonupd2 (worktree sv2-lessonupd2). Not pushed. Content only; apps/web untouched.

## Updated for the column-first editor (en + es)
- Labels checked against apps/web/src/i18n/locales/{en,es}/studio.json, deploy.json, runs.json: parts Columns / Models / Review & run (Columnas / Modelos / Revisar y ejecutar), "Choose..." / "Elegir...", picker groups (Fill missing values, Turn categories into numbers, Scale numbers, Change the shape of the values, Extreme values, Dates, Text, Name and type, Remove column), operation names (Standardise, One-hot, Cap the extremes, Split into date parts...), "Across several columns" + Use, "Steps in order", Before and after, Save step / Delete step, Suggested: / Apply / Apply all N suggestions, Save version, Check without running, Train N models, flow bar Data/Pipeline/Train/Results/Deploy/Monitor (es Datos/Pipeline/Entrenar/Resultados/Desplegar/Monitorear).
- Foundations course: open-the-demo, tour-the-app (flow bar replaces stepper), create-a-pipeline, preprocessing-steps, why-preprocessing, choose-algorithms, start-a-run, split-and-validate, test-predictions (Ignore extra columns default, ignored columns listed).
- Lessons (~45 files): tryIt steps and "In Pipeline Studio..." paragraphs (scaling, encoding, imputation, outliers, feature-engineering, feature-selection, pca, transformations, stationarity, dimensionality-reduction, clustering, regularization, knn, neural-networks, data-types, missing-values, ml-workflow) and the "Model selection card" -> "Models part" lines in algorithms/supervised/tuning/evaluation.
- Site docs: guides/pipelines/pipeline-studio rewritten (editor, columns table, Choose..., chips, Steps in order, Models, Review & run, versions), concepts/pipelines, quickstart, tour, modeling/{preprocessing,algorithms,cross-validation,hyperparameters}, tasks/*, improve-a-model, ai-advisor, index, glossary, changelog. Stale screenshots (pipeline-studio canvas, quickstart canvas, tour overview) removed from the pages.
- Leaderboard caption and batch-predict ignore-extra-columns docs were already accurate.
- sourceHash of all es files restamped (sha1 of en, 12 chars). `i18n status`: learn 66 up to date, site 65 up to date.

## Certification bank (foundations/questions.yaml), ids/counts/answer semantics kept
- nav-03 (flow bar), pipe-01 (Check without running; distractor Execute -> Save version), pipe-03 (Models part), pipe-08 (Save version), train-01 (distractor Execute -> Run in background), deploy-09 (default now ignores extra columns; old correct text became a distractor).
- Quizzes in lessons: none needed changes.

## Verification
- grep for recipe rail / wizard / slide / Add step / Add to pipeline / Agregar paso / Model selection / stepper: only quick-train wizard, generic "recipe" concept and "model selection" as a noun remain.
- See final message for test/build status.
- Academy catalog/exam tests: 64 passed. Learn build skipped: free RAM 1.6 GB (< 2 GB). Commit on feat/studio-v2-lessonupd2.
