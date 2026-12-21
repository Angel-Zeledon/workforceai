"""Environment-driven configuration via pydantic-settings."""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ALIAS_PREFIX = "MLFLOW_"

# The shipped dev JWT secret. Public knowledge — anyone can mint a token
# with it, so prod must not boot on it.
_DEV_JWT_SECRET = "dev-only-jwt-secret-do-not-use-in-prod"

# Placeholder JWT secrets that have shipped in this repo (compose, .env
# example, docs) plus the fragments placeholders are usually built from.
# Any match is public knowledge: anyone can forge tokens with it (AU-2).
_KNOWN_JWT_PLACEHOLDERS = frozenset(
    {
        _DEV_JWT_SECRET,
        "dev-only-jwt-secret-CHANGE-IN-PROD",
        "dev-only-do-not-ship-but-long-enough-for-hmac",
    }
)
_PLACEHOLDER_FRAGMENTS = (
    "dev-only",
    "change-in-prod",
    "changeme",
    "change-me",
    "change_me",
    "replace-me",
    "replace_me",
    "do-not-use",
    "do-not-ship",
    "placeholder",
    "your-secret",
)


def is_placeholder_jwt_secret(secret: str | None) -> bool:
    """True for an empty, shipped or obviously placeholder JWT secret."""
    s = (secret or "").strip()
    if not s or s in _KNOWN_JWT_PLACEHOLDERS:
        return True
    low = s.lower()
    return any(f in low for f in _PLACEHOLDER_FRAGMENTS)


# Minimum acceptable prod JWT secret length. HS256 is an HMAC over
# SHA-256, whose block size is 32 bytes; a shorter key is zero-padded to
# that width, so anything under it buys no additional security and a
# handful of characters is brute-forceable offline against any single
# captured token. `secrets.token_hex(32)` — what the error message tells
# operators to run — yields 64.
_MIN_JWT_SECRET_LENGTH = 32

# The environments the guard understands. A free-form string here meant
# `PYCARET_ENVIRONMENT=production` — a likelier spelling than the `PROD`
# case already handled — silently skipped `_guard_production` entirely.
Environment = Literal["dev", "staging", "prod"]

_MB = 1024 * 1024
_GB = 1024 * _MB


class PlanLimits(BaseModel):
    """Quota for one plan. ``None`` means unlimited."""

    model_config = ConfigDict(extra="forbid")

    max_dataset_bytes: int | None = Field(default=None, ge=0)
    max_datasets: int | None = Field(default=None, ge=0)
    max_concurrent_trials: int | None = Field(default=None, ge=0)
    max_storage_bytes: int | None = Field(default=None, ge=0)
    max_members: int | None = Field(default=None, ge=0)
    gpu: bool = True
    # --- Abuse limits (billing/account_limits.py) ---
    max_projects: int | None = Field(default=None, ge=0)
    max_dataset_rows: int | None = Field(default=None, ge=0)
    max_dataset_columns: int | None = Field(default=None, ge=0)
    # Per person, whatever the workspace. A user's plan for owned workspaces
    # is the best plan among the workspaces they created.
    max_owned_workspaces: int | None = Field(default=None, ge=0)
    max_concurrent_runs_per_user: int | None = Field(default=None, ge=0)
    max_runs_per_day: int | None = Field(default=None, ge=0)
    # Training time of one trial, and of all the trials of one run.
    max_trial_seconds: int | None = Field(default=None, ge=1)
    max_run_seconds: int | None = Field(default=None, ge=1)
    # Bytes of prediction logs (served and ingested) stored per UTC day.
    max_log_bytes_per_day: int | None = Field(default=None, ge=0)
    # Predictions made through the workspace's public forms per UTC calendar month.
    max_form_predictions_per_month: int | None = Field(default=None, ge=0)
    # Shortest allowed time between two ticks of a schedule.
    min_schedule_seconds: int | None = Field(default=None, ge=1)
    # Compute agents (bring-your-own compute) a workspace may register.
    max_compute_agents: int | None = Field(default=None, ge=0)
    # Images (vision): per source, ZIP upload size and the time one embedding
    # job may take. ``None`` falls back to the ``PYCARET_IMAGES_*`` settings.
    max_images: int | None = Field(default=None, ge=1)
    max_image_zip_bytes: int | None = Field(default=None, ge=1)
    max_embed_seconds: int | None = Field(default=None, ge=1)
    # Scheduled predictions (``pred_schedules``): schedules per workspace, rows
    # scored per run, and runs (scheduled + "run now") per workspace per UTC day.
    max_prediction_schedules: int | None = Field(default=None, ge=0)
    max_prediction_rows: int | None = Field(default=None, ge=1)
    max_prediction_runs_per_day: int | None = Field(default=None, ge=0)
    # Scheduled reports and threshold alerts (``analyst_reports``): schedules per
    # workspace, recipients per schedule, shortest time between two runs of one
    # schedule, and runs (scheduled + "send now") per workspace per UTC day.
    max_report_schedules: int | None = Field(default=None, ge=0)
    max_report_recipients: int | None = Field(default=None, ge=1)
    min_report_interval_seconds: int | None = Field(default=None, ge=1)
    max_report_runs_per_day: int | None = Field(default=None, ge=0)
    # Action rules and destinations (``actions``) a workspace may keep.
    max_action_rules: int | None = Field(default=None, ge=0)
    max_action_destinations: int | None = Field(default=None, ge=0)
    # Challenger models a deployment may hold, and the largest share of its
    # traffic (percent) challengers may serve in total. ``None`` = unlimited.
    max_challengers: int | None = Field(default=None, ge=0)
    max_split_percent: int | None = Field(default=None, ge=0, le=100)
    # Agency mode (clients, white-label reports, client view links, usage export).
    # Every evaluation account has it; the flag stays for the legacy plans.
    agency: bool = True
    # Evaluation volume limits (shared 4-CPU server, no GPU). ``None`` = unlimited.
    # Deployments a workspace may hold (not counting archived ones).
    max_deployments: int | None = Field(default=None, ge=0)
    # Rows scored by served predictions (endpoints) per UTC calendar month.
    max_endpoint_predictions_per_month: int | None = Field(default=None, ge=0)
    # Minutes of model-training time (sum of trial durations) per UTC month.
    max_training_cpu_minutes_per_month: int | None = Field(default=None, ge=0)
    # Agency clients per workspace.
    max_agency_clients: int | None = Field(default=None, ge=0)
    # Fine-tuning jobs a workspace may start per UTC month (compute agent or provider-hosted).
    max_finetune_jobs_per_month: int | None = Field(default=None, ge=0)
    # Longest time (days) a deployment may keep its prediction records.
    max_record_retention_days: int | None = Field(default=None, ge=1)
    # DAG pipelines (orchestration): pipelines, steps per pipeline, runs per UTC day,
    # triggers per workspace and parallel steps per run. ``None`` = unlimited.
    max_pipelines: int | None = Field(default=None, ge=0)
    max_pipeline_steps: int | None = Field(default=None, ge=1)
    max_pipeline_runs_per_day: int | None = Field(default=None, ge=0)
    max_pipeline_triggers: int | None = Field(default=None, ge=0)
    max_pipeline_parallel: int | None = Field(default=None, ge=1)
    # Whether the workspace may require an approval before a model goes live.
    model_approvals: bool = True
    # Notebook servers (real Jupyter on compute agents): concurrent servers per
    # workspace, server hours and notebook-job runs per UTC month, the biggest
    # size a server may have, and saved versions kept per notebook.
    max_notebook_servers: int | None = Field(default=None, ge=0)
    max_notebook_hours_per_month: int | None = Field(default=None, ge=0)
    max_notebook_runs_per_month: int | None = Field(default=None, ge=0)
    max_notebook_cpu: float | None = Field(default=None, ge=0)
    max_notebook_memory_mb: int | None = Field(default=None, ge=0)
    max_notebook_versions: int | None = Field(default=None, ge=1)
    # Series (SKU, store...) one forecasting run trains when the data has a
    # series column. ``None`` = the install's ``forecast_max_series``.
    max_forecast_series: int | None = Field(default=None, ge=1)
    # Items (rows, texts, images) one data-labeling project may hold.
    max_labeling_items: int | None = Field(default=None, ge=1)

    # Data validation: suites per workspace, and runs (any stage) per workspace per UTC day.
    max_validation_suites: int | None = Field(default=None, ge=0)
    max_validation_runs_per_day: int | None = Field(default=None, ge=0)

    # w1-de-transforms: SQL models (all versions of a workspace), model runs per UTC day, the
    # most partitions one backfill may hold, and stored data contracts. ``None`` = unlimited.
    max_transform_models: int | None = Field(default=None, ge=0)
    max_transform_runs_per_day: int | None = Field(default=None, ge=0)
    max_backfill_partitions: int | None = Field(default=None, ge=1)
    max_data_contracts: int | None = Field(default=None, ge=0)

    # w2-catalog: glossary terms of a workspace, and advisory LLM sensitivity suggestions per UTC day.
    # ``None`` = unlimited.
    max_glossary_terms: int | None = Field(default=None, ge=0)
    max_catalog_llm_per_day: int | None = Field(default=None, ge=0)
    # w2-ops-fleet: batch fleet actions per UTC day, targets in one batch, runbooks, breach
    # workflows (monitor / SLO alert -> pipeline) and runtimes the platform autoscaler may drive.
    max_fleet_actions_per_day: int | None = Field(default=None, ge=0)
    max_fleet_action_targets: int | None = Field(default=None, ge=1)
    max_runbooks: int | None = Field(default=None, ge=0)
    max_breach_workflows: int | None = Field(default=None, ge=0)
    max_autoscale_policies: int | None = Field(default=None, ge=0)

    # Feature store: feature views (latest versions, not archived) and rows
    # held in the online store, per workspace. ``None`` = unlimited.
    max_feature_views: int | None = Field(default=None, ge=0)
    max_online_feature_rows: int | None = Field(default=None, ge=0)
    # Feature streams (push ingestion), on-demand transform sets, and rows held in
    # quarantine (open ones), per workspace. ``None`` = unlimited.
    max_feature_stream_ingests: int | None = Field(default=None, ge=0)
    max_feature_transforms: int | None = Field(default=None, ge=0)
    max_quarantined_rows: int | None = Field(default=None, ge=0)

    # Governance: audit-log streams, external catalog connections and model versions that
    # enter the workspace through a copy or a bundle per UTC day. ``None`` = unlimited.
    max_audit_sinks: int | None = Field(default=None, ge=0)
    max_catalog_connections: int | None = Field(default=None, ge=0)
    max_model_transfers_per_day: int | None = Field(default=None, ge=0)

    # inbox-activity: days an activity event is kept, events kept per workspace (the oldest go
    # first), chat / paging routes per workspace and followed entities per workspace.
    max_activity_retention_days: int | None = Field(default=None, ge=1)
    max_activity_events: int | None = Field(default=None, ge=0)
    max_inbox_routes: int | None = Field(default=None, ge=0)
    max_watches: int | None = Field(default=None, ge=0)

    # LLM traces (``genai``): new traces accepted per workspace per UTC day, and the
    # longest time (days) one is kept. ``None`` = the install's settings.
    max_traces_per_day: int | None = Field(default=None, ge=0)
    max_trace_retention_days: int | None = Field(default=None, ge=1)
    # Online evaluation (judges on live traces): model-judged verdicts per workspace per UTC
    # day, and rules per workspace. ``None`` = the install's settings.
    max_online_evals_per_day: int | None = Field(default=None, ge=0)
    max_online_rules: int | None = Field(default=None, ge=0)

    # Code-first training jobs on the workspace's own agents: jobs queued or running at
    # once, and GPU hours (GPUs x running time of every node) per UTC calendar month.
    max_concurrent_training_jobs: int | None = Field(default=None, ge=0)
    max_training_gpu_hours_per_month: int | None = Field(default=None, ge=0)

    # Runs logged from code a workspace may keep, and bytes of their files and models.
    max_tracking_runs: int | None = Field(default=None, ge=0)
    max_tracking_bytes: int | None = Field(default=None, ge=0)
    # Imports from other tracking servers / W&B exports a workspace may start per day.
    max_tracking_imports_per_day: int | None = Field(default=None, ge=0)
    # Models trained elsewhere: largest file and uploads (validations) per rolling day.
    max_model_upload_bytes: int | None = Field(default=None, ge=1)
    max_model_uploads_per_day: int | None = Field(default=None, ge=0)

    # Hyperparameter optimization studies (``hpo``): trials per study, trials that
    # run at once in one study, studies running at once and studies kept per workspace.
    max_hpo_trials_per_study: int | None = Field(default=None, ge=1)
    max_hpo_parallelism: int | None = Field(default=None, ge=1)
    max_hpo_active_studies: int | None = Field(default=None, ge=1)
    max_hpo_studies: int | None = Field(default=None, ge=1)

    # Pivot tables (``pivot``): cells one result may hold and saved pivots a workspace may keep.
    # ``None`` = unlimited (the hard ceiling of 200 000 cells still holds).
    max_pivot_cells: int | None = Field(default=None, ge=1)
    max_saved_pivots: int | None = Field(default=None, ge=0)
    # Rows one pivot reads from a dataset (the rest is left out and the result says so).
    max_pivot_rows: int | None = Field(default=None, ge=1)

    # Science tools (``science``): points of one parameter sweep, saved science reports per
    # workspace and wall-clock seconds of one tool run. ``None`` = the server's own ceilings only.
    max_science_sweep_points: int | None = Field(default=None, ge=1)
    max_saved_science_reports: int | None = Field(default=None, ge=0)
    max_science_seconds: int | None = Field(default=None, ge=1)

    # Model serving (``serving_ops``): dedicated serving runtimes a workspace may keep, the
    # replicas one runtime may ask for, stream consumers, async predictions waiting at once and
    # requests of one load test. ``None`` = unlimited.
    max_serving_runtimes: int | None = Field(default=None, ge=0)
    max_runtime_replicas: int | None = Field(default=None, ge=1)
    max_stream_consumers: int | None = Field(default=None, ge=0)
    max_async_pending: int | None = Field(default=None, ge=0)
    max_load_test_requests: int | None = Field(default=None, ge=1)

    # Deploy targets (``deploytargets``): connections a workspace keeps, models deployed to them,
    # replicas one target deployment may ask for, and GPUs one GPU pool may hold. ``None`` = unlimited.
    max_deploy_targets: int | None = Field(default=None, ge=0)
    max_target_deployments: int | None = Field(default=None, ge=0)
    max_target_replicas: int | None = Field(default=None, ge=1)
    max_gpu_pool_gpus: int | None = Field(default=None, ge=0)

    # Rows explained per UTC day (``explain=true`` on predictions, sampled production
    # explanations, the explain routes). ``None`` = unlimited.
    max_explained_rows_per_day: int | None = Field(default=None, ge=0)
    # Data at scale: rows one partitioned (out-of-core) dataset may hold, and
    # rows one partitioned batch prediction may score.
    max_scale_rows: int | None = Field(default=None, ge=1)
    max_scale_batch_rows: int | None = Field(default=None, ge=1)
    # Connections to object storage, Databricks, Hugging Face and experiment trackers a
    # workspace may keep, and the most bytes one read / import from them may bring in.
    max_integration_connections: int | None = Field(default=None, ge=0)
    max_integration_import_bytes: int | None = Field(default=None, ge=1)
    # w1-connectors: every connection of a workspace (databases, NoSQL, cloud, APIs) and the most
    # rows one import from a connector may read. ``None`` = unlimited.
    max_connections: int | None = Field(default=None, ge=0)
    max_connector_import_rows: int | None = Field(default=None, ge=1)
    # Agent runtime (``agent_runtime``): agents a workspace may keep, agent runs it may start
    # per UTC day, and the most steps (model decisions) one run may take. ``None`` = unlimited.
    max_agents: int | None = Field(default=None, ge=0)
    max_agent_runs_per_day: int | None = Field(default=None, ge=0)
    max_agent_steps: int | None = Field(default=None, ge=1)
    # agents-ship: triggers, published aliases, long-term memory items (workspace-wide) and
    # tasks of one agent evaluation set. ``None`` = unlimited.
    max_agent_triggers: int | None = Field(default=None, ge=0)
    max_agent_publications: int | None = Field(default=None, ge=0)
    max_agent_memory_items: int | None = Field(default=None, ge=0)
    max_agent_eval_cases: int | None = Field(default=None, ge=1)
    # collab-notebooks: editors in one live notebook at a time, notebooks with a live document,
    # cell comments per workspace and the stored size of one live document. ``None`` = unlimited.
    max_collab_editors: int | None = Field(default=None, ge=1)
    max_collab_docs: int | None = Field(default=None, ge=0)
    max_collab_comments: int | None = Field(default=None, ge=0)
    max_collab_doc_bytes: int | None = Field(default=None, ge=1024)
    # AutoML run caps: most algorithms one run may try, and the longest wall-clock
    # budget (minutes) of one run. A run that asks for more (or for no budget)
    # is cut to these and the run says so. ``None`` = no plan cap.
    max_automl_models: int | None = Field(default=None, ge=1)
    max_automl_minutes: int | None = Field(default=None, ge=1)
    # Evaluation accounts also get a daily budget of AutoML runs and of the minutes
    # those runs may be allowed (counted per user, UTC day). ``None`` = no daily cap.
    max_automl_runs_per_day: int | None = Field(default=None, ge=1)
    max_automl_minutes_per_day: int | None = Field(default=None, ge=1)
    # Reproductions ("run it again and compare") a workspace may start per UTC day, and the
    # cost budgets it may keep. ``None`` = unlimited.
    max_reproductions_per_day: int | None = Field(default=None, ge=0)
    max_cost_budgets: int | None = Field(default=None, ge=0)
    # Row-security policies and active signed embed tokens per workspace. ``None`` = unlimited.
    max_rls_policies: int | None = Field(default=None, ge=0)
    max_embed_tokens: int | None = Field(default=None, ge=0)

    # Managed compute (Kubernetes): cluster connections and pools a workspace keeps, pool
    # nodes running at once (whole workspace) and GPUs one pool node may ask for.
    max_compute_clusters: int | None = Field(default=None, ge=0)
    max_compute_pools: int | None = Field(default=None, ge=0)
    max_pool_nodes: int | None = Field(default=None, ge=0)
    max_pool_gpus: int | None = Field(default=None, ge=0)
    # entity-graph: links a person added by hand between entities (lineage), per workspace.
    max_manual_links: int | None = Field(default=None, ge=0)
    # Semantic models a workspace may keep, and the rows one semantic query may touch while
    # joining and windowing. ``None`` = unlimited / the install default.
    max_semantic_models: int | None = Field(default=None, ge=0)
    max_semantic_join_rows: int | None = Field(default=None, ge=1)
    # Dashboards (not archived) a workspace may keep. ``None`` = unlimited.
    max_dashboards: int | None = Field(default=None, ge=0)
    # bi-depth: dashboard templates a workspace keeps, and PNG / PDF exports of dashboards per day.
    max_dashboard_templates: int | None = Field(default=None, ge=0)
    max_dashboard_exports_per_day: int | None = Field(default=None, ge=0)
    # perm-coherence: access groups and per-resource access grants a workspace may keep.
    max_access_groups: int | None = Field(default=None, ge=0)
    max_resource_grants: int | None = Field(default=None, ge=0)
    # Analyst SQL: saved queries a workspace may keep and the most rows one query run returns.
    max_saved_queries: int | None = Field(default=None, ge=0)
    max_query_rows: int | None = Field(default=None, ge=1)
    # requests-materialize: open data-science requests, materialised datasets (a query or a
    # pivot kept as a versioned dataset) per workspace, and rows one materialisation writes.
    max_open_requests: int | None = Field(default=None, ge=0)
    max_materializations: int | None = Field(default=None, ge=0)
    max_materialize_rows: int | None = Field(default=None, ge=1)
    # rag-connectors: document sources a workspace may keep, documents / pages one sync may read,
    # and the answers the gateway's semantic cache may hold per workspace.
    max_rag_sources: int | None = Field(default=None, ge=0)
    max_rag_source_items: int | None = Field(default=None, ge=1)
    max_gateway_cache_entries: int | None = Field(default=None, ge=0)
    # Prediction sinks (pred-to-data): deployments publishing predictions as data, rows kept per
    # day (the rest of a day's rows are not kept), retention in days and write-back destinations.
    max_pred_sinks: int | None = Field(default=None, ge=0)
    max_pred_sink_rows_per_day: int | None = Field(default=None, ge=0)
    max_pred_sink_retention_days: int | None = Field(default=None, ge=1)
    max_pred_sink_destinations: int | None = Field(default=None, ge=0)


