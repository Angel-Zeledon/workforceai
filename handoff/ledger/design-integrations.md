# Design: integrations (WAVE13-INTEGRATIONS)

Branch `feat/studio-v2-integrations` from int20 `dc771df7`. Owner goal: connect to what Azure ML / SageMaker /
Vertex / Databricks / Dataiku connect to, with our own code and permissive dependencies only.

## What exists (extended, not duplicated)

- `datasources/` driver registry (`factory.register`), `DatasourceDriver` protocol, `ProbedConnection` mixin
  (`check_connection` raises, the API classifies it), `connect_errors.py` (coded failures with safe messages),
  `sql_guard.py` (read-only SELECT lexer per dialect, row cap, timeouts), `security/egress.py` (egress guard,
  `check_host`, allow-list env, `snowflake_host`), `api/connections.py` (secrets Fernet-encrypted, connections,
  `/test`, `/tables`, `/preview`, `from-connection`, `resolve_datasource_read`), `storage/s3.py` (internal artifact
  store only), `api/data_import.py` + `register_received` (file -> CSV data source with every limit),
  `tracking/service.py` (code runs: experiments, runs, params, metrics, files), registry models, `batch_predictions.py`
  (output file in the object store), `exports/*` (joblib / onnx / bundle).
- Gaps (inventory): no S3/GCS/Azure as a data source, no Databricks, no HF / W&B; Snowflake and BigQuery never
  tested against recorded wire data, password-only Snowflake auth, whole result in memory.

## What we build

1. **Object storage sources** (`s3`, `gcs`, `azure_blob`): one `ObjectStorageDriver` over a small `ObjectBackend`
   protocol (`check`, `list`, `read(range)`, `write`). Providers for S3: AWS, MinIO, Cloudflare R2, Wasabi, other
   S3-compatible (path style + endpoint). Auth per connection: *keys* (secret JSON), *service account* (GCS key, pinned
   `token_uri` like BigQuery), *SAS / account key / service principal* (Azure), or *ambient* (IAM role / instance profile /
   managed identity, optionally `role_arn` + `external_id` via STS). Ambient credentials are the server's own identity, so
   they are off unless the operator sets `object_allow_ambient_credentials`, optionally limited by
   `object_ambient_scopes` (buckets / accounts), exactly the BigQuery ADC rule.
   Formats: CSV/TSV (+gzip), Parquet, JSON, JSONL, Excel, and Delta (via `deltalake`). A path is one file or a folder
   (recursive, partitioned: hive `k=v` segments become columns). Parquet and CSV previews use ranged reads (no full
   download). Caps: `object_max_bytes`, `object_max_files`, `object_max_preview_bytes`, plus the existing table-shape
   limits. Egress: the endpoint host is checked by `security/egress.object_store_host` (AWS / R2 / Wasabi / Google /
   Azure hosts are derived from validated parts; custom endpoints go through `check_host` and the allow-list).
   Browse: `GET .../connections/{id}/browse?path=` (prefixes + objects, cursor paging). Targets: `POST
   .../connections/{id}/export` writes a batch-prediction output or a model export to a bucket path; writing needs the
   connection's explicit `allow_write` (+ optional `write_prefix`), so a read-only connection can never be used to write.
2. **Databricks** (`databricks`): SQL warehouse through `databricks-sql-connector`; PAT or OAuth M2M (client id/secret
   JSON). Host must be a Databricks cloud domain or allow-listed; `http_path` shape validated. Same `sql_guard` rules
   (new dialect `databricks`, extra forbidden functions `http_request`, `ai_query`, `reflect`, `read_files`...), results
   fetched in Arrow batches up to the row cap. Unity Catalog browse: `SHOW CATALOGS / SCHEMAS / TABLES` through the same
   `browse` endpoint (path `catalog` / `catalog.schema`).
3. **Hugging Face Hub** (`huggingface` connection = token + test): dataset preview (card, license class, gating),
   import into a `csv_upload` data source (streamed, row cap, provenance stored), model import into the registry as an
   *external* version (safe files only: safetensors / onnx / json / md; never pickles), push of a registered model to the
   user's repo (export + generated model card, private by default). License rules: permissive licenses pass; other or
   unknown licenses and gated repos need an explicit `accept_license` / `accept_gated_terms`; non-redistributable
   imported models cannot be pushed back. Interface for DLTRAIN: imported versions carry `params.flavor="huggingface"`.
4. **Experiment trackers** (`wandb`, `comet` connections): neutral `ExternalRun` / `RunSource` interface in
   `interop/runs.py` (TRACKSRV's MLflow-protocol importer should yield the same `ExternalRun`s), `import_runs()` writes
   them with `tracking.service` (idempotent through an `imported.external_id` tag; caps respected). W&B source uses the
   public `wandb.Api` (MIT) with the egress check on `base_url`; export of our runs to W&B and Comet through small
   `RunExporter` adapters.
5. **Snowflake / BigQuery hardening**: key-pair auth for Snowflake (secret = PEM, or JSON with `private_key` +
   `passphrase`, loaded with `cryptography`, passed as DER); Arrow-batch reads with early row-cap stop; BigQuery paged
   reads (`to_dataframe_iterable`); one shared `type_mapping.normalise_frame` (Decimal, dates, times, arrays / structs
   / VARIANT, bytes, geography). Contract tests: BigQuery with the real client library over a fake HTTP session replaying
   REST-shaped fixtures; Snowflake over the shapes the connector returns. **Fixtures are written from the public
   response formats, not recorded from live accounts** (no accounts available); both drivers stay labelled
   `experimental` until someone records real traffic. Said plainly in the report and docs.

Every kind: `test` button with coded errors (new codes `bucket_not_found`, `object_not_found`, `credentials_missing`,
`ambient_credentials_disabled`, plus the existing ones), en+es UI strings, docs en+es, SDK `Integrations` resource, MCP read
tools. The catalogue (`GET /datasource-kinds`) gains `category` (`sql`, `object_store`, `hub`, `tracker`, ...) so the UI
shows hubs/trackers outside the "Add data" table list.

## Limits (no plans; evaluation caps)

`PlanLimits.max_integration_connections` (evaluation 10) and `max_integration_import_bytes` (evaluation 200 MB per
read/import). Server-wide: `object_max_bytes` 512 MB, `object_max_files` 500, `hf_import_max_rows` 200k,
`wandb_import_max_runs` 100 per call, 10k metric points per run.

## Not doing / open

- No async job for big imports yet (synchronous with caps, rate limited). Comet import, W&B artifact *download* beyond a size cap, HF model
  *serving* (DLTRAIN), Databricks Delta Sharing, Unity Catalog volumes.
- Deltalake and boto3 do their own sockets: egress is checked on the host before the call, not pinned to the IP (same as Snowflake).
- New dependencies (all optional extras): boto3 (Apache-2.0, existing), google-cloud-storage 3.x (Apache-2.0),
  azure-storage-blob 12.x (MIT), azure-identity (MIT), databricks-sql-connector 4.x (Apache-2.0), databricks-sdk
  (Apache-2.0, OAuth M2M), deltalake 1.x (Apache-2.0), huggingface_hub (Apache-2.0), datasets (Apache-2.0), wandb 0.x (MIT),
  comet-ml (MIT); tests: moto (Apache-2.0). Licenses checked on PyPI metadata 2026-12-09.
