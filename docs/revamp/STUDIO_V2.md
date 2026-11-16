# PyCaret Studio v2 — what's new

Studio v2 is the November 2026 update of the PyCaret Control Plane web app (`apps/web`) and its API (`services/api`). This page is a short tour for users. The full engineering change log, with file paths, routes and migrations, is the "Session 2026-11-11 — Studio v2" block in [`release_notes_pycaret4.md`](release_notes_pycaret4.md). The new dependencies are explained in [`DECISIONS.md`](DECISIONS.md).

## Build pipelines visually

- **Pipeline Studio** walks you through four steps: Data, Transforms, Algorithms and Results.
- **Recommendations.** The Transforms step suggests preprocessing steps for your dataset and explains each one. You can accept a suggestion, edit its columns, or dismiss it. Dismissed suggestions stay dismissed for you, for that pipeline and dataset.
- **Pipeline assistant (optional).** If your workspace has an LLM provider configured, "Suggest a pipeline" proposes steps and algorithms and shows them as a diff against your pipeline. It sends a summary of the dataset, never its rows or sample values. Every suggestion is checked against the real step and model catalogues before you see it. Accept only changes what you are editing, so you still save and train yourself.
- **Algorithms step.** Pick several algorithms, grouped by family. Each one runs in Automatic mode or in Manual mode with typed hyperparameter controls. Every hyperparameter has a "?" tooltip that says what it does, its sensible range, and what raising or lowering it changes.
- **Training and results.** While training runs you see "Algorithm k of N" with progress and an ETA, or you can keep working while it runs in the background. The results screen shows the best model, a sortable leaderboard, and the errors of any failed algorithm.
- **Pipeline management.** You can duplicate a pipeline, also onto another dataset, delete it, or save it as a workspace template.
- **Use-case templates.** The "Use cases" page has ready-made templates on bundled sample data: churn prediction, price regression, credit default risk and customer segmentation. One click creates the project, dataset and pipeline.

## Tune and compare models

- **Per-algorithm tuning.** Each algorithm can be tuned with random search or grid search, with your own iterations and CV folds.
- **Bayesian tuning.** "Bayesian" tuning (optuna TPE) takes a trial budget and a timeout, and the trial page plots its history. It needs the optional `tuning` extra (`pip install 'pycaret-server[tuning]'`).
- **Baseline model.** Every classification and regression comparison includes a "baseline" that always predicts the majority class or the mean. It shows how much your models beat guessing. The baseline is never picked as best, tuned or promoted.
- **Ensembles.** On the results screen you can select 2 to 10 models and blend them (voting or averaging) or stack them with a meta-learner. The ensemble trains as a new trial in the same run, on the same split, so its metrics are comparable.
- **Leaderboard metrics are cross-validation means.** Before Studio v2 they came from the first fold. Runs trained earlier keep their old numbers, so re-run a comparison to compare them fairly.

## More kinds of problems

- **Time series.** Forecasting pipelines can transform the target series (the transforms are undone on the forecasts) or the exogenous columns. You can set the horizon and folds, and forecasters are ranked by MASE.
- **Anomaly detection.** Anomaly runs show the trained detector's score distribution.
- **Neural networks (opt-in).** PyTorch and Keras multi-layer perceptrons for classification and regression. Install `pycaret[deep-torch]`, `pycaret[deep-keras]` or `pycaret[deep]`. They appear under "Neural networks" only when the extra is installed.
- **Gradient boosting (opt-in).** XGBoost, LightGBM and CatBoost for classification and regression. Install `pycaret[boosting]` (also part of `pycaret[full]`). They appear in the Algorithms step only when the extra is installed.
- **Text embeddings (opt-in).** The `sentence_embeddings` step turns free text into sentence-transformer features on CPU. Install `pycaret[text]`. The old "Embeddings (lite)" step is now called "SVD text features (LSA)", and saved pipelines that use it keep working.

## Understand and ship models