# Placeholder quotas for the hosted plans; operators override them through
# PYCARET_PLAN_LIMITS. A compare run spawns one trial per algorithm (about 20
# for classification), so the free concurrency cap leaves room for one.
DEFAULT_PLAN_LIMITS: dict[str, dict[str, int | bool | None]] = {
    # The one hosted account type: every feature on, volume limits sized for a
    # shared 4-CPU server without GPU. A licensed self-hosted install runs with
    # evaluation mode off (no limits) or raises these through PYCARET_PLAN_LIMITS.
    "evaluation": {
        "max_dataset_bytes": 25 * _MB,
        "max_datasets": 10,
        "max_concurrent_trials": 25,
        "max_storage_bytes": 1 * _GB,
        "max_members": 5,
        "gpu": False,
        "max_projects": 10,
        "max_dataset_rows": 500_000,
        "max_dataset_columns": 2_000,
        "max_owned_workspaces": 2,
        "max_concurrent_runs_per_user": 2,
        "max_runs_per_day": 50,
        "max_trial_seconds": 15 * 60,
        "max_run_seconds": 60 * 60,
        "min_schedule_seconds": 60 * 60,
        "max_log_bytes_per_day": 50 * _MB,
        "max_compute_agents": 1,
        "max_images": 5_000,
        "max_image_zip_bytes": 200 * _MB,
        "max_embed_seconds": 15 * 60,
        "max_prediction_schedules": 3,
        "max_prediction_rows": 10_000,
        "max_prediction_runs_per_day": 10,
        "max_report_schedules": 10,
        "max_report_recipients": 10,
        "min_report_interval_seconds": 15 * 60,
        "max_report_runs_per_day": 100,
        "max_challengers": 2,
        "max_split_percent": 50,
        "max_record_retention_days": 30,
        "max_form_predictions_per_month": 1_000,
        "max_action_rules": 5,
        "max_action_destinations": 5,
        "max_forecast_series": 20,
        "max_audit_sinks": 2,
        "max_catalog_connections": 2,
        "max_model_transfers_per_day": 10,
        "max_activity_retention_days": 30,
        "max_activity_events": 20_000,
        "max_inbox_routes": 3,
        "max_watches": 500,
        "max_traces_per_day": 1_000,
        "max_trace_retention_days": 14,
        "max_online_evals_per_day": 200,
        "max_online_rules": 3,
        "max_automl_models": 30,
        "max_automl_minutes": 60,
        "max_automl_runs_per_day": 5,
        "max_automl_minutes_per_day": 120,
        "model_approvals": True,
        "agency": True,
        "max_deployments": 5,
        "max_endpoint_predictions_per_month": 20_000,
        "max_training_cpu_minutes_per_month": 300,
        "max_agency_clients": 5,
        "max_finetune_jobs_per_month": 3,
        "max_labeling_items": 2_000,
        "max_validation_suites": 10,
        "max_validation_runs_per_day": 50,
        "max_transform_models": 10,
        "max_transform_runs_per_day": 50,
        "max_backfill_partitions": 31,
        "max_fleet_actions_per_day": 20,
        "max_fleet_action_targets": 10,
        "max_runbooks": 25,
        "max_breach_workflows": 5,
        "max_autoscale_policies": 3,
        "max_data_contracts": 10,
        "max_glossary_terms": 100,
        "max_catalog_llm_per_day": 20,
        "max_feature_views": 10,
        "max_online_feature_rows": 100_000,
        "max_feature_stream_ingests": 2,
        "max_feature_transforms": 20,
        "max_quarantined_rows": 20_000,
        "max_concurrent_training_jobs": 2,
        "max_training_gpu_hours_per_month": 10,
        "max_tracking_runs": 2_000,
        "max_tracking_bytes": 1 * _GB,
        "max_tracking_imports_per_day": 5,
        "max_model_upload_bytes": 200 * _MB,
        "max_model_uploads_per_day": 5,
        "max_hpo_trials_per_study": 50,
        "max_hpo_parallelism": 2,
        "max_hpo_active_studies": 2,
        "max_hpo_studies": 20,
        "max_pivot_cells": 20_000,
        "max_saved_pivots": 50,
        "max_pivot_rows": 200_000,
        "max_science_sweep_points": 200,
        "max_saved_science_reports": 20,
        "max_science_seconds": 20,
        "max_serving_runtimes": 1,
        "max_runtime_replicas": 1,
        "max_stream_consumers": 2,
        "max_async_pending": 20,
        "max_load_test_requests": 200,
        "max_deploy_targets": 1,
        "max_target_deployments": 2,
        "max_target_replicas": 2,
        "max_gpu_pool_gpus": 2,
        "max_explained_rows_per_day": 2_000,
        "max_pipelines": 5,
        "max_pipeline_steps": 20,
        "max_pipeline_runs_per_day": 20,
        "max_pipeline_triggers": 5,
        "max_pipeline_parallel": 4,
        "max_notebook_servers": 1,
        "max_notebook_hours_per_month": 40,
        "max_notebook_runs_per_month": 30,
        "max_notebook_cpu": 2,
        "max_notebook_memory_mb": 4096,
        "max_notebook_versions": 50,
        "max_scale_rows": 2_000_000,
        "max_scale_batch_rows": 1_000_000,
        "max_integration_connections": 10,
        "max_integration_import_bytes": 200 * _MB,
        "max_connections": 15,
        "max_connector_import_rows": 250_000,
        "max_agents": 5,
        "max_agent_runs_per_day": 50,
        "max_agent_steps": 12,
        "max_agent_triggers": 5,
        "max_agent_publications": 3,
        "max_agent_memory_items": 500,
        "max_agent_eval_cases": 20,
        "max_collab_editors": 3,
        "max_collab_docs": 5,
        "max_collab_comments": 200,
        "max_collab_doc_bytes": 2 * _MB,
        "max_reproductions_per_day": 10,
        "max_cost_budgets": 5,
        "max_compute_clusters": 1,
        "max_compute_pools": 2,
        "max_pool_nodes": 2,
        "max_pool_gpus": 1,
        "max_manual_links": 500,
        "max_rls_policies": 10,
        "max_embed_tokens": 25,
        "max_semantic_models": 5,
        "max_semantic_join_rows": 5_000_000,
        "max_dashboards": 10,
        "max_dashboard_templates": 10,
        "max_dashboard_exports_per_day": 50,
        "max_access_groups": 5,
        "max_resource_grants": 100,
        "max_saved_queries": 50,
        "max_query_rows": 10_000,
        "max_open_requests": 20,
        "max_materializations": 10,
        "max_materialize_rows": 50_000,
        "max_rag_sources": 5,
        "max_rag_source_items": 100,
        "max_gateway_cache_entries": 500,
        "max_pred_sinks": 5,
        "max_pred_sink_rows_per_day": 100_000,
        "max_pred_sink_retention_days": 90,
        "max_pred_sink_destinations": 3,
    },
    "free": {
        "max_dataset_bytes": 25 * _MB,
        "max_datasets": 10,
        "max_concurrent_trials": 25,
        "max_storage_bytes": 1 * _GB,
        "max_members": 3,
        "gpu": False,
        "max_projects": 10,
        "max_dataset_rows": 500_000,
        "max_dataset_columns": 2_000,
        "max_owned_workspaces": 2,
        "max_concurrent_runs_per_user": 2,
        "max_runs_per_day": 50,
        "max_trial_seconds": 15 * 60,
        "max_run_seconds": 60 * 60,
        "min_schedule_seconds": 60 * 60,
        "max_log_bytes_per_day": 50 * _MB,
        "max_compute_agents": 1,
        "max_images": 5_000,
        "max_image_zip_bytes": 200 * _MB,
        "max_embed_seconds": 15 * 60,
        "max_prediction_schedules": 3,
        "max_prediction_rows": 10_000,
        "max_prediction_runs_per_day": 10,
        "max_report_schedules": 3,
        "max_report_recipients": 5,
        "min_report_interval_seconds": 60 * 60,
        "max_report_runs_per_day": 20,
        "max_action_rules": 2,
        "max_action_destinations": 2,
        "max_challengers": 1,
        "max_split_percent": 20,
        "max_record_retention_days": 30,
        "model_approvals": False,
        "max_form_predictions_per_month": 300,
        "max_forecast_series": 20,
        "max_labeling_items": 2_000,
        "max_automl_models": 30,
        "max_automl_minutes": 60,
        "max_automl_runs_per_day": 5,
        "max_automl_minutes_per_day": 120,
        "agency": False,
        "max_feature_views": 10,
        "max_online_feature_rows": 100_000,
    },
    "pro": {
        "max_dataset_bytes": 250 * _MB,
        "max_datasets": 100,
        "max_concurrent_trials": 100,
        "max_storage_bytes": 25 * _GB,
        "max_members": 10,
        "gpu": False,
        "max_projects": 100,
        "max_owned_workspaces": 10,
        "max_concurrent_runs_per_user": 10,
        "max_runs_per_day": 1_000,
        "max_trial_seconds": 2 * 60 * 60,
        "max_run_seconds": 8 * 60 * 60,
        "min_schedule_seconds": 5 * 60,
        "max_log_bytes_per_day": 1 * _GB,
        "max_compute_agents": 5,
        "max_images": 20_000,
        "max_image_zip_bytes": 400 * _MB,
        "max_embed_seconds": 40 * 60,
        "max_prediction_schedules": 25,
        "max_prediction_rows": 200_000,
        "max_prediction_runs_per_day": 200,
        "max_action_rules": 20,
        "max_action_destinations": 10,
        "max_challengers": 3,
        "max_split_percent": 50,
        "max_record_retention_days": 365,
        "model_approvals": False,
        "max_form_predictions_per_month": 10_000,
        "agency": False,
        "max_feature_views": 100,
        "max_online_feature_rows": 2_000_000,
    },
    "team": {
        "max_dataset_bytes": 1 * _GB,
        "max_datasets": 1000,
        "max_concurrent_trials": 400,
        "max_storage_bytes": 250 * _GB,
        "max_members": 100,
        "gpu": False,
        "max_projects": 1_000,
        "max_owned_workspaces": 50,
        "max_concurrent_runs_per_user": 40,
        "max_runs_per_day": 5_000,
        "max_trial_seconds": 4 * 60 * 60,
        "max_run_seconds": 24 * 60 * 60,
        "min_schedule_seconds": 60,
        "max_log_bytes_per_day": 10 * _GB,
        "max_compute_agents": 25,
        "max_images": 50_000,
        "max_image_zip_bytes": 500 * _MB,
        "max_embed_seconds": 2 * 60 * 60,
        "max_prediction_schedules": 100,
        "max_prediction_rows": 1_000_000,
        "max_prediction_runs_per_day": 1_000,
        "max_action_rules": 100,
        "max_action_destinations": 50,
        "max_challengers": 10,
        "max_split_percent": 100,
        "max_record_retention_days": 1095,
        "model_approvals": True,
        "max_form_predictions_per_month": 100_000,
        "agency": True,
        "max_feature_views": 1_000,
        "max_online_feature_rows": 20_000_000,
    },
}


class Settings(BaseSettings):
    """Server configuration. Read from env vars with prefix ``PYCARET_`` (or the
    equivalent ``MLFLOW_`` alias, see :func:`apply_env_aliases`) or from
    a ``.env`` file at the project root.

    Examples:
        PYCARET_DATABASE_URL=sqlite:///./pycaret.db
        PYCARET_JWT_SECRET=<hex>
        PYCARET_ARTIFACT_DIR=./artifacts
    """

    model_config = SettingsConfigDict(
        env_prefix="PYCARET_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- app identity ---
    app_name: str = "mymlflow"
    environment: Environment = Field(default="dev", description="dev | staging | prod")
    debug: bool = False

    # --- database ---
    database_url: str = "sqlite:///./pycaret.db"
    # Postgres pool of one process. The API answers in 40 threads, one connection each,
    # so the sum stays above 40; overflow opens only under load. Keep the total of all
    # processes under the server's ``max_connections`` (100 by default).
    db_pool_size: int = Field(10, ge=1)
    db_max_overflow: int = Field(35, ge=0)
    db_pool_timeout_seconds: float = Field(10.0, gt=0)

    # --- authentication ---
    # JWT secret — override in prod via PYCARET_JWT_SECRET env var. Dev default
    # is deliberately weak and shows up in logs so it never ships accidentally.
    jwt_secret: str = _DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60
    refresh_token_ttl_days: int = 30

    # --- project roles (Studio v2, Task 27) ---
    # Role a workspace member gets on a project where they have no explicit
    # grant. ``editor`` keeps pre-roles behaviour for existing data; ``none``
    # makes projects private to their explicit members (and workspace admins).
    # Workspace ``viewer`` members never get more than ``viewer`` by default.
    project_default_role: Literal["none", "viewer", "editor"] = "editor"

    # --- public sign-up / terms of use ---
    # Off by default: a self-hosted instance only has admin-created users.
    allow_public_signup: bool = False
    # Version stamp recorded on a user when they accept the terms of use.
    terms_version: str = "2026-11-11"

    # --- secrets encryption ---
    # Fernet key for at-rest encryption of LLM API keys + future cloud creds.
    # Generate one with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # If unset, an ephemeral per-process key is generated and a warning is
    # logged; encrypted values do NOT survive restart. Set this in any
    # environment that stores real credentials.
    secrets_key: str | None = None

    # --- artifact storage ---
    # Root dir where Run outputs (run.ipynb, fitted_pipeline.pkl, leaderboard.json,
    # events.jsonl, preview.html) land. In prod, a persistent volume or S3.
    artifact_dir: Path = Path("./artifacts")
    # Anomaly score plots score at most this many rows (a fixed-seed sample
    # beyond it); results are cached per trial under artifact_dir/plot-cache.
    anomaly_plot_max_rows: int = Field(default=20_000, ge=100)
    # Total size of that plot cache; the least recently written entries are
    # evicted past it. Entries are also deleted with their trial.
    plot_cache_max_bytes: int = Field(default=512 * 1024**2, ge=0)
    # Per-user budget of chart renders that miss the cache (a grid of ~30 models
    # asks for one per model); at most N renders run at once, the rest queue.
    rate_limit_trial_plots: int = Field(300, ge=0)
    rate_limit_trial_plots_window_seconds: int = Field(600, ge=1)
    # What-if explorer (per user): live predictions / sensitivity lines, and the
    # heavier "what would have to change" search; demo accounts get less. The
    # search stops at ``whatif_search_seconds`` or ``whatif_search_max_evals``
    # scored rows and says so in its answer.
    rate_limit_whatif: int = Field(240, ge=0)
    rate_limit_whatif_demo: int = Field(60, ge=0)
    rate_limit_whatif_search: int = Field(20, ge=0)
    rate_limit_whatif_search_demo: int = Field(6, ge=0)
    rate_limit_whatif_window_seconds: int = Field(60, ge=1)
    whatif_search_seconds: float = Field(6.0, gt=0)
    whatif_search_max_evals: int = Field(20_000, ge=100)
    # Adverse-action reason codes: per-row contributions are scored in batches. A request
    # (preview, check, a batch file) that would score more than ``reasoncodes_max_evals``
    # model evaluations, or runs longer than ``reasoncodes_max_seconds``, stops with a coded error.
    rate_limit_reasoncodes: int = Field(60, ge=0)
    rate_limit_reasoncodes_check: int = Field(6, ge=0)
    rate_limit_reasoncodes_window_seconds: int = Field(60, ge=1)
    reasoncodes_max_evals: int = Field(3_000_000, ge=1000)
    reasoncodes_max_seconds: float = Field(45.0, gt=0)
    reasoncodes_reference_rows: int = Field(200, ge=20, le=2000)
    reasoncodes_preview_rows: int = Field(25, ge=1, le=200)

    # --- Data labeling (package ``labeling``) ---
    # Items one labeling project may hold on this install (the evaluation caps' ``max_labeling_items`` can only lower it).
    labeling_max_items: int = Field(20_000, ge=1)
    labeling_max_projects_per_workspace: int = Field(30, ge=1)
    labeling_max_members_per_project: int = Field(50, ge=1)
    labeling_max_source_bytes: int = Field(50_000_000, ge=1_000)
    labeling_rate_manage_per_minute: int = Field(20, ge=1)
    labeling_rate_work_per_minute: int = Field(600, ge=1)

    # Explanations (Shapley values, PDP / ICE) and the Responsible AI tools. One request
    # may score at most ``explain_max_evals`` rows in ``explain_max_seconds``; ``explain=true``
    # on /predict explains at most ``explain_max_rows`` rows (the rest come back without).
    explain_max_rows: int = Field(10, ge=1, le=100)
    explain_max_evals: int = Field(60_000, ge=1_000)
    explain_max_seconds: float = Field(8.0, gt=0)
    explain_background_rows: int = Field(30, ge=5, le=200)
    explain_top_features: int = Field(20, ge=1, le=200)
    rate_limit_explain: int = Field(60, ge=0)
    rate_limit_explain_demo: int = Field(15, ge=0)
    rate_limit_rai: int = Field(20, ge=0)
    rate_limit_rai_demo: int = Field(6, ge=0)
    rate_limit_rai_window_seconds: int = Field(60, ge=1)
    # Monitoring v2: "run now" calls per user and minute, ground-truth rows per call.
    rate_limit_monitor_run: int = Field(6, ge=0)
    ground_truth_max_per_call: int = Field(5_000, ge=1)
    # Automatic feature engineering (background job, one per workspace). The
    # request may ask for less than the defaults and never for more than the
    # caps; the plan's per-model training time further limits the time budget.
    autofe_sample_rows: int = Field(20_000, ge=100)
    autofe_max_sample_rows: int = Field(100_000, ge=100)
    autofe_max_candidates: int = Field(30, ge=1, le=60)
    autofe_time_seconds: float = Field(120.0, ge=5)
    autofe_max_time_seconds: float = Field(600.0, ge=5)
    autofe_max_cells: int = Field(4_000_000, ge=1000)
    autofe_max_columns: int = Field(200, ge=2)
    rate_limit_autofe: int = Field(10, ge=0)
    rate_limit_autofe_window_seconds: int = Field(600, ge=1)
    # entity-graph: global search, requests per user per window.
    rate_limit_search: int = Field(120, ge=0)
    rate_limit_search_window_seconds: int = Field(60, ge=1)

    # Product recommender: sizes, training wall clock, per-user rate limits.
    recsys_max_interactions: int = Field(300_000, ge=100)
    recsys_max_interactions_demo: int = Field(50_000, ge=100)
    recsys_max_users: int = Field(30_000, ge=10)
    recsys_max_items: int = Field(20_000, ge=10)
    recsys_train_seconds: float = Field(60.0, gt=0)
    recsys_per_workspace: int = Field(10, ge=1)
    recsys_per_workspace_demo: int = Field(2, ge=1)
    rate_limit_recsys_train: int = Field(6, ge=0)
    rate_limit_recsys_train_demo: int = Field(2, ge=0)
    rate_limit_recsys_train_window_seconds: int = Field(60, ge=1)
    rate_limit_recsys: int = Field(600, ge=0)
    rate_limit_recsys_demo: int = Field(120, ge=0)
    rate_limit_recsys_window_seconds: int = Field(60, ge=1)
    # Feature store: training-set builds and manual materializations per user,
    # and online feature reads per user (``api/feature_store.py``).
    rate_limit_featstore_build: int = Field(10, ge=0)
    rate_limit_featstore_build_window_seconds: int = Field(60, ge=1)
    rate_limit_featstore_online: int = Field(600, ge=0)
    rate_limit_featstore_online_window_seconds: int = Field(60, ge=1)
    # Online store backends: Redis (low latency) next to the database table. ``None`` = ``redis_url``.
    feature_redis_url: str | None = None
    # Seconds a looked-up online row is kept in this process (0 = no cache).
    feature_cache_seconds: float = Field(5.0, ge=0, le=300)
    feature_cache_max_entries: int = Field(50_000, ge=0)
    # Rows one on-demand transform call may evaluate, and its time budget.
    feature_transform_max_rows: int = Field(1_000, ge=1)
    plot_render_concurrency: int = Field(3, ge=1)
    plot_render_wait_seconds: float = Field(2.0, gt=0)
    plot_render_per_user: int = Field(2, ge=1)
    # Upper bound on the uncompressed size of an admin restore archive
    # (``POST /admin/restore``), checked before anything is wiped.
    restore_max_bytes: int = Field(default=50 * 1024**3, ge=1)
    # ``database.json`` is parsed in memory, so it has its own, smaller cap;
    # the member count bounds the headers held while the archive is scanned.
    restore_max_database_bytes: int = Field(default=1024**3, ge=1)
    restore_max_members: int = Field(default=100_000, ge=1)

    # --- CORS ---
    # Vite dev server lives on :3020 (offset to keep clear of resumly's
    # :3000 when both projects run on the same laptop). Override via
    # PYCARET_CORS_ORIGINS for prod / staging.
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3020", "http://127.0.0.1:3020"]
    )

    # --- public sales contact form (POST /api/v1/public/contact) ---
    # Lead notifications go to ``sales_email`` (PYCARET_SALES_EMAIL). Browsers on
    # these origins (the landing) may call the endpoint; no other route gets
    # these CORS headers.
    sales_email: str = "sales@mlflow.es"
    contact_cors_origins: list[str] = Field(
        default_factory=lambda: ["https://mymlflow.com", "https://www.mymlflow.com"]
    )
    rate_limit_contact_ip_hour: int = Field(3, ge=0)
    rate_limit_contact_ip_day: int = Field(10, ge=0)
    rate_limit_contact_global_day: int = Field(200, ge=0)
    contact_min_fill_seconds: float = Field(3.0, ge=0)

    # --- public read-only share links (POST /runs/{id}/shares, GET /s/{token}) ---
    # Active (not revoked, not expired) links a workspace may hold at once.
    share_max_active_per_workspace: int = Field(50, ge=1)
    # Row security and embedding (bi_security).
    rls_max_attr_keys: int = Field(20, ge=1)
    rls_max_attr_values: int = Field(50, ge=1)
    rls_max_value_chars: int = Field(120, ge=1)
    rls_max_subjects: int = Field(20, ge=1)
    embed_max_ttl_seconds: int = Field(30 * 86400, ge=60)
    embed_max_origins: int = Field(10, ge=1)
    # Rate limits of the public routes, per client address. Misses (unknown,
    # revoked or expired token) count separately and tighter.
    rate_limit_share_view_ip: int = Field(120, ge=0)
    rate_limit_share_view_window_seconds: int = Field(60, ge=1)
    rate_limit_share_miss_ip: int = Field(20, ge=0)
    rate_limit_share_miss_window_seconds: int = Field(600, ge=1)
    # Creating a link queues a render: per user per hour, per workspace per day.
    rate_limit_share_create: int = Field(5, ge=0)
    rate_limit_share_create_window_seconds: int = Field(3600, ge=1)
    rate_limit_share_create_workspace_day: int = Field(20, ge=0)
    # Chart images are fetched once per chart: their own, higher limit.
    rate_limit_share_img_ip: int = Field(600, ge=0)
    # Charts are drawn by a separate process that is killed at this deadline.
    share_render_timeout_seconds: float = Field(120.0, gt=0)
    # Address-space limit of the render child, in MB (0 = no limit). The image
    # renderer's browser needs a few GB of address space: raise it if charts fail.
    share_render_memory_mb: int = Field(3072, ge=0)
    # Rows of the dataset the charts are drawn from (the page still shows the full count).
    share_render_max_rows: int = Field(200_000, ge=1000)
    # Queue of the render jobs: its own, so trainings never wait behind a render.
    share_render_queue: str = "share"
    # Renders running at once on the whole server (one per workspace).
    share_render_global_cap: int = Field(3, ge=1)
    # Chart bytes one workspace may keep in active links.
    share_max_bytes_per_workspace: int = Field(200_000_000, ge=1)
    # Days a revoked or expired link row is kept before it is deleted.
    share_purge_after_days: int = Field(7, ge=0)
    share_purge_interval_minutes: int = Field(60, ge=1)
    # Audit export (Team): most rows one export streams, and exports per user per hour.
    audit_export_max_rows: int = Field(100_000, ge=1)
    audit_export_per_hour: int = Field(10, ge=1)
    # How often the per-workspace audit retention window is applied.
    audit_retention_interval_hours: int = Field(24, ge=1)
    # Seconds a public page may be cached by browsers and shared caches (this
    # is also how long a revoked link can keep answering from a cache).
    share_cache_seconds: int = Field(60, ge=0)

    # --- compute agents (bring-your-own compute), see ``pycaret_server/agents`` ---
    # Agents one workspace may register when no plan limit applies (self-hosted).
    agent_max_per_workspace: int = Field(25, ge=0)
    # An agent not heard from for this long shows as offline.
    agent_offline_after_seconds: int = Field(60, ge=5)
    # A running job whose agent has been silent this long is requeued / failed.
    agent_heartbeat_timeout_seconds: int = Field(90, ge=5)
    # A queued job whose agent has been offline this long is failed.
    agent_queue_timeout_seconds: int = Field(3600, ge=30)
    # Seconds a signed data / upload URL stays valid.
    agent_signed_url_ttl_seconds: int = Field(900, ge=30)
    agent_max_artifact_bytes: int = Field(512 * 1024 * 1024, ge=1)
    agent_max_onnx_bytes: int = Field(256 * 1024 * 1024, ge=1)
    agent_max_json_bytes: int = Field(2_000_000, ge=1_000)
    agent_max_events_per_post: int = Field(200, ge=1)
    # Hard budget of events one job may write (rows and bytes) and the least time
    # between two heartbeats the server records (faster ones are answered, not stored).
    agent_max_events_per_job: int = Field(5000, ge=1)
    agent_max_event_bytes_per_job: int = Field(5_000_000, ge=1_000)
    agent_min_heartbeat_seconds: float = Field(2.0, ge=0)
    agent_progress_event_seconds: float = Field(10.0, ge=0)
    # Times an agent may download its job's dataset, and how often a token's
    # ``last_seen_at`` is written.
    agent_max_data_downloads: int = Field(3, ge=1)
    agent_touch_interval_seconds: int = Field(15, ge=0)
    # ONNX checks run in the background, this many at a time on the whole server.
    agent_onnx_concurrency: int = Field(1, ge=1, le=4)
    # ``off`` | ``sandbox`` | ``local``. Empty = ``off`` in production, elsewhere ``sandbox`` when
    # ``onnx_sandbox_url`` is set, else ``local`` (in-process child, development only: in
    # production ``local`` without a sandbox is ``off``). With ``off`` an agent's ONNX file is
    # refused (409) and no ONNX is parsed by the API container. ``sandbox`` / ``local`` with a
    # sandbox URL always go through the sandbox service.
    agent_onnx_verify: str | None = None
    # Checks waiting for one workspace, and across the server; beyond them a file is
    # stored as ``skipped`` (not checked).
    agent_onnx_pending_per_workspace: int = Field(3, ge=1)
    agent_onnx_queue_max: int = Field(20, ge=1)
    # One upload: longest it may take, the slowest it may go once the grace is over,
    # and how many may run at once on the whole server.
    agent_upload_max_seconds: int = Field(900, ge=5)
    agent_upload_min_bytes_per_second: int = Field(20_000, ge=0)
    agent_upload_grace_seconds: int = Field(30, ge=0)
    agent_max_concurrent_uploads: int = Field(4, ge=1)
    # Long polls one agent / one workspace may hold open at once.
    agent_max_claims_per_agent: int = Field(2, ge=1)
    agent_max_claims_per_workspace: int = Field(8, ge=1)
    agent_long_poll_seconds: int = Field(25, ge=0, le=55)
    # Requests per minute one agent may make, and failed-token attempts per IP.
    agent_rate_limit_per_minute: int = Field(600, ge=1)
    agent_auth_fail_limit: int = Field(20, ge=1)
    agent_auth_fail_window_seconds: int = Field(300, ge=1)
    # Wall clock of the ONNX check child process, and its address-space cap.
    agent_onnx_check_timeout_seconds: int = Field(20, ge=1)
    agent_onnx_check_memory_bytes: int = Field(2 * 1024**3, ge=64 * 1024 * 1024)
    agent_sweep_interval_seconds: int = Field(30, ge=5)
    # A job one agent holds longer than this is failed whatever its heartbeats say.
    agent_job_max_seconds: int = Field(24 * 3600, ge=60)
    # Docker image the "add agent" command names (the same image as the API).
    # Empty = the tag of this server's own version (never a floating ``latest``).
    agent_docker_image: str = ""
    # ---- Managed compute (compute/): Kubernetes executor, agent pools, project quotas.
    # Let workspace admins use the API pod's own service account ("in-cluster" clusters).
    # Off by default: it lends the platform's Kubernetes rights to workspace admins.
    k8s_allow_in_cluster: bool = False
    # In-memory fake cluster instead of real API calls (development and demos only).
    k8s_fake: bool = False
    # Image of pool nodes (the compute agent). Empty = the agent image (agent_docker_image).
    k8s_agent_image: str = ""
    # Address pool nodes reach the API on (in-cluster service URL). Empty = PYCARET_PUBLIC_BASE_URL.
    k8s_agent_url: str = ""
    # How often the pool scaler runs (bind queued work, launch / stop nodes).
    k8s_scaler_interval_seconds: int = Field(15, ge=5)
    # A launched node that never connects within this long is replaced.
    k8s_node_start_timeout_seconds: int = Field(900, ge=60)
    # Times a training job may be preempted (spot) and resumed without using a retry.
    k8s_max_preemptions: int = Field(10, ge=0, le=100)
    # Checkpoint-resume: largest checkpoint archive and the default upload interval.
    k8s_checkpoint_max_bytes: int = Field(2 * 1024**3, ge=1024)
    k8s_checkpoint_interval_seconds: int = Field(300, ge=30)
    # Home volume of a notebook server on a pool (GiB).
    k8s_notebook_storage_gi: int = Field(20, ge=1, le=10_000)
    # Default per-trial limits for AutoML / HPO trials on the local worker when a project
    # has no quota (None = no limit). CPU = threads; memory = GB above the trial's start.
    trial_cpu_limit: int | None = Field(default=None, ge=1)
    trial_memory_gb: float | None = Field(default=None, gt=0)
    # Longest a trial waits for a free slot of its project's concurrent-trials quota.
    trial_slot_wait_seconds: int = Field(3600, ge=0)  # 0 = do not wait for a free trial slot
    # ---- Code-first training jobs (dltrain): user code on the workspace's own agents.
    # Training jobs queued or running per workspace (safety net; the evaluation cap is
    # ``PlanLimits.max_concurrent_training_jobs``).
    dltrain_max_active_jobs_per_workspace: int = Field(20, ge=1)
    # Machines (nodes) one distributed job may use, and GPUs it may ask per node.
    dltrain_max_nodes: int = Field(8, ge=1, le=64)
    dltrain_max_gpus_per_node: int = Field(16, ge=0, le=64)
    # Longest a job may ask to run (its own timeout is capped to this).
    dltrain_max_timeout_seconds: int = Field(7 * 24 * 3600, ge=60)
    # An uploaded code folder: archive bytes, files inside, bytes once unpacked.
    dltrain_max_bundle_bytes: int = Field(200 * 1024 * 1024, ge=1024)
    dltrain_max_bundle_files: int = Field(5000, ge=1)
    dltrain_max_bundle_unpacked_bytes: int = Field(1024 * 1024 * 1024, ge=1024)
    # A model package (trained or imported) and its manifest.
    dltrain_max_package_bytes: int = Field(4 * 1024 * 1024 * 1024, ge=1024)
    dltrain_max_manifest_bytes: int = Field(256 * 1024, ge=1024)
    # Log lines a job keeps (all nodes, all attempts) and their total bytes.
    dltrain_max_log_lines_per_job: int = Field(50_000, ge=100)
    dltrain_max_log_bytes_per_job: int = Field(20 * 1024 * 1024, ge=10_000)
    # Environments per workspace (all versions) and the largest spec text.
    dltrain_max_environments_per_workspace: int = Field(200, ge=1)
    dltrain_max_spec_bytes: int = Field(64 * 1024, ge=256)
    # A REST prediction relayed to the agent serving a package: rows and wait.
    dltrain_predict_max_rows: int = Field(1000, ge=1)
    dltrain_predict_timeout_seconds: int = Field(30, ge=1, le=300)
    # Rate limits per workspace per hour: job submissions, imports, relayed predictions.
    rate_limit_training_jobs: int = Field(60, ge=1)
    rate_limit_package_imports: int = Field(30, ge=1)
    rate_limit_package_predict: int = Field(6000, ge=1)
    # --- data preparation recipes ("Prepare data", derived datasets) ---
    # Rows read from each input, rows / columns / cells of any table inside a recipe
    # (the plan's dataset caps apply to the result as well), memory estimate in MB,
    # the time budget of one run, and the width of a pivot.
    dataprep_max_input_rows: int = Field(1_000_000, ge=1000)
    dataprep_max_rows: int = Field(2_000_000, ge=1000)
    dataprep_max_columns: int = Field(500, ge=2)
    dataprep_max_cells: int = Field(60_000_000, ge=1000)
    dataprep_max_memory_mb: int = Field(1024, ge=16)
    dataprep_max_pivot_columns: int = Field(100, ge=2)
    dataprep_timeout_seconds: float = Field(120.0, gt=0)
    # Previews read only the first rows of each input and show a few rows per step.
    dataprep_preview_input_rows: int = Field(20_000, ge=100)
    dataprep_preview_rows: int = Field(8, ge=1, le=50)
    # A preview runs in the API process: short budget and few at once (more get 429).
    dataprep_preview_timeout_seconds: float = Field(15.0, gt=0)
    dataprep_preview_concurrency: int = Field(2, ge=1)
    # Builds running at once in one workspace (more are refused with 429).
    dataprep_max_concurrent_per_workspace: int = Field(2, ge=1)
    rate_limit_dataprep_preview_user: int = Field(40, ge=0)
    rate_limit_dataprep_preview_window_seconds: int = Field(60, ge=1)
    rate_limit_dataprep_build_user: int = Field(20, ge=0)
    rate_limit_dataprep_build_window_seconds: int = Field(3600, ge=1)
    dataprep_queue: str = "default"
    # Each build runs in a child process killed at the time budget plus this grace
    # (seconds), with an address-space limit in MB (0 = none). Tests switch it off.
    dataprep_isolate: bool = True
    dataprep_kill_grace_seconds: float = Field(10.0, ge=0)
    dataprep_process_memory_mb: int = Field(3072, ge=0)
    # Largest file (MB) and CPU seconds slack a build child may use (0 = no limit).
    dataprep_process_file_mb: int = Field(2048, ge=0)
    dataprep_process_cpu_slack_seconds: float = Field(30.0, ge=0)
    # Set only by the parent for a build child: whether billing (plan caps) is on, so the
    # child needs none of the payment secrets. ``None`` = derive it from the keys.
    dataprep_child_billing: bool | None = None
    # --- Scheduled predictions (pycaret_server/pred_schedules) ---
    # Safety nets that also apply to self-hosted installs (plan limits are
    # off there): schedules per workspace, runs (scheduled + manual) per
    # workspace per UTC day, mails per workspace per UTC day.
    pred_max_schedules_per_workspace: int = Field(100, ge=0)
    pred_max_runs_per_day_per_workspace: int = Field(500, ge=0)
    pred_max_emails_per_day_per_workspace: int = Field(200, ge=0)
    #: Data validation: most rows one run reads (more are cut, the run says so) and
    #: manual runs / suggestions per person per minute.
    validation_max_rows: int = Field(500_000, ge=1000)
    validation_runs_per_minute: int = Field(30, ge=0)
    # --- Scheduled reports and alerts (pycaret_server/analyst_reports) ---
    # Safety nets that also apply to self-hosted installs: schedules per workspace,
    # recipients of one schedule (members only), runs and mails per workspace per
    # UTC day, rows of one CSV, days a history row is kept, purge interval.
    report_max_schedules_per_workspace: int = Field(100, ge=0)
    report_max_recipients: int = Field(10, ge=1, le=50)
    report_max_runs_per_day_per_workspace: int = Field(500, ge=0)
    report_max_emails_per_day_per_workspace: int = Field(300, ge=0)
    report_email_rows: int = Field(25, ge=1, le=200)
    report_history_retention_days: int = Field(180, ge=1)
    report_purge_interval_minutes: int = Field(60, ge=1)
    report_min_interval_minutes: int = Field(5, ge=1)
    #: Seconds one report query may take, and rows of the data it may read.
    report_time_limit_seconds: float = Field(60.0, gt=0)
    rate_limit_report_send_user: int = Field(10, ge=0)
    rate_limit_report_send_window_seconds: int = Field(600, ge=1)
    #: Recipients of one schedule (members only, see ``pred_schedules.recipients``).
    pred_max_recipients: int = Field(10, ge=1, le=50)
    #: Largest CSV attached to a mail; bigger results get a link instead.
    pred_email_attach_max_bytes: int = Field(2 * 1024 * 1024, ge=0)
    #: Largest CSV a run may write / the private link serves.
    pred_output_max_bytes: int = Field(50 * 1024 * 1024, ge=1024)
    #: Days a run's result file can be downloaded; the latest one is always kept.
    pred_result_retention_days: int = Field(30, ge=1)
    #: Days a run's history row is kept.
    pred_history_retention_days: int = Field(180, ge=1)
    pred_purge_interval_minutes: int = Field(60, ge=1)
    # pred-to-data: how often sampled online predictions are folded into the prediction sinks, the
    # most rows a managed predictions / health data source keeps, and the default retention.
    pred_sink_sync_minutes: int = Field(15, ge=1)
    pred_sink_snapshot_rows: int = Field(200_000, ge=1000)
    pred_sink_retention_days: int = Field(90, ge=1)
    pred_sink_push_rows_max: int = Field(500_000, ge=1000)
    #: Per-address limits of the public CSV link and of the preview route.
    rate_limit_pred_link_ip: int = Field(60, ge=0)
    rate_limit_pred_link_window_seconds: int = Field(60, ge=1)
    rate_limit_pred_link_token: int = Field(120, ge=0)
    rate_limit_pred_link_miss_ip: int = Field(20, ge=0)
    rate_limit_pred_link_miss_window_seconds: int = Field(600, ge=1)
    rate_limit_pred_preview_user: int = Field(10, ge=0)
    rate_limit_pred_preview_window_seconds: int = Field(60, ge=1)
    rate_limit_pred_run_now_user: int = Field(10, ge=0)
    rate_limit_pred_run_now_window_seconds: int = Field(600, ge=1)

    # --- Actions after prediction (pycaret_server/actions) ---
    # Install safety nets; the plan limits above apply on top while billing is on.
    actions_max_rules_per_workspace: int = Field(50, ge=0)
    actions_max_destinations_per_workspace: int = Field(20, ge=0)
    #: Messages one workspace may send per hour (more are logged as skipped).
    actions_max_deliveries_per_hour: int = Field(120, ge=0)
    actions_max_deliveries_per_hour_per_rule: int = Field(20, ge=0)
    actions_max_emails_per_day_per_workspace: int = Field(100, ge=0)
    #: Largest body sent to a destination; the sample rows are dropped first.
    actions_max_payload_bytes: int = Field(16 * 1024, ge=1024)
    actions_max_sample_rows: int = Field(10, ge=0, le=50)
    actions_timeout_seconds: float = Field(5.0, gt=0, le=30)
    actions_delivery_retention_days: int = Field(30, ge=1)
    rate_limit_actions_test_user: int = Field(10, ge=0)
    rate_limit_actions_test_window_seconds: int = Field(60, ge=1)
    # --- Key drivers and narrated summaries (pycaret_server/drivers) ---
    # Rows the analysis reads (a bigger source is refused), seconds it may run
    # (it returns what it found so far), saved summaries per workspace, and
    # per-user rate limits of the analysis and of "run now".
    drivers_max_rows: int = Field(1_000_000, ge=1000)
    drivers_time_limit_seconds: float = Field(20.0, ge=1)
    drivers_max_digests_per_workspace: int = Field(10, ge=0)
    rate_limit_drivers_user: int = Field(30, ge=0)
    rate_limit_drivers_window_seconds: int = Field(60, ge=1)
    rate_limit_drivers_run_now_user: int = Field(10, ge=0)
    rate_limit_drivers_run_now_window_seconds: int = Field(600, ge=1)
    # --- public prediction forms (/f/{token}) ---
    form_max_per_workspace: int = Field(25, ge=1)
    form_max_fields: int = Field(80, ge=1)
    form_logo_max_bytes: int = Field(200_000, ge=1000)
    # A logo is decoded and re-drawn as PNG; larger pictures are refused.
    form_logo_max_pixels: int = Field(1_048_576, ge=1000)
    # Categories seen fewer times than this are not offered as choices (they may identify a person).
    form_min_category_count: int = Field(5, ge=1)
    # A column whose distinct values exceed this share of its rows is free text, not a list.
    form_max_category_ratio: float = Field(0.5, gt=0, le=1)
    # Body cap of the public JSON predict route (read after the guard and the token lookup).
    form_json_body_max_bytes: int = Field(32_000, ge=1000)
    # Per client address across every form, per day, and per form per day.
    rate_limit_form_predict_ip_global: int = Field(30, ge=0)
    rate_limit_form_predict_ip_day: int = Field(150, ge=0)
    form_daily_cap: int = Field(200, ge=0)
    # Operator kill switch: comma-separated form ids that never answer.
    form_disabled_ids: str = ""
    # Predictions per client address per form, and per form for everybody.
    rate_limit_form_predict_ip: int = Field(10, ge=0)
    rate_limit_form_predict_window_seconds: int = Field(60, ge=1)
    rate_limit_form_predict_form: int = Field(120, ge=0)
    # Pages and logos per client address; unknown tokens count tighter.
    rate_limit_form_view_ip: int = Field(120, ge=0)
    rate_limit_form_view_window_seconds: int = Field(60, ge=1)
    rate_limit_form_miss_ip: int = Field(20, ge=0)
    rate_limit_form_miss_window_seconds: int = Field(600, ge=1)
    # --- agency mode (clients, white label, client view links) ---
    agency_max_clients: int = Field(200, ge=1)
    agency_max_links_per_client: int = Field(20, ge=1)
    agency_link_default_days: int = Field(30, ge=1)
    agency_link_max_days: int = Field(365, ge=1)
    # Writes (clients, logos, links) per user per hour; usage exports per user per hour.
    rate_limit_agency_manage: int = Field(120, ge=0)
    rate_limit_agency_manage_window_seconds: int = Field(3600, ge=1)
    rate_limit_agency_usage: int = Field(30, ge=0)
    rate_limit_agency_usage_window_seconds: int = Field(3600, ge=1)

    # Editors creating or rotating links: per user per hour.
    rate_limit_form_manage: int = Field(20, ge=0)
    rate_limit_form_manage_window_seconds: int = Field(3600, ge=1)

    # --- external-deployment monitoring ingestion ---
    # Per-key token bucket (records per minute; also the burst size) and the
    # hard cap on a request body, both enforced before any DB work.
    monitor_ingest_records_per_minute: int = 12000
    monitor_ingest_max_body_bytes: int = 5 * 1024 * 1024
    # Oldest client-supplied record timestamp accepted (days).
    monitor_ingest_max_age_days: int = 30
    # Externally reachable base URL of this server (PYCARET_PUBLIC_URL); used
    # to build the monitor_url shown to users. Falls back to the request host.
    public_url: str | None = None

    # --- feature flags (platform phase progression) ---
    enable_deployments: bool = True  # in-house serving
    # Calls to a ``public`` deployment from outside its workspace, per client
    # IP and deployment (security fix AZ-2). 0 disables the limit.
    rate_limit_public_predict_ip: int = Field(60, ge=0)
    # Shadow challengers: queued copies of requests scored off the request path.
    challenger_shadow_queue_size: int = Field(200, ge=1)
    challenger_shadow_workers: int = Field(2, ge=1, le=16)
    # A request with more rows than this is not copied to shadow challengers.
    challenger_shadow_max_rows: int = Field(200, ge=1)
    # --- Model serving (serving_ops / serving_runtime) ---
    # Where dedicated serving runtimes come from: ``external`` (compose / Helm run them;
    # the gateway reaches ``serving_runtime_url_template``) or ``process`` (the API starts
    # one local child process per runtime: single-host installs and development).
    serving_runtime_launcher: str = "external"
    # ``{name}`` = the runtime's name, ``{id}`` = its id. Compose: ``http://serving:8040``
    # (one shared pool); Helm: ``http://<release>-serving-{name}:8040``.
    serving_runtime_url_template: str = "http://serving-{name}:8040"
    # Shared bearer token between the gateway and the runtimes (same value in both).
    # Empty with the ``external`` launcher = dedicated serving is off.
    serving_runtime_token: SecretStr | None = None
    serving_runtime_connect_timeout_seconds: float = Field(2.0, gt=0)
    serving_runtime_timeout_seconds: float = Field(30.0, gt=0)
    # Models one runtime keeps loaded (least recently used are unloaded first).
    serving_runtime_max_models: int = Field(20, ge=1)
    # Process launcher: first port tried for local runtimes (127.0.0.1 only).
    serving_runtime_port_base: int = Field(8040, ge=1024, le=65000)
    # Prometheus ``/metrics`` of a runtime without the token (Helm: ClusterIP only).
    serving_metrics_open: bool = False
    # How often rollouts advance, SLOs are evaluated and runtimes are probed.
    serving_tick_seconds: int = Field(30, ge=5)
    # --- Deploy targets (deploytargets) ---
    # A target connection without stored credentials may use the server's own cloud identity
    # (instance profile, workload identity, in-cluster service account) only when this is on.
    deploy_target_ambient_credentials: bool = False
    # Run the apply / teardown of a target deployment in the request instead of a worker thread
    # (tests, single-process development).
    deploy_target_run_inline: bool = False
    # Minimum seconds between two status syncs of one target deployment.
    deploy_target_sync_seconds: int = Field(60, ge=5)
    # Target deployments synced per serving tick.
    deploy_target_sync_batch: int = Field(25, ge=1)
    # Container image of the vLLM engine (Apache-2.0); pin a tag in production.
    deploy_vllm_image: str = "vllm/vllm-openai:latest"
    # ops-fleet: the platform autoscaler (scale to zero, rps / latency targets) patches the
    # replicas of runtimes that run on a compute pool. Operator opt-in: off = only the generated
    # HPA / KEDA manifests scale. Pod logs: lines one request may read, and the overall byte cap.
    fleet_autoscaler_enabled: bool = False
    fleet_pod_log_max_lines: int = Field(2000, ge=10, le=20000)
    fleet_pod_log_max_bytes: int = Field(512_000, ge=1024)
    # Async predictions: rows per request, how long a result is kept, and the
    # self-hosted ceiling of requests waiting per workspace.
    async_predict_max_rows: int = Field(10_000, ge=1)
    async_predict_ttl_hours: int = Field(24, ge=1)
    async_predict_max_pending: int = Field(200, ge=1)
    rate_limit_async_predict: int = Field(60, ge=0)
    rate_limit_async_predict_window_seconds: int = Field(60, ge=1)
    # Stream consumers: brokers on private addresses must be listed here
    # (``host`` or ``host:port``); public hosts are always allowed.
    stream_allowed_hosts: list[str] = Field(default_factory=list)
    stream_max_rows_per_message: int = Field(1_000, ge=1)
    stream_max_batch: int = Field(500, ge=1)
    stream_max_per_second: int = Field(200, ge=1)
    stream_max_consumers_self_hosted: int = Field(50, ge=1)
    # Run the stream consumers inside the API process (development); production
    # uses ``pycaret-server stream-consumers`` (compose profile ``streams``).
    stream_consumers_in_api: bool = False
    # Load tests: requests and threads of one test (self-hosted ceilings) and how many
    # tests one person may start per hour.
    load_test_max_requests: int = Field(2_000, ge=1)
    load_test_max_concurrency: int = Field(16, ge=1, le=64)
    rate_limit_load_test: int = Field(10, ge=0)
    rate_limit_load_test_window_seconds: int = Field(3600, ge=1)
    rate_limit_public_predict_window_seconds: int = Field(60, ge=1)
    # Size caps on the predict routes (public deployments take anonymous bodies):
    # raw body bytes (checked on Content-Length and while streaming) and total
    # cells (rows x columns) of one request.
    predict_max_body_bytes: int = Field(4 * 1024 * 1024, ge=1024)
    predict_max_cells: int = Field(250_000, ge=1)
    # Sheets/Excel kit and sample-sheet downloads, per user (each reads the dataset).
    rate_limit_sheets_kit: int = Field(30, ge=0)
    rate_limit_sheets_kit_window_seconds: int = Field(60, ge=1)
    # Version diffs per user (GET /pipeline-specs/{a}/diff/{b}).
    rate_limit_pipeline_diff: int = Field(120, ge=0)
    rate_limit_pipeline_diff_window_seconds: int = Field(60, ge=1)
    enable_websocket: bool = True  # event-stream fan-out

    # --- Phase 1: executor backend ---
    # ``inprocess`` (default) — RunOrchestrator's ThreadPoolExecutor runs
    # Jobs in the API process. Zero deps, fine for dev.
    # ``redis`` — backend produces Job rows + enqueues to Redis; the
    # ``pycaret-worker`` process picks them up. Required for multi-host
    # deploys + the GPU/queue segmentation that lands in Phase 14.
    runs_backend: str = "inprocess"
    redis_url: str = "redis://localhost:6379/0"
    # --- Rate limiting of public auth endpoints (Studio v2, Task 37) ---
    # Sliding window; Redis-backed when runs_backend == "redis", else in-memory.
    rate_limit_enabled: bool = True
    rate_limit_login_ip: int = Field(10, ge=0)
    rate_limit_login_email: int = Field(5, ge=0)
    rate_limit_login_window_seconds: int = Field(60, ge=1)
    # ``rate_limit_login_email`` counts attempts per (email, client IP), so a
    # third party cannot lock a chosen account out from their own address
    # (AU-7). Failed logins are also counted per (email, IP) over the longer
    # window below and that pair is throttled at
    # ``rate_limit_login_email_ip_failures``. Once an email collects
    # ``rate_limit_login_email_global`` failures across all IPs (a
    # distributed attack), IPs that have already failed for it must wait;
    # an IP with no recent failure for that email is never blocked, so a
    # correct password from a clean address always gets in. 0 disables.
    rate_limit_login_email_ip_failures: int = Field(20, ge=0)
    rate_limit_login_email_global: int = Field(100, ge=0)
    rate_limit_login_email_global_window_seconds: int = Field(900, ge=1)
    # A rotated refresh token presented again after this many seconds is
    # treated as stolen: every session of the user is revoked (AU-8). The
    # grace absorbs two tabs refreshing at once and an answer lost to a reload:
    # within it the old token is exchanged again.
    refresh_reuse_grace_seconds: int = Field(30, ge=0)
    rate_limit_signup_ip: int = Field(5, ge=0)
    rate_limit_signup_window_seconds: int = Field(3600, ge=1)
    # Sign-ups of all clients together per window (verification mail ceiling).
    rate_limit_signup_global: int = Field(300, ge=0)
    # Mail domains (comma-separated, subdomains included) that cannot sign up
    # on a hosted server, on top of the built-in throwaway list.
    signup_blocked_email_domains: str = ""
    # Members one user may add per hour across workspaces: the answer says
    # whether an address has an account, so it must not be free to probe.
    rate_limit_member_add_user: int = Field(60, ge=0)
    rate_limit_member_add_window_seconds: int = Field(3600, ge=1)
    # Honour X-Forwarded-For only behind a trusted reverse proxy. The client IP
    # is the entry ``forwarded_for_hops`` from the right (the proxy appends it).
    trust_forwarded_for: bool = False
    forwarded_for_hops: int = Field(1, ge=1)

    # Worker identity. When running multiple workers, each picks a unique
    # id (defaults to a per-process uuid in the worker entrypoint) so the
    # ``locked_by`` column on Jobs is meaningful.
    worker_id: str | None = None
    # Comma-separated queue names this worker listens on. Phase 14 routes
    # by class (cpu-heavy / gpu / inference); Phase 1 default is ``default``.
    worker_queues: str = "default"

    # --- Phase 2: object storage ---
    # ``local`` (default) — pickles land under ``artifact_dir`` and DB
    # rows store ``file://`` URIs. ``s3`` / ``minio`` swap in S3-compatible
    # APIs; the rest of the system reads ``stored_path`` opaquely.
    storage_backend: str = "local"
    storage_bucket: str | None = None
    storage_endpoint_url: str | None = None  # MinIO: http://localhost:9000
    # Where a browser can reach the object store, when that differs from
    # the address the server uses. MinIO behind a proxy is the common case:
    # the server talks to `http://minio:9000` over the compose network,
    # which no browser can resolve. Leave unset and the API streams
    # artifacts itself instead of emitting an unreachable redirect.
    storage_public_endpoint_url: str | None = None
    storage_region: str = "us-east-1"
    storage_access_key: str | None = None
    storage_secret_key: str | None = None

    # --- Running more than one API replica (see tests/test_multi_replica_*.py) ---
    # Seconds a per-process dataset profile / data doctor report may be served
    # for a driver-backed or object-store source before it is recomputed. The
    # Refresh button only clears the cache of the replica that served it, so
    # with several API replicas set this (e.g. 300) to bound how stale another
    # replica can be. 0 (default) keeps entries until invalidated (one process).
    shared_cache_ttl_seconds: int = Field(default=0, ge=0)
    # Most fitted pipelines one process keeps loaded for /predict (least
    # recently used goes first). 0 (default) = unbounded, as before; set it
    # when many replicas each serve many deployments and memory matters.
    serving_cache_max_models: int = Field(default=0, ge=0)

    # --- Free-form SQL data sources ---
    # Hard cap on rows a SQL-query data source may return when snapshotted.
    sql_query_max_rows: int = 1_000_000
    # Per-statement timeout applied to preview and snapshot SQL queries (seconds).
    sql_query_timeout_seconds: int = 120
    # Connection-setup timeout for preview / snapshot queries (seconds).
    sql_connect_timeout_seconds: int = 10
    # BigQuery ``maximum_bytes_billed`` for preview / snapshot query jobs (bytes).
    sql_bigquery_max_bytes_billed: int = 10 * 1024**3

    # --- Data at scale (``scale/``): partitioned Parquet, out-of-core stats ---
    # Rows per Parquet part written by an extraction or an out-of-core recipe.
    scale_partition_rows: int = Field(default=500_000, ge=1_000)
    # Rows fetched per round trip while streaming a database query to Parquet.
    scale_extract_chunk_rows: int = Field(default=50_000, ge=100)
    # Safety cap: rows one extraction may write (above it: fail, or stop and mark truncated).
    scale_extract_max_rows: int = Field(default=200_000_000, ge=1_000)
    # Per-statement timeout of a streamed extraction (longer than a preview).
    scale_extract_timeout_seconds: int = Field(default=3600, ge=10)
    # Memory one in-memory step may use; 0 = 40 % of the RAM this process sees.
    scale_memory_budget_bytes: int = Field(default=0, ge=0)
    # pandas needs this many times the Arrow bytes (object columns, copies).
    scale_pandas_overhead: float = Field(default=2.5, ge=1.0, le=20.0)
    # Local disk cache for Parquet parts read from S3 (DuckDB reads files).
    scale_local_cache_dir: Path | None = None
    scale_local_cache_max_bytes: int = Field(default=20 * 1024**3, ge=1024**2)
    # DuckDB memory limit (it spills to ``scale_local_cache_dir`` beyond it); 0 = the budget.
    scale_duckdb_memory_bytes: int = Field(default=0, ge=0)
    scale_duckdb_threads: int = Field(default=0, ge=0)
    # AutoML on large data: rows of the training sample (default and ceiling).
    scale_automl_sample_rows: int = Field(default=200_000, ge=1_000)
    scale_automl_sample_max_rows: int = Field(default=2_000_000, ge=1_000)
    # Smallest number of rows kept per class in a stratified sample.
    scale_stratified_min_per_class: int = Field(default=50, ge=1)
    # Full-data refit: passes over the data for partial_fit models, validation slice.
    scale_full_fit_max_epochs: int = Field(default=5, ge=1, le=50)
    scale_full_fit_validation_rows: int = Field(default=200_000, ge=1_000)
    # Dask scheduler (``tcp://host:8786``) for distributed XGBoost / LightGBM; empty = none.
    scale_dask_scheduler: str = ""
    # Ray cluster address for the optional Ray execution backend; empty = none.
    scale_ray_address: str = ""
    # Distributed batch scoring: rows per partition, parallel tasks, lease of a task.
    scale_batch_partition_rows: int = Field(default=250_000, ge=1_000)
    scale_batch_max_rows: int = Field(default=500_000_000, ge=1_000)
    scale_local_parallelism: int = Field(default=2, ge=1, le=64)
    # Hyperparameter search on a scale backend (launcher kind ``scale_backend``): the
    # ``module:function`` trial functions studies may run, comma-separated; ``module.*``
    # allows every function of a module. Empty = the launcher is off (it runs operator
    # code on the server or the Ray / Dask cluster, so it is opt-in).
    hpo_scale_functions: str = ""
    scale_task_lease_seconds: int = Field(default=900, ge=30)
    scale_task_max_attempts: int = Field(default=3, ge=1, le=20)
    # Rows of a partitioned batch kept for monitoring (drift, scored ids).
    scale_monitor_sample_rows: int = Field(default=50_000, ge=100)
    # Larger datasets (rows) draw their training sample in a job, never inside the run request.
    scale_sync_sample_max_rows: int = Field(default=5_000_000, ge=1_000)
    # Seconds between sweeps that queue partitions of silent workers again.
    scale_sweep_interval_seconds: int = Field(default=60, ge=5)
    # Concurrent materializations / out-of-core preparations per workspace.
    scale_max_active_jobs_per_workspace: int = Field(default=2, ge=1)
    # Rate limit of the expensive scale routes (per user per window).
    rate_limit_scale_user: int = Field(default=30, ge=0)
    rate_limit_scale_window_seconds: int = Field(default=600, ge=1)

    # --- Outbound connections to user-chosen destinations (egress guard) ---
    # Connectors (HTTP, SQL hosts) and the LLM base URL may only reach public
    # addresses. Set true on a self-hosted install whose databases or LLM
    # (e.g. Ollama) live on a private network or on this machine: private
    # (RFC 1918, CGNAT, ULA) and loopback addresses are then allowed.
    # Link-local and cloud-metadata addresses stay blocked either way.
    allow_private_egress: bool = False
    # Comma-separated hosts (``db.internal``), host suffixes
    # (``*.corp.example``) and IPs / CIDRs (``10.1.2.0/24``) that are always
    # allowed, whatever the address class.
    egress_allowed_hosts: str = ""
    # Verbs the HTTP connector may send (comma-separated). GET only by default.
    http_connector_methods: str = "GET"
    # BigQuery connections without a linked service-account key would run
    # as this server's own Google identity (Application Default Credentials).
    # Off by default; when on, ``bigquery_adc_projects`` (comma-separated,
    # empty = any) limits the projects such connections may name.
    bigquery_allow_adc: bool = False
    bigquery_adc_projects: str = ""

    # --- Integrations (object storage, Databricks, Hugging Face, trackers) ---
    # S3 / GCS / Azure connections that name no key would run as this server's own
    # cloud identity (IAM role, instance profile, managed identity). Off by default;
    # when on, ``object_ambient_scopes`` (comma-separated bucket / storage account
    # names, empty = any) limits what such connections may reach.
    object_allow_ambient_credentials: bool = False
    object_ambient_scopes: str = ""
    # Largest total size read from a bucket path into one table, bytes.
    object_max_bytes: int = Field(default=512 * 1024**2, ge=1)
    # Most files read from one folder.
    object_max_files: int = Field(default=500, ge=1)
    # Bytes read from a single file to build a preview (the rest is not downloaded
    # for formats that can be read in ranges).
    object_max_preview_bytes: int = Field(default=32 * 1024**2, ge=1024)
    # Objects returned by one browse page.
    object_browse_page_size: int = Field(default=200, ge=1, le=1000)
    # Rows pulled from one Hugging Face dataset import (the rest is dropped, flagged).
    hf_import_max_rows: int = Field(default=200_000, ge=1)
    # Total bytes downloaded when importing one Hugging Face model.
    hf_model_max_bytes: int = Field(default=1024**3, ge=1)
    # Runs one W&B import call brings in, and metric points kept per run.
    wandb_import_max_runs: int = Field(default=100, ge=1)
    wandb_import_max_points: int = Field(default=10_000, ge=1)

    # --- Batch predictions ---
    # Upper bound on an uploaded CSV / Excel / Parquet file for
    # ``POST /deployments/{id}/batch`` (checked while streaming to disk).
    batch_max_upload_bytes: int = 64 * 1024 * 1024
    # Rows and columns a batch input file may hold.
    batch_max_rows: int = Field(default=1_000_000, ge=1)
    batch_max_columns: int = Field(default=5_000, ge=1)
    # Decompressed-size bound for compressed tabular files (Excel workbooks
    # are zip archives; Parquet pages are compressed): data-source uploads
    # and batch inputs are refused before parsing when they would expand
    # past it, so a small upload cannot exhaust memory.
    upload_max_decompressed_bytes: int = Field(default=1024**3, ge=1)
    # "Download all models" archives one person may start per window.
    rate_limit_models_archive_user: int = Field(10, ge=0)
    rate_limit_models_archive_window_seconds: int = Field(600, ge=1)
    # Model files one "download all models" archive may add up to.
    model_archive_max_bytes: int = Field(default=2 * 1024**3, ge=1)
    # Entries a zip container (an .xlsx workbook) may declare: a 64 MB zip
    # can hold about a million, which costs memory in the directory read.
    upload_max_zip_entries: int = Field(default=10_000, ge=1)
    # Data rows a CSV or Parquet data-source upload may hold (batch input
    # has its own ``batch_max_rows``).
    upload_max_rows: int = Field(default=10_000_000, ge=1)
    # Columns, and cells (rows x columns), a data-source upload may hold.
    # Checked before pandas builds the table: a small JSON file whose records
    # all use different keys expands to a huge one.
    upload_max_columns: int = Field(default=20_000, ge=1)
    upload_max_cells: int = Field(default=200_000_000, ge=1)
    # Hosted plans: cells of ``data_inline`` in one run request (each trial
    # stores a copy of the rows).
    inline_data_max_cells: int = Field(default=200_000, ge=1)

    # --- Vision (image classification on CPU), see docs/superpowers/specs/2026-11-29-vision-design.md ---
    # Plan limits (``PlanLimits.max_images`` ...) override the three "plan-aware"
    # values below when billing is on; self-hosted uses them as they are.
    images_enabled: bool = True
    images_max_count: int = Field(default=20_000, ge=1)  # plan-aware
    images_max_zip_bytes: int = Field(default=200 * 1024**2, ge=1)  # plan-aware
    images_max_embed_seconds: int = Field(default=3600, ge=1)  # plan-aware
    images_max_image_bytes: int = Field(default=8 * 1024**2, ge=1)
    images_max_pixels: int = Field(default=12_000_000, ge=1)  # per photo
    images_predict_max_pixels: int = Field(default=12_000_000, ge=1)
    # Whole ingest: sum of width x height decoded, wall clock, memory of the child.
    images_max_total_pixels: int = Field(default=1_500_000_000, ge=1)
    images_ingest_seconds: int = Field(default=600, ge=1)
    images_ingest_memory_mb: int = Field(default=3072, ge=0)
    # Disk used by the re-encoded photos while an ingest runs, before the quota check.
    images_max_staging_bytes: int = Field(default=1024**3, ge=1)
    # Read deadlines: an idle gap, and a floor on the rate of an upload (total time =
    # size / rate + 30 s). A client that trickles gives its slot back.
    images_upload_idle_seconds: int = Field(default=30, ge=1)
    images_upload_min_bytes_per_s: int = Field(default=1024**2, ge=1024)
    images_predict_idle_seconds: int = Field(default=15, ge=1)
    images_predict_total_seconds: int = Field(default=60, ge=1)
    # Preparing the photos (embedding jobs) running or queued: per workspace and in all.
    images_embed_per_workspace: int = Field(default=2, ge=1)
    images_embed_global: int = Field(default=4, ge=1)
    rate_limit_image_predict_user: int = Field(120, ge=0)
    rate_limit_image_predict_window_seconds: int = Field(60, ge=1)
    images_max_uncompressed_bytes: int = Field(default=2 * 1024**3, ge=1)
    images_max_zip_entries: int = Field(default=110_000, ge=1)
    images_max_ratio: int = Field(default=200, ge=2)
    images_max_classes: int = Field(default=200, ge=2)
    images_ingest_per_workspace: int = Field(default=2, ge=1)
    images_ingest_global: int = Field(default=2, ge=1)
    # Directory of the pinned ONNX embedding model (model.onnx + manifest.json).
    images_model_path: str = "/opt/models/dinov2-small.onnx"
    images_model_manifest_path: str | None = None
    images_threads: int = Field(default=2, ge=1, le=16)
    images_batch_size: int = Field(default=16, ge=1, le=128)
    # Predict time: images per request, bytes per image, request body, pool.
    images_predict_max_images: int = Field(default=8, ge=1)
    images_predict_max_body_bytes: int = Field(default=32 * 1024**2, ge=1)
    images_predict_threads: int = Field(default=2, ge=1, le=16)
    images_predict_queue: int = Field(default=6, ge=1)
    rate_limit_image_ingest_user: int = Field(6, ge=0)
    rate_limit_image_features_user: int = Field(20, ge=0)
    rate_limit_image_ingest_window_seconds: int = Field(3600, ge=1)

    # --- Text classification on CPU (docs: design-textclf) ---
    texts_enabled: bool = True
    # ``onnx`` is the real model; ``fake`` is a hashing test double (tests only).
    texts_backend: str = Field(default="onnx", pattern="^(onnx|fake)$")
    # Directory with model.onnx, tokenizer.json, manifest.json (pinned, hashed).
    texts_model_dir: str = "/opt/models/text"
    texts_max_rows: int = Field(default=20_000, ge=1)  # plan-aware (plan max_images)
    texts_max_chars: int = Field(default=2_000, ge=20)  # cut before the model
    texts_max_tokens: int = Field(default=128, ge=8, le=512)  # cut by the tokenizer
    texts_max_classes: int = Field(default=50, ge=2)
    texts_batch_size: int = Field(default=32, ge=1, le=256)
    texts_threads: int = Field(default=2, ge=1, le=16)
    texts_child_memory_mb: int = Field(default=3072, ge=0)
    texts_request_seconds: int = Field(default=60, ge=1)  # one batch, wall clock
    texts_predict_max_rows: int = Field(default=32, ge=1)
    texts_predict_seconds: int = Field(default=30, ge=1)
    texts_predict_queue: int = Field(default=6, ge=0)
    # Fairness: slots one workspace may hold at once (of 1 + texts_predict_queue).
    texts_predict_workspace_slots: int = Field(default=2, ge=1)
    # Text-weighted budgets: one unit is 500 characters (min 1 per text), per window.
    rate_limit_text_units_ip: int = Field(default=600, ge=0)
    rate_limit_text_units_deployment: int = Field(default=3000, ge=0)
    rate_limit_text_units_window_seconds: int = Field(default=60, ge=1)
    texts_child_idle_seconds: int = Field(default=300, ge=1)
    rate_limit_text_predict_user: int = Field(120, ge=0)
    rate_limit_text_predict_window_seconds: int = Field(60, ge=1)
    rate_limit_text_features_user: int = Field(20, ge=0)
    rate_limit_text_features_window_seconds: int = Field(3600, ge=1)

    # --- Phase 8: notebook runtime ---
    # ``local`` (default) — no container spawn; sessions show up as
    # "backend unavailable" placeholders. Use this on Windows dev
    # boxes without Docker.
    # ``docker`` — spawns one JupyterLab container per session via the
    # host Docker CLI; ``notebook_image`` overrides the image.
    notebook_backend: str = "local"
    notebook_image: str | None = None
    notebook_data_dir: str | None = None
    notebook_network: str | None = None
    notebook_idle_timeout_seconds: int = 1800
    # --- Real server-side notebooks ("notebook servers") ---
    # Off by default. ``agent`` (production: the server runs on one of the workspace's
    # compute agents), ``kubernetes`` (a pod on a compute pool, see compute/workloads.py) or
    # ``docker`` (dev / single box; never with public signup).
    notebook_servers_enabled: bool = False
    notebook_server_runtime: str = "agent"
    notebook_server_image: str = "mymlflow/notebook-server:latest"
    # Origin that serves the proxy only (scheme://host[:port]); notebook output is untrusted JS.
    notebook_server_origin: str | None = None
    notebook_server_idle_default_seconds: int = Field(3600, ge=60)
    notebook_server_idle_min_seconds: int = Field(300, ge=60)
    notebook_server_idle_max_seconds: int = Field(86_400, ge=300)
    notebook_server_max_hours: int = Field(12, ge=1, le=168)
    # An open SSH session counts as activity for at most this long past the idle timeout
    # (PYCARET_NOTEBOOK_SSH_KEEPALIVE_MAX_HOURS); 0 = SSH never keeps a server alive.
    notebook_ssh_keepalive_max_hours: int = Field(12, ge=0, le=168)
    # Registry retention: pushed digests kept per environment (PYCARET_TRAINING_REGISTRY_KEEP_DIGESTS) and
    # how long a digest used by a job (or its tracking run) is protected from deletion.
    training_registry_keep_digests: int = Field(10, ge=1, le=1000)
    training_registry_protect_days: int = Field(30, ge=1, le=3650)
    notebook_server_key_ttl_seconds: int = Field(8 * 3600, ge=300, le=7 * 86_400)
    notebook_server_start_timeout_seconds: int = Field(600, ge=30)
    notebook_server_max_per_workspace: int = Field(25, ge=1)
    notebook_proxy_ticket_ttl_seconds: int = Field(3600, ge=60)
    notebook_proxy_max_body_bytes: int = Field(100 * 1024 * 1024, ge=1024)
    notebook_server_reap_interval_seconds: int = Field(60, ge=5)
    # Where the agent tunnels of notebook servers are tracked: ``memory`` (one API replica), ``redis``
    # (any replica can route to the tunnel owner; uses ``redis_url``) or ``auto`` (redis when runs_backend=redis).
    notebook_tunnel_broker: str = "auto"
    notebook_tunnel_owner_ttl_seconds: int = Field(30, ge=6, le=600)
    # JSON object overriding / extending the size catalogue (see notebooks/sizes.py).
    notebook_sizes_json: str | None = None
    # Notebook jobs (papermill-style runs on a compute agent).
    notebook_job_max_seconds: int = Field(3600, ge=10)
    notebook_job_max_output_bytes: int = Field(50 * 1024 * 1024, ge=1024)
    notebook_job_max_parameters_bytes: int = Field(64 * 1024, ge=64)
    notebook_versions_max: int = Field(200, ge=1)
    # --- Live co-editing of notebooks (collab-notebooks) ---
    # Off by default: it adds a WebSocket service, kept out of the 4-core VPS until switched on
    # (PYCARET_COLLAB_ENABLED=true). Rooms live in this process: run ONE API worker when it is on.
    collab_enabled: bool = False
    collab_max_peers_per_room: int = Field(8, ge=1, le=100)
    collab_max_rooms: int = Field(50, ge=1, le=10_000)
    collab_max_frame_bytes: int = Field(1024 * 1024, ge=1024)
    collab_max_doc_bytes: int = Field(32 * 1024 * 1024, ge=1024)
    # Compact the stored update log into one snapshot once it holds this many updates.
    collab_compact_after: int = Field(200, ge=10)
    collab_ticket_ttl_seconds: int = Field(60, ge=10, le=600)
    # Re-check each connection's access (revoked / downgraded) this often.
    collab_recheck_seconds: int = Field(30, ge=5)
    # Save the live document as a notebook version this long after the last edit (0 = never).
    collab_autosave_seconds: int = Field(60, ge=0)
    notebook_lite_key_ttl_seconds: int = Field(8 * 3600, ge=300, le=86_400)
    # CLI sign-in (device flow).
    device_code_ttl_seconds: int = Field(600, ge=60, le=3600)
    device_poll_interval_seconds: int = Field(5, ge=1, le=30)
    # Cost management: stop a notebook session idle for this many hours, whatever its own
    # ``idle_timeout_seconds`` says (0 = off). Checked every 15 minutes by the cost job.
    cost_notebook_idle_stop_hours: float = Field(0.0, ge=0, le=720)
    # ``lite`` — notebooks run in the user's browser (JupyterLite + Pyodide)
    # served from a SEPARATE origin, ``notebook_origin`` (scheme://host[:port],
    # e.g. https://notebooks.mymlflow.com). Nothing executes on this server.
    notebook_origin: str | None = None
    # Largest .ipynb a save may store (outputs included). The web proxy
    # (nginx ``client_max_body_size 8m``) refuses a larger request body before
    # the API sees it, so the limit stays at 7 MiB or less: the PUT body (the
    # notebook plus a few dozen bytes of JSON envelope) then always fits, and
    # a too-big notebook gets the coded ``notebook_too_large`` answer instead
    # of a bare proxy 413.
    notebook_max_bytes: int = Field(default=7 * 1024 * 1024, ge=1024, le=7 * 1024 * 1024)
    # Largest dataset sample handed to a browser notebook ("Add data").
    notebook_sample_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)

    # --- Phase 10: SMTP (email alert destination) ---
    # All optional. When ``smtp_host`` is unset, email-destination
    # alerts return a clean "SMTP not configured" error instead of
    # silently dropping.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_use_tls: bool = True
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    # Implicit TLS (SMTPS, usually port 465) instead of STARTTLS.
    smtp_ssl: bool = False
    # Display name put in front of a bare PYCARET_SMTP_FROM address
    # ("mymlflow <no-reply@mlflow.es>"). Empty disables it; a From that already
    # has a display name is used as is.
    smtp_from_name: str = "mymlflow"
    # Studio v2 account email (password reset + notifications) is enabled
    # exactly when ``smtp_host`` AND ``public_base_url`` are set. Links in
    # those emails are built from this absolute http(s) base URL of the *web
    # app* (PYCARET_PUBLIC_BASE_URL), never from the request Host header or
    # the CORS origins. Prod refuses to boot with SMTP but no base URL.
    public_base_url: str | None = None
    # Lifetime of a password-reset link (minutes).
    password_reset_ttl_minutes: int = Field(30, ge=5, le=1440)

    # --- Remote MCP endpoint (optional, off by default) ---
    # When on, the Streamable HTTP MCP server (package ``mlflow-es-mcp``) is
    # served at /mcp. It holds no credentials: each request's bearer API key
    # is forwarded with every REST call, dispatched in process into this app
    # with the MCP caller's address, so authorization, per-IP rate limits and
    # the audit log behave as for a direct REST call. Needs ``mlflow-es-mcp``
    # installed in the image.
    mcp_enabled: bool = False
    # Host / Origin values the /mcp endpoint accepts besides loopback and the
    # host of ``public_base_url`` (comma-separated; ``name:*`` matches any
    # port). Others get 421 / 403. Non-browser clients send no Origin.
    mcp_allowed_hosts: str = ""
    mcp_allowed_origins: str = ""
    # Admission limits of /mcp (``mcp_gate``): requests per client IP and per
    # API key, and rejected keys per client IP. 0 disables one. The REST calls
    # a tool makes also count against ``rate_limit_api_key``.
    rate_limit_mcp_ip: int = Field(240, ge=0)
    rate_limit_mcp_key: int = Field(120, ge=0)
    rate_limit_mcp_window_seconds: int = Field(60, ge=1)
    rate_limit_mcp_failures: int = Field(20, ge=0)
    rate_limit_mcp_failures_window_seconds: int = Field(300, ge=1)
    # MCP requests one API key may have in progress, per API process.
    mcp_max_concurrent_per_key: int = Field(4, ge=0)
    # Largest file ``upload_dataset(url=...)`` downloads over /mcp. Buffered
    # in memory while it goes through the upload route, so keep it modest.
    mcp_max_url_upload_bytes: int = Field(25 * _MB, ge=1)
    # Password-reset rate limits (Task 37 limiter): per IP and per email on the
    # request route, per IP on the confirm route.
    rate_limit_reset_ip: int = Field(5, ge=0)
    rate_limit_reset_email: int = Field(3, ge=0)
    rate_limit_reset_window_seconds: int = Field(3600, ge=1)
    # Email verification (PYCARET_REQUIRE_EMAIL_VERIFICATION). Unset means
    # "on exactly when public sign-up is on"; see
    # :meth:`email_verification_enabled`. It is enforced only while account
    # email works (SMTP host + public base URL); prod refuses to boot when
    # it is on without them, dev logs a warning and does not enforce it.
    require_email_verification: bool | None = None
    # Lifetime of a verification link (hours).
    email_verification_ttl_hours: int = Field(24, ge=1, le=168)
    # Verification-mail limits: per IP on resend and verify, and one
    # per-email bucket shared by sign-up and resend (so a 429 says nothing
    # about whether the address has an account).
    rate_limit_verify_ip: int = Field(10, ge=0)
    rate_limit_verify_email: int = Field(3, ge=0)
    rate_limit_verify_window_seconds: int = Field(3600, ge=1)
    # Paid LLM calls (consultations + test-connection), per user across all
    # /llm routes (audit LL-3). 0 disables.
    rate_limit_llm_user: int = Field(30, ge=0)
    rate_limit_llm_window_seconds: int = Field(300, ge=1)
    # Copilot proposals per workspace (all members together, same window), so
    # many members cannot multiply the workspace's provider bill. 0 disables.
    rate_limit_llm_workspace: int = Field(120, ge=0)
    # Ask your data (package ``ask_data``): questions per user and window (builder and
    # LLM alike; demo accounts get ``rate_limit_ask_demo``), the rows read from a
    # stored upload, the memory the frame may take, the time one query may use, and
    # how many turns are kept per user and data source.
    rate_limit_ask_user: int = Field(60, ge=0)
    rate_limit_ask_demo: int = Field(15, ge=0)
    rate_limit_ask_window_seconds: int = Field(300, ge=1)
    # SQL editor runs per user (saved queries included) per window.
    rate_limit_queries_user: int = Field(120, ge=0)
    rate_limit_queries_window_seconds: int = Field(300, ge=1)
    ask_max_rows: int = Field(500_000, ge=1000)
    ask_demo_max_rows: int = Field(20_000, ge=100)
    ask_max_memory_mb: int = Field(400, ge=16)
    ask_time_limit_seconds: float = Field(8.0, gt=0)
    # Semantic models: seconds one query may run and the most rows it may touch in joins and windows.
    semantic_time_limit_seconds: float = Field(20.0, gt=0)
    semantic_max_join_rows: int = Field(20_000_000, ge=1000)
    ask_history_max: int = Field(40, ge=1, le=500)
    # Turns kept per user across all data sources, model calls per workspace per day
    # (plan, retry and summary each count), how many queries may run at once in this
    # process (and how long a request waits for a slot), and how long a column summary
    # of a data source is reused.
    ask_history_user_max: int = Field(200, ge=1, le=5000)
    ask_llm_daily_workspace: int = Field(500, ge=0)
    ask_concurrency: int = Field(2, ge=1, le=32)
    ask_wait_seconds: float = Field(3.0, ge=0)
    ask_schema_cache_seconds: int = Field(60, ge=0)
    # Dashboards (package ``dashboards``): whole-render deadline, rows kept per panel, renders per
    # user and window, versions kept per dashboard, public links per workspace.
    dashboard_render_seconds: float = Field(20.0, gt=0)
    dashboard_panel_max_rows: int = Field(100, ge=1, le=200)
    # PNG / PDF export: the picture is drawn by a child process bounded in time and memory.
    dashboard_export_seconds: float = Field(40.0, gt=0)
    dashboard_export_memory_mb: int = Field(768, ge=128)
    dashboard_export_concurrency: int = Field(1, ge=1, le=8)
    rate_limit_dashboard_export_user: int = Field(20, ge=0)
    rate_limit_dashboard_export_window_seconds: int = Field(300, ge=1)
    rate_limit_dashboard_render_user: int = Field(120, ge=0)
    rate_limit_dashboard_render_window_seconds: int = Field(300, ge=1)
    dashboard_versions_keep: int = Field(30, ge=2, le=500)
    dashboard_share_max_active: int = Field(25, ge=1)
    dashboard_share_max_bytes: int = Field(1_000_000, ge=10_000)
    # Pivot tables: hard ceiling of cells one result may hold (the account cap may be lower).
    pivot_max_cells_ceiling: int = Field(200_000, ge=100)
    # Science tools: every run is a child process (science/runner.py). Wall-clock seconds of a
    # run (the account cap may be lower), memory of the child, runs at once in this process,
    # how long a request waits for a slot, rows a dataset may feed a tool, bytes of one input
    # (a pasted table or an instrument file), runs kept per workspace, points of a sweep and
    # how many run at once locally, and the seconds a compute agent may hold a sweep point.
    science_max_seconds: int = Field(60, ge=1, le=900)
    science_default_seconds: int = Field(20, ge=1, le=900)
    science_memory_mb: int = Field(1536, ge=256)
    science_concurrency: int = Field(2, ge=1, le=32)
    science_wait_seconds: float = Field(10.0, ge=0)
    science_max_rows: int = Field(200_000, ge=100)
    science_max_input_bytes: int = Field(8 * 1024 * 1024, ge=10_000)
    science_max_output_bytes: int = Field(4 * 1024 * 1024, ge=10_000)
    science_history_keep: int = Field(300, ge=10)
    science_sweep_points_ceiling: int = Field(2000, ge=1)
    science_sweep_local_parallelism: int = Field(2, ge=1, le=16)
    science_sweep_lease_seconds: int = Field(300, ge=15)
    science_reports_ceiling: int = Field(500, ge=1)
    rate_limit_science_user: int = Field(120, ge=0)
    rate_limit_science_window_seconds: int = Field(300, ge=1)
    # Data doctor checks (read the dataset and run the rules), per user. 0 disables.
    rate_limit_doctor_user: int = Field(60, ge=0)
    rate_limit_doctor_window_seconds: int = Field(300, ge=1)
    # Zero-shot labeling / extraction (package ``llm_extract``): rows per job, rows and
    # characters per model call, the size of the source file, jobs running at once per
    # process, estimated tokens a workspace may spend per day (the router reports no
    # provider usage, so tokens are estimated at 4 characters), previews per user and
    # window and per workspace and day.
    extract_max_rows: int = Field(5000, ge=10, le=100_000)
    extract_batch_rows: int = Field(10, ge=1, le=50)
    extract_cell_chars: int = Field(1000, ge=50, le=10_000)
    extract_max_bytes: int = Field(50_000_000, ge=100_000)
    extract_workers: int = Field(2, ge=1, le=16)
    # --- Evidence packs (package ``evidence``) ---
    # Base64 (url-safe) 32 bytes that seed the Ed25519 key that signs pack manifests. Empty:
    # derived from the secrets key, then from the JWT secret (development only).
    evidence_signing_key: str | None = None
    evidence_pack_max_mb: int = Field(200, ge=1, le=2000)
    evidence_file_max_mb: int = Field(25, ge=1, le=500)
    evidence_workers: int = Field(1, ge=1, le=4)
    evidence_audit_max_rows: int = Field(50_000, ge=100, le=1_000_000)
    rate_limit_evidence_generate: int = Field(6, ge=0)
    rate_limit_evidence_window_seconds: int = Field(3600, ge=1)
    rate_limit_evidence_verify: int = Field(20, ge=0)
    extract_daily_tokens_workspace: int = Field(2_000_000, ge=0)
    rate_limit_extract_preview: int = Field(10, ge=0)
    rate_limit_extract_window_seconds: int = Field(300, ge=1)
    extract_preview_daily_workspace: int = Field(100, ge=0)
    # Evidence-based confidence: the second pass runs on every row up to this many rows with text,
    # on a share of them above it; reviewers get a random sample of this size per band.
    extract_agreement_auto_rows: int = Field(500, ge=0)
    extract_agreement_sample: float = Field(0.2, gt=0, le=1)
    extract_review_sample: int = Field(50, ge=1, le=1000)
    extract_review_page: int = Field(10, ge=1, le=50)
    # --- Ask your documents (package ``rag``) ---
    # Caps of one upload, of one workspace's knowledge base, of the passages sent to the model.
    rag_max_file_bytes: int = Field(10 * 1024 * 1024, ge=1024)
    rag_max_pages: int = Field(200, ge=1)
    rag_max_chars: int = Field(1_000_000, ge=1000)
    rag_max_documents: int = Field(50, ge=1)
    rag_max_chunks_workspace: int = Field(5000, ge=10)
    rag_chunk_chars: int = Field(900, ge=200, le=4000)
    rag_chunk_overlap: int = Field(150, ge=0, le=1000)
    rag_top_k: int = Field(5, ge=1, le=12)
    rag_context_chars: int = Field(6000, ge=500)
    rag_question_max_chars: int = Field(500, ge=20)
    # Retrieval is "weak" (answer: I don't know, no model call) below these.
    rag_min_coverage: float = Field(0.34, ge=0, le=1)
    rag_min_cosine: float = Field(0.8, ge=0, le=1)
    # ``none`` (keyword only) or ``texts`` (the text-classification embedder, when installed).
    rag_embedder: str = "none"
    # The bounded parse child: wall clock, address space, parses at once per process.
    rag_parse_seconds: float = Field(30.0, gt=0)
    rag_parse_memory_mb: int = Field(1024, ge=128)
    rag_parse_concurrency: int = Field(2, ge=1, le=16)
    rag_parse_wait_seconds: float = Field(3.0, ge=0)
    # Uploads per user and window; questions per user and window; model calls per workspace per day.
    rate_limit_rag_upload_user: int = Field(20, ge=0)
    rate_limit_rag_upload_window_seconds: int = Field(3600, ge=1)
    rate_limit_rag_ask_user: int = Field(20, ge=0)
    rate_limit_rag_ask_window_seconds: int = Field(300, ge=1)
    rag_llm_daily_workspace: int = Field(300, ge=0)
    # --- RAG pipeline builder, guardrails, agent evaluation (package ``ragops``) ---
    # Kill switch (PYCARET_RAGOPS_ENABLED). Vector index: auto | pgvector | hnswlib | exact.
    ragops_enabled: bool = True
    ragops_index_backend: str = "auto"
    ragops_max_pipelines: int = Field(20, ge=1)
    ragops_max_documents_pipeline: int = Field(200, ge=1)
    ragops_max_chunks_pipeline: int = Field(50_000, ge=10)
    ragops_max_eval_items: int = Field(500, ge=1)
    ragops_max_sim_turns: int = Field(12, ge=1, le=50)
    ragops_max_sim_scenarios: int = Field(20, ge=1)
    ragops_max_judge_sessions: int = Field(200, ge=1)
    ragops_hashing_dim: int = Field(384, ge=64, le=2048)
    ragops_guardrail_event_days: int = Field(30, ge=1)
    ragops_guardrail_judge_timeout_seconds: float = Field(20.0, gt=0)
    # --- rag-connectors: document sources (object storage, web crawl, REST), scheduled sync ---
    # Documents / pages one sync may read, bytes per fetched document, crawl depth, wall-clock of one sync,
    # sources one scheduler tick may run, the default delay between two requests to one site.
    rag_source_max_items: int = Field(500, ge=1)
    rag_source_max_item_bytes: int = Field(10 * 1024 * 1024, ge=1024)
    rag_source_max_depth: int = Field(3, ge=0, le=10)
    rag_source_sync_seconds: int = Field(900, ge=10, le=7200)
    rag_source_ticks_per_run: int = Field(2, ge=1, le=20)
    rag_source_crawl_delay_seconds: float = Field(0.5, ge=0, le=30)
    rag_source_user_agent: str = "mlflow-es-rag-crawler/1.0"
    # --- gateway semantic cache (llm_endpoints.optimizer) ---
    # Kill switch, and the longest entry lifetime / most entries one endpoint may ask for.
    gateway_cache_enabled: bool = True
    gateway_cache_max_ttl_seconds: int = Field(7 * 86400, ge=60)
    gateway_cache_max_entries_endpoint: int = Field(5000, ge=10)
    # --- Transform layer (package ``transforms``): SQL models, incremental sync, backfill ---
    # Kill switch (PYCARET_TRANSFORMS_ENABLED); rows a model reads / writes per run; the time one
    # model run may take; models per workspace; partitions of one backfill.
    transforms_enabled: bool = True
    transform_max_input_rows: int = Field(2_000_000, ge=1)
    transform_max_output_rows: int = Field(2_000_000, ge=1)
    transform_timeout_seconds: int = Field(300, ge=5, le=3600)
    transform_max_models: int = Field(500, ge=1)
    transform_backfill_max_partitions: int = Field(366, ge=1)
    transform_backfill_max_concurrency: int = Field(4, ge=1, le=16)
    # --- LLM endpoints (gateway at /llm/v1, package ``llm_endpoints``) ---
    # Kill switch: off unless the operator turns it on (PYCARET_LLM_ENDPOINTS_ENABLED).
    llm_endpoints_enabled: bool = False
    # Largest accepted request body (bytes) and the time caps of one call (s):
    # whole non-streaming call, wait for the first byte, whole stream.
    llm_ep_max_request_bytes: int = Field(1_000_000, ge=1024)
    llm_ep_timeout_seconds: int = Field(120, ge=5, le=900)
    llm_ep_first_byte_seconds: int = Field(60, ge=2, le=900)
    llm_ep_max_stream_seconds: int = Field(600, ge=10, le=3600)
    # Calls in flight at once: per workspace, API key and user, and in total.
    # Shared across API processes when the Redis backend is on, per process
    # otherwise (a crashed process's slots expire on their own in Redis).
    # Defaults suit a small shared server with open sign-up (env: PYCARET_LLM_EP_MAX_CONCURRENT_*).
    llm_ep_max_concurrent_workspace: int = Field(4, ge=1)
    llm_ep_max_concurrent_workspace_free: int = Field(2, ge=1)
    llm_ep_max_concurrent_key: int = Field(4, ge=1)
    llm_ep_max_concurrent_user: int = Field(2, ge=1)
    llm_ep_max_concurrent_ip: int = Field(4, ge=1)
    llm_ep_max_concurrent_total: int = Field(16, ge=1)
    # Reads of the usage chart per user per minute (it scans a window of rows).
    llm_ep_usage_per_minute: int = Field(30, ge=1)
    # Stream time limit of workspaces on the hosted free plan (seconds).
    llm_ep_free_max_stream_seconds: int = Field(180, ge=10, le=3600)
    # Provider answers are untrusted: caps on a non-streaming body, on a whole
    # stream and on one SSE line (bytes). A longer one aborts the call.
    llm_ep_max_response_bytes: int = Field(2_000_000, ge=1024)
    llm_ep_max_stream_bytes: int = Field(8_000_000, ge=1024)
    llm_ep_max_line_bytes: int = Field(1_000_000, ge=1024)
    # Name lookups of provider hosts: threads reserved for them and the time one may take.
    llm_ep_dns_threads: int = Field(8, ge=1)
    llm_ep_dns_timeout_seconds: float = Field(5.0, gt=0, le=60)
    # TCP ports a provider URL may use on a hosted server (self-hosted private
    # egress and allow-listed hosts are exempt). Comma separated.
    llm_ep_allowed_ports: str = "443,80"
    # Usage rows older than this many days are deleted by the maintenance job.
    llm_ep_usage_retention_days: int = Field(90, ge=1, le=3650)
    # Per-IP and per-workspace limits of the "test connection" probe (per 5 minutes).
    llm_ep_test_per_ip: int = Field(30, ge=1)
    llm_ep_test_per_workspace: int = Field(30, ge=1)
    # Hard ceilings an endpoint may be configured with.
    llm_ep_max_output_tokens: int = Field(32_000, ge=1)
    # Hosted free plan caps: endpoints, monthly budget (USD), output tokens, calls/min.
    llm_ep_free_max_endpoints: int = Field(2, ge=0)
    llm_ep_free_max_budget_usd: float = Field(5.0, ge=0)
    llm_ep_free_max_output_tokens: int = Field(1024, ge=1)
    llm_ep_free_max_rate_per_min: int = Field(20, ge=1)
    # --- Foundation models and fine-tuning (package ``finetune``) ---
    finetune_enabled: bool = True
    finetune_max_rows: int = Field(50_000, ge=10, le=2_000_000)
    finetune_min_rows: int = Field(20, ge=2)
    finetune_max_active_per_workspace: int = Field(1, ge=1, le=20)
    finetune_max_history_points: int = Field(1000, ge=50, le=10_000)
    finetune_max_result_bytes: int = Field(200_000, ge=10_000)
    finetune_create_per_hour: int = Field(10, ge=0)
    finetune_hosted_max_bytes: int = Field(50_000_000, ge=100_000)
    finetune_hub_lookups_per_hour: int = Field(30, ge=0)
    # --- LLM evaluation and monitoring (package ``llm_eval``; needs the endpoints above) ---
    llm_eval_enabled: bool = True
    llm_eval_max_sets: int = Field(50, ge=1)
    llm_eval_max_rows: int = Field(200, ge=1, le=5000)
    llm_eval_free_max_rows: int = Field(50, ge=1)
    llm_eval_max_input_chars: int = Field(8000, ge=100)
    llm_eval_max_expected_chars: int = Field(2000, ge=10)
    llm_eval_max_candidates: int = Field(4, ge=1, le=10)
    llm_eval_max_runs_per_day: int = Field(30, ge=1)
    llm_eval_free_max_runs_per_day: int = Field(5, ge=1)
    llm_eval_max_active_runs: int = Field(1, ge=1)
    llm_eval_default_budget_usd: float = Field(2.0, gt=0)
    llm_eval_max_budget_usd: float = Field(20.0, gt=0)
    llm_eval_free_max_budget_usd: float = Field(2.0, gt=0)
    llm_eval_max_tokens: int = Field(2000, ge=16)
    llm_eval_start_per_minute: int = Field(6, ge=1)
    llm_eval_concurrency: int = Field(2, ge=1, le=8)
    #: Samples kept per endpoint when sampling is on, and the share of calls ceiling.
    llm_monitor_max_samples: int = Field(500, ge=1)
    llm_monitor_max_sample_rate: float = Field(0.2, gt=0, le=1)
    llm_monitor_max_retention_days: int = Field(30, ge=1, le=365)
    llm_monitor_per_minute: int = Field(30, ge=1)
    # --- GenAI ops: prompt registry, LLM traces, feedback, judges on traces (package ``genai``) ---
    genai_enabled: bool = True
    #: Record the platform's own LLM calls (advisors, copilot, ask data, documents) as traces.
    genai_trace_platform: bool = True
    #: Days a trace is kept (the evaluation account's ``max_trace_retention_days`` may lower it).
    genai_trace_retention_days: int = Field(30, ge=1, le=3650)
    #: Longest retention a workspace admin may choose (the license may lower it further).
    genai_trace_max_retention_days: int = Field(365, ge=1, le=3650)
    genai_max_request_bytes: int = Field(5 * _MB, ge=1024)
    genai_max_spans_per_request: int = Field(2000, ge=1)
    genai_max_spans_per_trace: int = Field(1000, ge=1)
    #: Characters kept of a span's input and of its output.
    genai_max_payload_chars: int = Field(16_000, ge=100)
    genai_max_attributes: int = Field(64, ge=1)
    genai_max_attribute_bytes: int = Field(8000, ge=256)
    genai_max_events: int = Field(20, ge=0)
    genai_ingest_per_minute: int = Field(600, ge=1)
    genai_max_prompts: int = Field(200, ge=1)
    genai_max_versions: int = Field(500, ge=1)
    genai_max_template_chars: int = Field(20_000, ge=100)
    genai_max_links_per_version: int = Field(200, ge=1)
    genai_judge_max_traces: int = Field(50, ge=1, le=500)
    genai_judge_max_active: int = Field(1, ge=1)
    genai_judge_start_per_minute: int = Field(10, ge=1)
    genai_judge_default_budget_usd: float = Field(1.0, gt=0)
    genai_judge_max_budget_usd: float = Field(20.0, gt=0)
    genai_export_max_rows: int = Field(5000, ge=1)
    genai_export_per_minute: int = Field(20, ge=1)
    # Online evaluation: judges scoring a sampled share of incoming traces (background job).
    genai_online_enabled: bool = True
    #: Seconds a trace must be quiet (no new spans) before an online rule scores it.
    genai_online_settle_seconds: int = Field(60, ge=0, le=86_400)
    #: Traces one rule scores per run of the job (every ``genai_online_interval_seconds``).
    genai_online_max_per_tick: int = Field(20, ge=1, le=1000)
    genai_online_interval_seconds: int = Field(120, ge=10)
    genai_max_online_rules: int = Field(20, ge=1)
    genai_max_mask_rules: int = Field(50, ge=1)
    # --- Registry and governance (govern2) ---
    #: Largest model bundle (bytes) a workspace may import or export.
    transfer_max_bytes: int = Field(512 * 1024 * 1024, ge=1024)
    #: GitHub REST base URL for registry commit statuses (a GitHub Enterprise URL works too).
    github_api_url: str = "https://api.github.com"
    #: Seconds between runs of the audit-stream shipper, rows per batch, and the pause
    #: (seconds) before a row is shipped so late commits keep their order.
    audit_sink_interval_seconds: int = Field(30, ge=5)
    audit_sink_batch: int = Field(500, ge=1, le=5000)
    audit_sink_lag_seconds: int = Field(5, ge=0, le=600)
    # Agent runtime (``agent_runtime``): worker threads that run agent loops when Redis is
    # off, characters of one tool result shown to the model, and the hard ceiling on the
    # steps / seconds any agent spec may ask for.
    agentrt_workers: int = Field(2, ge=1, le=32)
    agentrt_tool_output_chars: int = Field(8000, ge=500, le=200_000)
    agentrt_max_steps: int = Field(50, ge=1, le=500)
    agentrt_max_timeout_seconds: int = Field(1800, ge=10, le=86_400)
    # agents-ship: messages kept per conversation thread, long-term memory items kept per
    # agent (oldest dropped first) and their default retention, how long a published-agent
    # call waits for its run before answering "still working", anonymous chat-page messages
    # per published agent per UTC day, evaluation cases per set, and the agent-call depth.
    agentrt_thread_max_messages: int = Field(200, ge=10, le=10_000)
    agentrt_memory_max_items: int = Field(2000, ge=10, le=100_000)
    agentrt_memory_retention_days: int = Field(90, ge=1, le=3650)
    agentrt_publish_wait_seconds: int = Field(60, ge=1, le=600)
    agentrt_public_daily_cap: int = Field(200, ge=0, le=1_000_000)
    agentrt_eval_max_cases: int = Field(50, ge=1, le=1000)
    agentrt_max_depth: int = Field(3, ge=1, le=10)
    # Public API: requests per API key per window (every route; sessions are
    # not counted). Responses carry X-RateLimit-* headers. 0 disables.
    rate_limit_api_key: int = Field(600, ge=0)
    rate_limit_api_key_window_seconds: int = Field(60, ge=1)
    # --- Tracking: runs logged from the user's own code (api/tracking.py) ---
    tracking_max_params_per_run: int = Field(500, ge=1)
    tracking_max_tags_per_run: int = Field(100, ge=1)
    tracking_max_key_length: int = Field(250, ge=8, le=250)
    tracking_max_param_value_length: int = Field(6000, ge=1)
    tracking_max_tag_value_length: int = Field(5000, ge=1)
    tracking_max_metric_keys_per_run: int = Field(500, ge=1)
    tracking_max_metric_points_per_run: int = Field(100_000, ge=1)
    # One log-batch request: metrics / params / tags.
    tracking_max_batch_metrics: int = Field(1000, ge=1)
    tracking_max_batch_params: int = Field(100, ge=1)
    tracking_max_batch_tags: int = Field(100, ge=1)
    tracking_max_file_bytes: int = Field(50 * _MB, ge=1024)
    tracking_max_files_per_run: int = Field(500, ge=1)
    tracking_max_file_bytes_per_run: int = Field(500 * _MB, ge=1024)
    tracking_max_model_bytes: int = Field(25 * _MB, ge=1024)
    # Per workspace (hosted free plan: a tenth, see tracking.limits). Counted from the counters.
    tracking_max_experiments_per_workspace: int = Field(500, ge=1)
    tracking_max_runs_per_workspace: int = Field(20_000, ge=1)
    tracking_max_metric_points_per_workspace: int = Field(5_000_000, ge=1)
    # File and model bytes of a workspace; applies even when billing is off.
    tracking_max_bytes_per_workspace: int = Field(10 * _GB, ge=1024)
    tracking_max_model_versions: int = Field(50, ge=1)
    # Uploads in flight (this process): per user and in total; registrations in total.
    tracking_max_concurrent_uploads_per_user: int = Field(2, ge=1)
    tracking_max_concurrent_uploads: int = Field(8, ge=1)
    tracking_max_concurrent_registrations: int = Field(2, ge=1)
    # ONNX model checks and the sandbox process that loads and runs user models.
    # User-supplied ONNX files are parsed and run by onnxruntime; on the hosted service that must
    # not happen next to the server's secrets. ``None`` = on, except when environment is "prod".
    tracking_onnx_enabled: bool | None = None
    tracking_onnx_max_nodes: int = Field(20_000, ge=1)
    tracking_onnx_max_tensor_elements: int = Field(50_000_000, ge=1)
    tracking_onnx_worker_memory_mb: int = Field(2048, ge=256)
    tracking_onnx_load_timeout_seconds: float = Field(30.0, gt=0)
    tracking_onnx_predict_timeout_seconds: float = Field(20.0, gt=0)
    tracking_onnx_max_predict_rows: int = Field(10_000, ge=1)
    # Models trained elsewhere, uploaded and served here (``model_upload``). Pickle / joblib files
    # are programs: they are only ever loaded in a resource-capped child process with no secrets
    # (``sandbox``) or not accepted at all (``off``). ONNX and native booster files stay available.
    model_upload_pickle: Literal["sandbox", "off"] = "sandbox"
    model_upload_max_bytes: int = Field(200 * _MB, ge=1024)
    model_upload_max_sample_bytes: int = Field(5 * _MB, ge=1024)
    model_upload_max_per_day: int = Field(50, ge=0)
    #: Workspace roles that hold ``models.upload_executable`` besides workspace admins (comma list).
    model_upload_executable_roles: str = ""
    #: Extra top-level modules a pickle may name (comma list), on top of the built-in allowlist.
    model_upload_extra_modules: str = ""
    model_upload_memory_mb: int = Field(3072, ge=256)
    model_upload_inspect_timeout_seconds: float = Field(120.0, gt=0)
    model_upload_predict_timeout_seconds: float = Field(30.0, gt=0)
    model_upload_max_predict_rows: int = Field(10_000, ge=1)
    #: Serving children kept alive at once (one per uploaded model in use, least recently used out).
    model_upload_max_workers: int = Field(4, ge=1)
    # Tracking writes per user per window, and new runs per user per hour. 0 disables.
    rate_limit_tracking_writes: int = Field(1200, ge=0)
    rate_limit_tracking_writes_window_seconds: int = Field(60, ge=1)
    rate_limit_tracking_runs: int = Field(600, ge=0)
    rate_limit_tracking_runs_window_seconds: int = Field(3600, ge=1)
    # Metric points per user (or API key) per minute, charged in blocks of 100.
    rate_limit_tracking_points: int = Field(60_000, ge=0)
    rate_limit_tracking_reads: int = Field(600, ge=0)
    # Model registrations per workspace per hour.
    rate_limit_tracking_models: int = Field(10, ge=0)
    # --- Tracking at parity (nested runs, notes, inputs, logged models, reports, imports) ---
    tracking_max_notes_length: int = Field(50_000, ge=100)
    tracking_max_inputs_per_run: int = Field(100, ge=1)
    # Size of the JSON of one input's schema / profile, of a model's signature / input example.
    tracking_max_input_json_bytes: int = Field(64 * 1024, ge=1024)
    tracking_max_experiment_tags: int = Field(100, ge=1)
    tracking_max_nesting_depth: int = Field(20, ge=1)
    tracking_max_search_results: int = Field(1000, ge=1)
    tracking_max_compare_runs: int = Field(20, ge=2)
    tracking_max_logged_models_per_run: int = Field(100, ge=1)
    tracking_max_files_per_model: int = Field(200, ge=1)
    # Preview of a run file in the browser: what is read from the store at most.
    tracking_preview_max_bytes: int = Field(2 * _MB, ge=1024)
    tracking_preview_csv_rows: int = Field(200, ge=1)
    tracking_presign_seconds: int = Field(900, ge=60, le=7 * 24 * 3600)
    # Reports: per workspace (scaled like the other tracking caps), versions per report, size.
    tracking_max_reports_per_workspace: int = Field(200, ge=1)
    tracking_max_report_versions: int = Field(200, ge=1)
    tracking_max_report_bytes: int = Field(256 * 1024, ge=1024)
    tracking_max_report_blocks: int = Field(100, ge=1)
    # Dashboards of panels (per project) and alert rules on run metrics (per workspace).
    tracking_max_dashboards_per_project: int = Field(50, ge=1)
    tracking_max_dashboard_panels: int = Field(30, ge=1)
    tracking_max_alert_rules_per_workspace: int = Field(20, ge=1)
    tracking_max_table_preview_rows: int = Field(500, ge=1)
    tracking_max_table_preview_bytes: int = Field(8 * _MB, ge=1024)
    # Imports from another tracking server or from export files.
    tracking_max_imports_per_day: int = Field(20, ge=0)
    tracking_import_max_runs: int = Field(5000, ge=1)
    tracking_import_upload_bytes: int = Field(50 * _MB, ge=1024)
    tracking_import_timeout_seconds: float = Field(30.0, gt=0)
    # Hosts an import may call: private addresses are refused unless this is on (self-hosted).
    tracking_import_allow_private: bool = False
    # How long a completed ``Idempotency-Key`` is remembered (seconds), and how
    # long the in-flight marker lives: a crashed request blocks retries for at
    # most that long (long steps refresh it).
    idempotency_ttl_seconds: int = Field(86400, ge=60)
    idempotency_pending_ttl_seconds: int = Field(120, ge=5)

    # --- Temporary demo accounts (``POST /auth/demo``; pycaret_server/demo.py) ---
    # Off by default. A demo is a throwaway account in its own workspace,
    # signed in straight away, that stops working after ``demo_ttl_hours``
    # and is deleted ``demo_purge_grace_days`` later. The client IP only rate
    # limits: at most ``demo_max_per_ip`` demos per ``demo_ip_window_days``
    # (an HMAC of the IP, keyed with the JWT secret, per slot), so offices and
    # carrier-grade NAT are not locked out. Whoever needs more or longer
    # opens an evaluation account with a verified email. The IP is the one
    # ``client_ip`` resolves, so behind a proxy set PYCARET_TRUST_FORWARDED_FOR / _HOPS.
    demo_enabled: bool = False
    # "Sign in with Google" (OAuth 2.0 / OIDC, see ``pycaret_server/google_auth.py``).
    # Off unless both are set (``MLFLOW_GOOGLE_CLIENT_ID`` /
    # ``MLFLOW_GOOGLE_CLIENT_SECRET``) and ``public_base_url`` is set: the
    # redirect URI is ``<public_base_url>/api/v1/auth/google/callback``.
    # Email domains workspaces may claim for single sign-on (comma-separated,
    # ``PYCARET_SSO_ALLOWED_DOMAINS``). A domain nobody proved ownership of
    # would let any admin sign in as anyone at it, so none is usable until the
    # operator lists it here. Empty (default) = SSO claims are refused.
    sso_allowed_domains: str = ""
    # Two-factor sign-in (``pycaret_server/mfa.py``). ``PYCARET_MFA_REQUIRED``
    # makes every interactive session of the installation pass a second
    # factor (workspaces can also require it on their own). Security keys /
    # passkeys use ``webauthn_rp_id`` (default: the host of ``public_base_url``)
    # and accept the origins in ``webauthn_origins`` besides that URL.
    mfa_required: bool = False
    webauthn_rp_id: str | None = None
    webauthn_origins: str = ""
    # SAML 2.0 single sign-on (``pycaret_server/saml.py``): the SP signs no
    # requests; clock skew tolerated on assertion times, in seconds.
    saml_clock_skew_seconds: int = Field(120, ge=0, le=900)
    # SCIM 2.0 provisioning: requests per minute per token.
    rate_limit_scim_per_minute: int = Field(600, ge=0)
    # This process runs the in-process scheduler (``PYCARET_SCHEDULER_ENABLED``).
    # A Helm install with several API replicas turns it off on the API pods
    # and runs one scheduler Deployment; the leader lock is a second guard.
    scheduler_enabled: bool = True
    google_client_id: str | None = None
    google_client_secret: str | None = None
    demo_ttl_hours: int = Field(72, ge=1, le=168)
    demo_ip_window_days: int = Field(1, ge=1)
    demo_max_per_ip: int = Field(10, ge=1)
    # Demos created per rolling hour across all clients (counted in the DB).
    demo_max_per_hour: int = Field(20, ge=1)
    # Per-IP request limit on the demo route (on top of the one-per-IP rule).
    rate_limit_demo_ip: int = Field(5, ge=0)
    rate_limit_demo_window_seconds: int = Field(3600, ge=1)
    # Data import from a public URL ("Add data" > From a URL). The byte cap
    # counts the bytes on the wire *and* the decoded bytes, and is never above
    # the upload cap. Timeouts: connect, per read, whole download.
    url_import_enabled: bool = True
    url_import_max_bytes: int = Field(default=32 * 1024 * 1024, ge=1024)
    url_import_connect_timeout_seconds: float = Field(5.0, gt=0, le=60)
    url_import_read_timeout_seconds: float = Field(10.0, gt=0, le=120)
    url_import_total_timeout_seconds: float = Field(60.0, gt=0, le=600)
    url_import_max_concurrent: int = Field(4, ge=1)
    # Decoded size a URL import may expand to (xlsx / Parquet), well under the upload
    # limit: anyone with an account can start one. JSON is held as Python objects.
    url_import_max_decompressed_bytes: int = Field(default=256 * 1024 * 1024, ge=1024)
    url_import_max_json_bytes: int = Field(default=8 * 1024 * 1024, ge=1024)
    rate_limit_url_import_ip: int = Field(30, ge=0)
    rate_limit_url_import_user: int = Field(10, ge=0)
    rate_limit_url_import_workspace: int = Field(30, ge=0)
    rate_limit_url_import_window_seconds: int = Field(3600, ge=1)
    # Sample datasets and synthetic copies, per signed-in user.
    rate_limit_data_create_user: int = Field(30, ge=0)
    rate_limit_data_create_window_seconds: int = Field(600, ge=1)
    # Shopify / WooCommerce / HubSpot connectors: one read walks at most this many pages
    # for at most this long (a cap is an error, never a silent cut), and a write-back
    # call updates at most this many records, a few calls per person per window.
    store_connector_max_pages: int = Field(400, ge=1)
    store_connector_max_total_seconds: float = Field(300.0, gt=0, le=3600)
    store_connector_push_max_records: int = Field(200, ge=1, le=5000)
    #: Most people one CRM push (``/deployments/{id}/crm-push``) may write; it runs as a background job.
    crm_push_max_people: int = Field(50_000, ge=1, le=1_000_000)
    rate_limit_connector_push_user: int = Field(10, ge=0)
    rate_limit_connector_push_window_seconds: int = Field(3600, ge=1)
    # Rows a synthetic copy may have; the source is sampled to this many rows to learn from.
    synthetic_max_rows: int = Field(100_000, ge=10)
    synthetic_max_columns: int = Field(500, ge=2)
    # Cells (rows x columns) of the synthetic table and of the source rows read.
    synthetic_max_cells: int = Field(20_000_000, ge=1000)
    synthetic_time_budget_seconds: float = Field(30.0, gt=0, le=600)
    synthetic_source_max_rows: int = Field(200_000, ge=100)
    # Customer pack: orders table analysis and the customer tables it builds.
    customers_max_rows: int = Field(500_000, ge=100)
    customers_max_customers: int = Field(200_000, ge=10)
    rate_limit_customers_analyze: int = Field(20, ge=0)
    rate_limit_customers_build: int = Field(6, ge=0)
    rate_limit_customers_window_seconds: int = Field(60, ge=1)
    # Browser-notebook "Add data" downloads, per signed-in user.
    rate_limit_notebook_sample: int = Field(20, ge=0)
    rate_limit_notebook_sample_window_seconds: int = Field(600, ge=1)
    # Scheduler leader lock (several API replicas): one holds the lease and runs the
    # scheduled jobs; ``PYCARET_SCHEDULER_LEADER_LOCK=false`` for a single replica.
    scheduler_leader_lock: bool = True
    scheduler_lease_seconds: int = Field(60, ge=5, le=3600)
    # How often the leader renews (and a standby retries); 0 = a third of the lease time.
    scheduler_lease_renew_seconds: int = Field(0, ge=0, le=1800)
    # Redis URL for the leader lease. Empty: use ``redis_url`` when runs_backend=redis, else
    # the database lease. All replicas must agree on the backend.
    leader_redis_url: str | None = None
    # DAG pipelines: steps run in the API process; caps for one run and for the sweep.
    pipedag_max_parallel: int = Field(16, ge=1, le=64)
    pipedag_stale_run_seconds: int = Field(120, ge=10)
    pipedag_log_bytes: int = Field(256 * 1024, ge=1024)
    demo_purge_grace_days: int = Field(3, ge=0)
    demo_purge_interval_minutes: int = Field(60, ge=1)
    # Quotas of a demo workspace.
    demo_max_upload_bytes: int = Field(5 * _MB, ge=1)
    demo_max_datasets: int = Field(5, ge=1)
    demo_max_runs: int = Field(10, ge=0)
    demo_max_concurrent_runs: int = Field(1, ge=1)
    # Use-case template seeded into the demo workspace.
    demo_template: str = "churn-prediction"

    # --- Academy (learning.mymlflow.com courses; pycaret_server/api/academy.py) ---
    # Learner accounts are separate from app users. Off = every academy route
    # answers 404. Sign-up / sign-in need SMTP (503 without it).
    academy_enabled: bool = True
    # Base URL of the learning site: the verify link printed on certificates
    # is built from it, never from the request.
    academy_site_url: str = "https://learning.mymlflow.com"
    # Browsers on these origins may call /api/v1/academy/* (no credentials).
    academy_cors_origins: list[str] = Field(default_factory=lambda: ["https://learning.mymlflow.com"])
    # How long an emailed 6-digit code works, and how many wrong guesses kill it.
    academy_code_ttl_minutes: int = Field(10, ge=2, le=120)
    academy_code_max_attempts: int = Field(5, ge=1, le=20)
    # Global ceiling on code mails per window (all addresses and IPs together).
    rate_limit_academy_mail_global: int = Field(300, ge=0)
    academy_session_ttl_days: int = Field(14, ge=1, le=90)
    rate_limit_academy_auth_ip: int = Field(10, ge=0)
    # Code mails per address: 3 per 15 minutes. A learner who lost two codes is
    # not locked out for an hour; guesses stay bounded by the verify limits.
    rate_limit_academy_mail_email: int = Field(3, ge=0)
    rate_limit_academy_mail_email_window_seconds: int = Field(900, ge=1)
    rate_limit_academy_verify_ip: int = Field(20, ge=0)
    rate_limit_academy_verify_email: int = Field(20, ge=0)
    rate_limit_academy_auth_window_seconds: int = Field(3600, ge=1)
    rate_limit_academy_public_ip: int = Field(60, ge=0)
    rate_limit_academy_public_window_seconds: int = Field(60, ge=1)
    rate_limit_academy_write: int = Field(600, ge=0)
    # Plain-language model report (PDF): per user, and a time bound on the holdout work.
    rate_limit_model_report: int = Field(20, ge=0)
    rate_limit_model_report_window_seconds: int = Field(600, ge=1)
    model_report_timeout_seconds: float = Field(25.0, gt=0)
    # Decision optimizer: saving a decision scores the holdout once.
    rate_limit_decision: int = Field(30, ge=0)
    rate_limit_decision_window_seconds: int = Field(600, ge=1)
    # Fairness analysis (scores the holdout once per request): per user.
    rate_limit_fairness: int = Field(20, ge=0)
    rate_limit_fairness_window_seconds: int = Field(600, ge=1)
    # Model validation reports: running the tests scores the model several times;
    # exports (PDF / JSON) read stored results only.
    rate_limit_valreport: int = Field(10, ge=0)
    rate_limit_valreport_window_seconds: int = Field(600, ge=1)
    rate_limit_valreport_export: int = Field(30, ge=0)
    rate_limit_valreport_export_window_seconds: int = Field(600, ge=1)

    # --- EU compliance pack (model card, record keeping) ---
    # Model card JSON / PDF per user; the PDF is built from stored data only.
    rate_limit_model_card: int = Field(20, ge=0)
    rate_limit_model_card_window_seconds: int = Field(600, ge=1)
    # Prediction record export per user, rows per export (hard cap) and the
    # longest retention a deployment may ask for where billing has no plan cap.
    rate_limit_record_export: int = Field(5, ge=0)
    rate_limit_record_export_window_seconds: int = Field(600, ge=1)
    record_export_max_rows: int = Field(100_000, ge=1, le=1_000_000)
    record_retention_max_days: int = Field(3650, ge=1)
    # Uplift analysis (fits several models per request): per user.
    rate_limit_uplift: int = Field(10, ge=0)
    rate_limit_uplift_window_seconds: int = Field(600, ge=1)
    # One uplift fit may take at most this long; then the caller gets a coded 408.
    uplift_fit_seconds: int = Field(120, ge=1, le=3600)
    rate_limit_academy_write_window_seconds: int = Field(3600, ge=1)

    # --- Plans, quotas and billing (Studio v2, Task 28) ---
    # Billing is on exactly when BOTH Stripe secrets are set. With billing
    # off (the self-hosted default) every workspace reports the unlimited
    # ``self_hosted`` plan and nothing is enforced. SecretStr keeps the keys
    # out of reprs and logs; they are never returned by any route.
    stripe_secret_key: SecretStr | None = None
    stripe_webhook_secret: SecretStr | None = None
    # Stripe Price ids for the paid plans (``price_...``). The webhook maps a
    # subscription's price back to a plan through these, never through a
    # client-supplied plan name.
    stripe_price_id_pro: str | None = None
    stripe_price_id_team: str | None = None
    # Display-only price labels. Placeholders: real prices live in Stripe.
    plan_price_label_pro: str = "Price set by operator"
    plan_price_label_team: str = "Price set by operator"
    # Per-plan limits, merged over ``DEFAULT_PLAN_LIMITS`` (so an override
    # may name one plan and one key). JSON env, e.g.
    # PYCARET_PLAN_LIMITS='{"free": {"max_members": 5}}'. ``null`` = unlimited.
    plan_limits: dict[str, PlanLimits] = Field(default_factory=dict, validate_default=True)
    # Evaluation mode: every workspace is one evaluation account with the
    # ``evaluation`` volume limits (all features on). ``None`` follows the old
    # rule (on when a payment provider is configured, which is how the hosted
    # app runs); ``false`` = no limits, the licensed self-hosted default.
    evaluation_mode: bool | None = None
    # Keep the retired Free / Pro / Team plans (stored plan decides the limits,
    # checkout and webhooks work). Off: stored plans are ignored, never deleted.
    legacy_plans: bool = False
    # Where evaluators read about buying a license (writing goes to ``sales_email``).
    license_url: str = "https://mymlflow.com/#pricing"
    # A queued / running trial (or tune / ensemble action) holds a
    # concurrency slot only while its row was updated within this many
    # seconds, so work stranded by a crash or restart cannot lock a
    # workspace out of training. A trial running longer than this stops
    # counting.
    plan_active_trial_max_age_seconds: int = Field(7200, ge=60)
    # Most series one forecasting run trains (one per SKU / store) on this
    # install. A hosted plan's ``max_forecast_series`` can only lower it.
    # PYCARET_FORECAST_MAX_SERIES.
    forecast_max_series: int = Field(500, ge=1, le=100_000)
    # AutoML search shape (Autopilot / Comprehensive). Autopilot screens every
    # candidate on this share of the rows (never fewer than the row floor, or
    # all rows when the data is smaller), then retrains the best
    # ``automl_autopilot_top`` on all rows; Comprehensive tunes its best
    # ``automl_comprehensive_top``. PYCARET_AUTOML_AUTOPILOT_SAMPLE,
    # PYCARET_AUTOML_AUTOPILOT_TOP, PYCARET_AUTOML_COMPREHENSIVE_TOP,
    # PYCARET_AUTOML_MIN_SAMPLE_ROWS.
    automl_autopilot_sample: float = Field(0.32, gt=0.0, le=1.0)
    automl_autopilot_top: int = Field(4, ge=1, le=20)
    automl_comprehensive_top: int = Field(5, ge=1, le=20)
    automl_min_sample_rows: int = Field(1000, ge=50, le=1_000_000)
    # Below this many rows Autopilot skips its sampled first stage and trains every
    # candidate on all rows. PYCARET_AUTOML_FULL_DATA_BELOW_ROWS (MLFLOW_ alias too).
    automl_full_data_below_rows: int = Field(10_000, ge=0, le=100_000_000)
    # A sampled class keeps at least this many rows (a class with fewer is kept whole).
    automl_min_rows_per_class: int = Field(50, ge=1, le=100_000)
    # Upper bound on a Stripe webhook body, refused with 413 before parsing.
    billing_webhook_max_body_bytes: int = Field(1024 * 1024, ge=1024)

    # --- ONVO Pay (Costa Rica) as a second payment provider ---
    # ONVO is on exactly when the secret AND publishable keys are set, both
    # carry the prefix of ``onvo_mode`` (``onvo_test_...`` / ``onvo_live_...``)
    # and at least one plan has an ONVO price id. The card is typed into
    # ONVO's own iframe (sdk.onvopay.com); the plan changes only from the
    # subscription read back from ONVO's API with the secret key.
    onvo_mode: Literal["test", "live"] = "test"
    onvo_secret_key: SecretStr | None = None
    # Public by design: it only lets ONVO's frame pay a subscription this
    # server created. Sent to the browser in the checkout answer.
    onvo_publishable_key: str | None = None
    # Shared secret ONVO sends as ``X-Webhook-Secret`` on every delivery to
    # ``/api/v1/billing/onvo/webhook``. Optional: without it the endpoint
    # refuses deliveries and the payer's return + the periodic sync apply
    # the state instead.
    onvo_webhook_secret: SecretStr | None = None
    # Recurring ONVO price ids (``cm...``) of the paid plans. The amount and
    # currency live at ONVO; ``plan_price_label_*`` is what the UI shows.
    onvo_price_id_pro: str | None = None
    onvo_price_id_team: str | None = None
    # How often the server re-reads live ONVO subscriptions (renewals,
    # failed charges, cancellations made from ONVO's dashboard).
    onvo_sync_interval_minutes: int = Field(60, ge=5)

    # --- ONNX sandbox (user-supplied ONNX files are only ever parsed / run there) ---
    # Base URL of the separate, locked-down sandbox service (compose: the
    # internal-only network). Empty = every feature that needs it is off.
    onnx_sandbox_url: str = ""
    # Shared bearer token: the same value in the sandbox's own env. The only
    # secret the sandbox holds. Never logged, never returned by the API.
    onnx_sandbox_token: SecretStr | None = None
    # Client-side HTTP timeouts, seconds (the sandbox enforces its own, smaller ones).
    onnx_sandbox_verify_timeout_seconds: float = Field(60.0, gt=0)
    onnx_sandbox_predict_timeout_seconds: float = Field(30.0, gt=0)
    # Per-user share of the sandbox (helpers in onnx_sandbox.client): calls in flight at once,
    # and how many kept models one user / workspace may have.
    onnx_sandbox_user_slots: int = Field(1, ge=1)
    # Largest file the API sends to the sandbox (a bigger agent upload is "rejected" unread).
    onnx_sandbox_max_file_bytes: int = Field(50 * 1024 * 1024, ge=1024)
    onnx_sandbox_max_models_per_user: int = Field(20, ge=1)

    @property
    def tracking_onnx_allowed(self) -> bool:
        """Whether ONNX files from code may be registered, loaded and run."""
        from pycaret_server.onnx_sandbox.routing import OFF, tracking_backend

        return tracking_backend(self) != OFF

    @field_validator("tracking_onnx_enabled", mode="before")
    @classmethod
    def _empty_switch_is_unset(cls, v: object) -> object:
        """Compose passes ``PYCARET_TRACKING_ONNX_ENABLED=`` when the operator left it blank."""
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("environment", mode="before")
    @classmethod
    def _normalize_environment(cls, v: object) -> object:
        """Fold case and strip whitespace before the ``Literal`` check runs.

        ``PYCARET_ENVIRONMENT`` is an operator-facing knob that compose files
        and ``.env`` templates set by hand, so ``PROD`` and ``" prod"`` are
        realistic typos. Matching it exactly would let either one skip
        ``_guard_production`` entirely and boot a production deploy on the
        dev JWT secret with no Fernet key — a security guard that silently
        does not fire is worse than no guard, so normalize before comparing.

        ``mode="before"`` because the field is now a ``Literal``: normalizing
        afterwards would mean ``PROD`` had to survive the membership check
        first, which it cannot. Anything outside the three known names is
        rejected by that check rather than quietly disarming the guard.
        """
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("public_base_url", "academy_site_url", mode="before")
    @classmethod
    def _validate_public_base_url(cls, v: object) -> object:
        """Require an absolute http(s) URL with no query or fragment."""
        if v is None:
            return None
        if not isinstance(v, str):
            return v
        v = v.strip()
        if not v:
            return None
        parts = urlsplit(v)
        if (
            parts.scheme not in ("http", "https")
            or not parts.netloc
            or parts.query
            or parts.fragment
        ):
            raise ValueError(
                "PYCARET_PUBLIC_BASE_URL must be an absolute http(s) URL without query or fragment"
            )
        return v.rstrip("/")

    @field_validator("notebook_origin", "notebook_server_origin", mode="before")
    @classmethod
    def _validate_notebook_origin(cls, v: object) -> object:
        """An origin only: ``scheme://host[:port]``, no path, query or wildcard."""
        if v is None or not isinstance(v, str):
            return v
        v = v.strip().rstrip("/")
        if not v:
            return None
        parts = urlsplit(v)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.path
            or parts.query
            or parts.fragment
            or parts.username
            or "*" in v
        ):
            raise ValueError(
                "PYCARET_NOTEBOOK_ORIGIN must be an origin (scheme://host[:port]) "
                "with no path, query, credentials or wildcard"
            )
        return f"{parts.scheme}://{parts.netloc}".lower()

    @field_validator("notebook_server_runtime", mode="before")
    @classmethod
    def _normalise_server_runtime(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) and v.strip() else v

    @field_validator("notebook_backend", mode="before")
    @classmethod
    def _normalise_notebook_backend(cls, v: object) -> object:
        return v.strip().lower() if isinstance(v, str) and v.strip() else v

    @field_validator("require_email_verification", mode="before")
    @classmethod
    def _blank_means_default(cls, v: object) -> object:
        # Compose passes ``${PYCARET_REQUIRE_EMAIL_VERIFICATION:-}`` through
        # as an empty string: treat it as unset (follow public sign-up).
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("plan_limits", mode="before")
    @classmethod
    def _merge_plan_limits(cls, v: object) -> object:
        """Overlay operator overrides on the default limits, key by key."""
        if v is None:
            v = {}
        if not isinstance(v, dict):
            return v
        unknown = sorted(set(v) - set(DEFAULT_PLAN_LIMITS))
        if unknown:
            raise ValueError(
                f"PYCARET_PLAN_LIMITS has unknown plans {unknown}; "
                f"valid: {sorted(DEFAULT_PLAN_LIMITS)}"
            )
        merged: dict[str, object] = {}
        for plan, defaults in DEFAULT_PLAN_LIMITS.items():
            override = v.get(plan) or {}
            if isinstance(override, PlanLimits):
                override = override.model_dump(exclude_unset=True)
            if not isinstance(override, dict):
                raise ValueError(f"PYCARET_PLAN_LIMITS[{plan!r}] must be an object")
            if plan == "evaluation":
                # ``free`` was the hosted account before evaluation accounts: an
                # operator override written for it keeps applying.
                legacy = v.get("free") or {}
                if isinstance(legacy, PlanLimits):
                    legacy = legacy.model_dump(exclude_unset=True)
                if isinstance(legacy, dict):
                    override = {**legacy, **override}
            merged[plan] = {**defaults, **override}
        return merged

    def email_verification_enabled(self) -> bool:
        """Whether new accounts must verify their address (before the email check).

        Defaults to ``allow_public_signup``: an install where only admins
        create accounts has nobody to verify.
        """
        if self.require_email_verification is not None:
            return self.require_email_verification
        return self.allow_public_signup

    @property
    def stripe_enabled(self) -> bool:
        """True when both Stripe secrets are configured."""
        return bool(
            self.stripe_secret_key
            and self.stripe_secret_key.get_secret_value().strip()
            and self.stripe_webhook_secret
            and self.stripe_webhook_secret.get_secret_value().strip()
        )

    def onvo_problems(self) -> list[str]:
        """Why ONVO is not usable; empty when it is (or when nothing is set)."""
        secret = (self.onvo_secret_key.get_secret_value() if self.onvo_secret_key else "").strip()
        public = (self.onvo_publishable_key or "").strip()
        prices = (self.onvo_price_id_pro or "").strip() or (self.onvo_price_id_team or "").strip()
        if not (secret or public):
            return []
        problems: list[str] = []
        mode = self.onvo_mode
        if not secret.startswith(f"onvo_{mode}_secret_key_"):
            problems.append(f"PYCARET_ONVO_SECRET_KEY must be an onvo_{mode}_secret_key_... key")
        if not public.startswith(f"onvo_{mode}_publishable_key_"):
            problems.append(
                f"PYCARET_ONVO_PUBLISHABLE_KEY must be an onvo_{mode}_publishable_key_... key"
            )
        if not prices:
            problems.append("set PYCARET_ONVO_PRICE_ID_PRO and/or PYCARET_ONVO_PRICE_ID_TEAM")
        return problems

    @property
    def onvo_enabled(self) -> bool:
        """True when ONVO keys of ``onvo_mode`` and a price id are configured."""
        return bool(self.onvo_secret_key and self.onvo_publishable_key) and not (
            self.onvo_problems()
        )

    @property
    def billing_enabled(self) -> bool:
        """True when the hosted evaluation limits apply (see ``evaluation_mode``)."""
        if self.dataprep_child_billing is not None:
            return self.dataprep_child_billing
        if self.evaluation_mode is not None:
            return self.evaluation_mode
        return self.stripe_enabled or self.onvo_enabled

    @property
    def checkout_enabled(self) -> bool:
        """True when a payment provider is configured AND legacy plans are on.

        The product is sold as a license, so hosted accounts do not buy plans:
        checkout stays off unless an operator turns ``legacy_plans`` on.
        """
        return self.legacy_plans and (self.stripe_enabled or self.onvo_enabled)

    @model_validator(mode="after")
    def _guard_production(self) -> Settings:
        """Refuse to boot a prod deploy on dev-grade secrets.

        Both failures are silent in production otherwise: the default JWT
        secret is in the published source, and an unset Fernet key makes
        the server mint an ephemeral one per process — so every encrypted
        credential in the DB becomes unreadable on the next restart, and
        two processes sharing a database disagree about what they can read.
        """
        if self.environment != "prod":
            return self
        problems: list[str] = []
        secret = (self.jwt_secret or "").strip()
        if is_placeholder_jwt_secret(secret):
            # Empty is checked separately from the dev default because it is
            # the *worse* failure: an unset PYCARET_JWT_SECRET used to
            # construct cleanly and the server then signed every token with
            # an empty HMAC key, which anyone can forge against.
            problems.append(
                "PYCARET_JWT_SECRET is unset, a shipped default or a placeholder; generate one with "
                '`python -c "import secrets; print(secrets.token_hex(32))"`'
            )
        elif len(secret) < _MIN_JWT_SECRET_LENGTH:
            problems.append(
                f"PYCARET_JWT_SECRET is only {len(secret)} characters; "
                f"HS256 needs at least {_MIN_JWT_SECRET_LENGTH} — generate one with "
                '`python -c "import secrets; print(secrets.token_hex(32))"`'
            )
        if not self.secrets_key:
            problems.append(
                "PYCARET_SECRETS_KEY is unset; generate one with "
                '`python -c "from cryptography.fernet import Fernet; '
                'print(Fernet.generate_key().decode())"`'
            )
        if self.smtp_host and not self.public_base_url:
            problems.append(
                "PYCARET_PUBLIC_BASE_URL is unset while PYCARET_SMTP_HOST is set; "
                "reset links need the web app's public URL (e.g. https://studio.example.com)"
            )

        if self.email_verification_enabled() and not (self.smtp_host and self.public_base_url):
            problems.append(
                "email verification is on (PYCARET_REQUIRE_EMAIL_VERIFICATION, which defaults "
                "to PYCARET_ALLOW_PUBLIC_SIGNUP) but email is not configured; set "
                "PYCARET_SMTP_HOST and PYCARET_PUBLIC_BASE_URL, or set "
                "PYCARET_REQUIRE_EMAIL_VERIFICATION=false"
            )

        def _set(v: SecretStr | None) -> bool:
            return bool(v and v.get_secret_value().strip())

        if _set(self.stripe_secret_key) != _set(self.stripe_webhook_secret):
            # Half-configured billing silently stays off (unlimited plans).
            problems.append(
                "PYCARET_STRIPE_SECRET_KEY and PYCARET_STRIPE_WEBHOOK_SECRET must be set together"
            )
        if self.allow_public_signup and self.notebook_backend.strip().lower() not in (
            "local",
            "lite",
        ):
            # A docker notebook is a shell on the host: never for self-registered
            # users. ``lite`` runs in the visitor's own browser, so it is fine.
            problems.append(
                "PYCARET_NOTEBOOK_BACKEND must be 'local' or 'lite' while "
                "PYCARET_ALLOW_PUBLIC_SIGNUP is on"
            )
        if self.notebook_backend.strip().lower() == "lite":
            if not self.notebook_origin:
                problems.append("PYCARET_NOTEBOOK_ORIGIN is required when NOTEBOOK_BACKEND=lite")
            elif not self.notebook_origin.startswith("https://"):
                problems.append("PYCARET_NOTEBOOK_ORIGIN must be https in production")
        if self.notebook_servers_enabled:
            runtime = self.notebook_server_runtime.strip().lower()
            if runtime not in ("agent", "kubernetes"):
                problems.append(
                    "PYCARET_NOTEBOOK_SERVER_RUNTIME must be 'agent' or 'kubernetes' when "
                    "PYCARET_NOTEBOOK_SERVERS_ENABLED is on (notebooks never run on the API host)"
                )
            if not self.notebook_server_origin:
                problems.append(
                    "PYCARET_NOTEBOOK_SERVER_ORIGIN is required when notebook servers are enabled"
                )
            elif not self.notebook_server_origin.startswith("https://"):
                problems.append("PYCARET_NOTEBOOK_SERVER_ORIGIN must be https in production")
        # Half-configured ONVO would silently leave payments off.
        problems.extend(self.onvo_problems())
        if problems:
            raise ValueError("PYCARET_ENVIRONMENT=prod requires: " + "; ".join(problems))
        return self