- **Explainability.** Each classification and regression trial stores its permutation feature importance and an overfitting signal. Tree models also get a SHAP summary when `shap` is installed.
- **Data quality.** The data profile gives a 0–100 quality score and points out leakage, duplicate columns and class imbalance. It also suggests a task, which New Experiment pre-selects when the target is known.
- **Export and deploy.** The Deploy & export panel downloads the model (joblib, pickle, ONNX, or a portable bundle with a predict script). It also builds deployment kits for Docker, AWS ECS, AWS SageMaker, Azure Container Apps, Google Cloud Run and Kubernetes, and deploys on PyCaret.
- **External deployments.** If a model is served on your own platform, it can still be monitored in Studio. Send its predictions and actuals with an ingestion key or the `pycaret-monitor` Python SDK.
- **Batch predictions.** The "Batch predict" tab on a deployment takes a CSV, Excel or Parquet file and runs the predictions in the background. You then download the result. If columns are missing or unexpected, the job says which ones.

## Monitor and retrain

- **Drift alerts.** Each deployment has drift thresholds (PSI per feature, 0.2 by default, adjustable per feature). A breach opens one alert per incident. You can acknowledge it, and it resolves on its own after the data settles. The `drift.alert` webhook now fires once when an alert opens, not on every check. Columns whose drift cannot be measured show as "not monitored".
- **Guarded retraining.** A scheduled retrain re-runs the deployed pipeline on the latest data. It replaces the model only when the new candidate beats it by the margin you set. Every decision (promoted, kept, failed or skipped) is logged in the Retraining tab, and the previous version stays available for rollback.

## Work as a team

- **Project roles.** Each project has viewers, editors and owners. Viewers read, editors change things, and owners manage roles. Workspace viewers and service accounts are always read-only. The instance default for members without a role is set by `PYCARET_PROJECT_DEFAULT_ROLE`.
- **Comments.** Experiments, pipelines and runs have comment threads, with markdown and `@` mentions of project members.

## Accounts, security and plans

- **Sign-up, account and privacy.** Public sign-up with terms acceptance is off by default (`PYCARET_ALLOW_PUBLIC_SIGNUP`). An `/account` page lets users edit their profile, change their password, export their data or delete their account.
- **Password reset.** When email is configured (`PYCARET_SMTP_HOST` and `PYCARET_PUBLIC_BASE_URL`), "Forgot password?" emails a single-use link that expires after 30 minutes. A reset signs the user out of every session.
- **Email notifications.** Users choose their own emails under Account > Notifications. "Run failed" is on by default. "Run finished" and drift alerts are opt-in, with one email per drift incident.
- **Rate limits.** Sign-in, sign-up and password reset are rate limited per IP address, and sign-in and reset requests also per email. Too many attempts get HTTP 429 with a `Retry-After` header.
- **Plans and billing (hosted installs).** Workspaces can be on Free, Pro or Team plans, each with limits on datasets, storage, concurrent trials and members. A Usage & plan page shows the real counts, and billing runs through Stripe (`pycaret-server[billing]`). Self-hosted installs without Stripe keys are unlimited and see no change.

## Data connectors

- **"Add data" dialog.** The Data step uploads CSV, Excel or Parquet files. It also connects a database: test the connection, pick a table or write a SQL query, then preview the rows before you register it.
- **Connector maturity.** Connectors are marked stable or "Experimental". MySQL, SQL Server and HTTP joined the picker, and the HTTP connector follows pagination.
- **Read-only SQL.** SQL queries are checked to be a single read-only statement, and each one runs in a read-only, time-limited transaction. Use a read-only database login for SQL sources. BigQuery queries are capped by `sql_bigquery_max_bytes_billed` (10 GiB by default), and BigQuery table previews no longer run a billed query.

## English and Spanish

- The whole web app is available in English and Spanish, including the hyperparameter help. The language follows the browser, and you can change it in the user menu or on `/account`. The choice is remembered per browser. Legal pages, server error messages and emails stay in English.

## For developers

The dev install now leaves the heavy optional extras out:

```bash
uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text
```