def warn_on_weak_secrets(settings: Settings) -> None:
    """Log a startup warning when the JWT secret is a known placeholder.

    Prod refuses to boot on one (``_guard_production``); dev and staging
    still start, but an install reachable from a network with a public
    secret is a full takeover, so say so loudly every boot (AU-2).
    """
    if settings.environment != "prod" and is_placeholder_jwt_secret(settings.jwt_secret):
        import logging

        logging.getLogger("pycaret_server.config").warning(
            "PYCARET_JWT_SECRET is a public placeholder: anyone can forge login tokens for "
            "this server. Set a random one before exposing it to a network "
            '(python -c "import secrets; print(secrets.token_hex(32))").'
        )


# Settings read straight from the environment by modules that do not go through
# ``Settings`` (kit generator, exports, egress guard, ...). Aliased as well.
_EXTRA_ALIAS_NAMES = frozenset(
    {
        "ALLOW_PRIVATE_EGRESS",
        "BATCH_MAX_COLUMNS",
        "BATCH_MAX_ROWS",
        "BIGQUERY_ADC_PROJECTS",
        "BIGQUERY_ALLOW_ADC",
        "EGRESS_ALLOWED_HOSTS",
        "HTTP_CONNECTOR_METHODS",
        "KIT_DIR",
        "MCP_ENABLED",
        "MONITOR_KEY",
        "MONITOR_URL",
        "NOTEBOOK_BACKEND",
        "NOTEBOOK_IMAGE",
        "PLAN_LIMITS",
        "PROJECT_DEFAULT_ROLE",
        "PUBLIC_URL",
        "REQUIRE_EMAIL_VERIFICATION",
        "RESTORE_MAX_BYTES",
        "RESTORE_MAX_DATABASE_BYTES",
        "RESTORE_MAX_MEMBERS",
        "SALES_EMAIL",
        "SAMPLE_DATASETS_DIR",
        "SMTP_FROM_NAME",
        "STORAGE_PUBLIC_ENDPOINT_URL",
        "UPLOAD_MAX_CELLS",
        "UPLOAD_MAX_COLUMNS",
        "UPLOAD_MAX_DECOMPRESSED_BYTES",
        "UPLOAD_MAX_ROWS",
        "UPLOAD_MAX_ZIP_ENTRIES",
        "WORKER_QUEUES",
    }
)


def known_setting_names() -> frozenset[str]:
    """Upper-case setting names (no prefix) that ``MLFLOW_<NAME>`` may alias."""
    return frozenset(f.upper() for f in Settings.model_fields) | _EXTRA_ALIAS_NAMES


def apply_env_aliases(environ: MutableMapping[str, str] | None = None) -> list[str]:
    """Let every setting be given as ``MLFLOW_<NAME>`` as well as ``PYCARET_<NAME>``.

    Copies ``MLFLOW_<NAME>`` onto ``PYCARET_<NAME>`` for each known setting name;
    when both are set the ``MLFLOW_`` one wins. Unknown ``MLFLOW_*`` variables
    are left alone (the installer keeps its own, e.g. ``MLFLOW_DOMAIN``).
    Idempotent. Called once on import of this module, so the API, the worker and
    the CLI all see it, and again from :func:`get_settings`. Returns the
    aliased names (logged at debug only).
    """
    env = os.environ if environ is None else environ
    known = known_setting_names()
    applied: list[str] = []
    for key in [k for k in env if k.startswith(_ALIAS_PREFIX)]:
        name = key[len(_ALIAS_PREFIX) :]
        if name in known and env[key] != "":
            if env.get(f"PYCARET_{name}") != env[key]:
                env[f"PYCARET_{name}"] = env[key]
                applied.append(name)
    if applied:
        import logging

        logging.getLogger("pycaret_server.config").debug(
            "MLFLOW_ aliases applied for: %s", ", ".join(sorted(applied))
        )
    return applied


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide Settings singleton."""
    apply_env_aliases()
    return Settings()


apply_env_aliases()
