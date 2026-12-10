# WAVE13-INTEGRATIONS report

Branch `feat/studio-v2-integrations` (from int20 dc771df7), worktree `.worktrees/sv2-integrations`.
Design note: `design-integrations.md` (same folder). Tests are written but NOT run (brief rule);
only static checks were done (ast.parse of every changed .py, json.load of changed JSON, no control
characters in the diff).

## What was built

1. **Object storage** (`s3` incl. MinIO/R2/Wasabi, `gcs`, `azure_blob`): one `ObjectBackend` abstraction
   (`datasources/object_backends.py`) behind `ObjectStorageDriver` (`object_driver.py`). Browse with
   cursor paging, read CSV/Parquet/JSON/JSONL/Excel/Delta as a file or partitioned folder (hive),
   ranged parquet previews, byte cap per evaluation account, opt-in writes (`allow_write`, `write_prefix`).
   Credentials: access keys, role ARN, service-account JSON, SAS/account key/managed identity; ambient
   (server) credentials only if the operator enables `object_allow_ambient_credentials` (+ scopes).
   Egress allow-list applied per vendor host (`security/egress.py`). Coded errors with en+es.
2. **Databricks**: `DatabricksDriver` (SQL warehouse, Unity Catalog browse by catalog/schema, read-only
   SELECT through `sql_guard` dialect `databricks`); Delta read via `deltalake` in the object driver.
3. **Hugging Face**: `interop/huggingface.py` and endpoints for preview (license class, gating), dataset
   import (streamed, row cap, image/audio columns dropped, no remote code), model import (safe file
   types only, never pickle), push (private by default, generated model card, refused when the imported
   license is not permissive). License confirmation required for anything not plainly permissive.
4. **Trackers**: `interop/runs.py` (neutral `ExternalRun`/`RunSource` interface, idempotent import via
   tag, thinning, caps through the tracking service), `wandb_source.py`, `run_export.py` (W&B, Comet).
   TRACKSRV coordination is only through the `RunSource` interface.
5. **Snowflake/BigQuery hardening**: key-pair auth (PEM or JSON+passphrase, DER to the connector),
   batched Arrow reads that stop at the row cap, BigQuery paged reads, shared `type_mapping.normalise_frame`.
6. **Cross-cutting**: router `api/integrations_hub.py` (tag `integrations`, registered in `openapi.py`
   and `app.py`), browse and export endpoints, `connections.py` changes (object kinds as SQL sources,
   token-only kinds refused as data sources, `_byte_cap` stamping, evaluation connection limit,
   queries rejected on object kinds), test button for every kind, web connection form schemas,
   testError strings, errors.json en+es (36 new codes), docs en+es
   (`guides/data/cloud-integrations`, nav), SDK `client.integrations`, MCP `list_connections` and
   `browse_connection`, release-notes entry.

## New dependencies (all optional extras; none added to core)

| Extra | Package | Min version | License |
|---|---|---|---|
| s3 (existing) | boto3 | 1.35 | Apache-2.0 |
| gcs | google-cloud-storage | 2.18 | Apache-2.0 |
| azure | azure-storage-blob / azure-identity | 12.23 / 1.19 | MIT |
| databricks | databricks-sql-connector / databricks-sdk | 3.5 / 0.40 | Apache-2.0 |
| delta | deltalake | 0.22 | Apache-2.0 |
| huggingface | huggingface_hub / datasets | 0.26 / 3.0 | Apache-2.0 |
| wandb | wandb | 0.18 | MIT |
| comet | comet-ml | 3.47 | MIT |
| dev/test | moto[s3] | 5.0 | Apache-2.0 |

`uv.lock` was not regenerated. No `mlflow` package dependency; no copied code, docs or UI.

## Tests (written, not run)

`services/api/tests/test_integrations_s3_moto.py` (moto S3: browse, csv, hive folder, parquet, write
opt-in/prefix, missing bucket), `test_integrations_units.py` (license classes, repo ids, safe model
files, model card, run import helpers, sql_guard databricks, type mapping),
`test_integrations_drivers.py` (Snowflake key pair and cap-stop, BigQuery paging, hub driver, W&B mapping),
MCP tool-list test updated. `tests/fixtures/wire/README.md` states fixture provenance.

## Honest limits and what is NOT done / NOT verified

- Nothing was executed: no pytest, ruff, mypy, tsc, vitest, or live calls. Expect small breakages
  on first run (e.g. existing tests asserting exact kind lists or catalogue shape, the Snowflake fake
  cursor, `register_received` keyword names used by the HF dataset import, `WorkspaceMember` helpers).
- Snowflake/BigQuery "contract" fixtures are NOT recorded wire traffic; they are synthesized from
  public response formats, and both connectors stay `experimental`. The planned BigQuery REST-shaped
  fixtures and a Snowflake connect-kwargs fake were reduced to the unit tests above.
- GCS, Azure, Databricks, HF, W&B and Comet paths have only fake-based/static coverage; none verified
  against live services. Delta needs the `delta` extra.
- Web: connection form, strings and kind lists done; NOT done: ObjectBrowser dialog, HF and W&B import
  dialogs, `allow_write`/`provider`/`format` select fields in the form (set through the API for now),
  vitest tests, `api/types.ts` and `endpoints.ts` additions for the new endpoints.
- No migration was needed (no new tables). Model imports from HF store files through the object store;
  our serving runtime does not execute `flavor=huggingface` models (DLTRAIN owns that).
- W&B artifact files and Comet history import are not implemented (names only; Comet is export only).
- Docs: one combined page per language rather than one per connector.

## Decisions for the owner

1. Operator switch for ambient cloud identity is off by default; confirm that stays the default.
2. Evaluation caps (10 cloud connections, 200 MB per import, 200k HF rows, 1 GB HF model files) are
   my choices; adjust in `config.py`.
3. Whether to accept the `experimental` label on Snowflake/BigQuery until live accounts are tested.
4. HF models imported under non-permissive licenses are stored but cannot be pushed back; confirm policy.

## Session 2026-12-09 (Mac)

Worktree `.worktrees/sv2-integrations`, branch `feat/studio-v2-integrations`, from 2abab00b. Commits: 3b3cc9293, eda560bde, ae25523a9.
Static checks only: JSON files parse, no control bytes in the diff, en/es `data.json` key sets identical, HelpTip bodies <= 320.
`npx tsc` / vitest NOT run (no `node_modules` in `apps/web`; nothing installed).

### Built
- `apps/web/src/api/integrations.ts`: typed `integrationsApi` (browse, hfPreview, hfImportDataset, hfImportModel, wandbProjects, wandbImport).
- `components/integrations/ObjectBrowserDialog.tsx`: S3/GCS/Azure bucket and Databricks catalog browser; breadcrumbs, cursor paging ("Load more"),
  pick a file, a partitioned folder or a Delta folder (or a catalog table), ranged preview, name check, create data source (snapshot).
  Entry: Add data > Connect a database, after a passing test, button "Browse files and tables" (S3, GCS, Azure, Databricks).
- `HuggingFaceImportDialog.tsx`: dataset or model preview (license + class, gating, downloads, safe-file count/size), config/split, optional token
  connection; license confirmation checkbox required for any non-permissive class; models without safe files blocked. Entry: Add data > new "Hugging Face" tab.
- `WandbImportDialog.tsx`: W&B connection, entity, project list, receiving project, run limit, report (imported/skipped/failed/truncated).
  Entry: Runs page header action "Import from Weights & Biases".
- i18n en+es: `data:integrations.*`, `addData.{tabHub,browse,hubIntro,openHub}`, `runs:workspaceRuns.importWandb`; 6 new HelpTips in `help/data.json` en+es
  (bucketPath, hfToken, hfLicense, hfGated, wandbKey, wandbCaps). Plural keys use only `_one/_other`.
- vitest: `ObjectBrowserDialog.test.tsx` (7 + catalog walk), `HuggingFaceImportDialog.test.tsx` (7), `WandbImportDialog.test.tsx` (3), helpers covered.
- Docs en+es (`guides/data/cloud-integrations.mdx`): added where each dialog lives and its button names. Still one combined page, not one per connector.
- Already present, verified by grep: SDK `client.integrations`, MCP `list_connections` / `browse_connection`, OpenAPI tag `integrations` registered in `openapi.py`.
- Ambient server credentials stay OFF by default (`object_allow_ambient_credentials=False`); not touched.

### New dependencies this session
None (frontend uses existing react-query and lucide-react icons). Backend extras unchanged from the table above (all Apache-2.0 / MIT).

### Not done / risks
- Nothing executed: expect small first-run breakages (labels/roles in tests, i18next key typing, existing AddDataDialog/WorkspaceRuns tests that mock modules).
- Form fields `allow_write`, `provider`, `format` selects in ConnectionForm still missing (set via API).
- Databricks tables register with the three-part name `catalog.schema.table`; relies on `connections.py` splitting at the first dot then the driver `_parts` handling it. Unverified; check on first run.
- HF model push and Comet/W&B export have no UI. No HF "dataset preview rows" before import (only the card).
- No Playwright/visual check of the dialogs.

### Decisions for the owner
1. Keep ambient credentials default OFF (unchanged).
2. Hugging Face entry is a tab in Add data; W&B is a Runs page action. Say if you prefer both under Settings > Connections.

### Follow-up (same session, coordinator request)
Static checks only (JSON parse, ast.parse, no control bytes); nothing run.
1. Connection form: object kinds now have `provider` (S3 only, plus `account_id` for R2), `format`, `allow_write` (Read only / Allow writing),
   `write_prefix`; defaults ('' ) are left out of the saved config. Strings en+es, 3 HelpTips, helper tests in `connectionForm.helpers.test.ts`.
2. UI: `PushToHubDialog` (model version menu "Push to Hugging Face"; disabled and warned when the version was imported under a non-permissive
   license, server refuses it too; private by default; license id required) and `ExportRunDialog` (tracked run page "..." menu, W&B or Comet).
   Backend export already existed (`/integrations/runs/{id}/export`, `/huggingface/models/push`); no backend change needed. vitest for both.
3. Docs: `cloud-integrations` is now an overview + errors; new pages `connect-buckets`, `connect-databricks`, `connect-huggingface`,
   `connect-wandb-comet`, `connect-snowflake-bigquery` in en+es, added to `lib/docs/nav.ts`.
4. Databricks three-part name: CONFIRMED BUG. `_target_config` split `cat.schema.table` at the first dot (schema=cat, table="schema.table"), and the
   driver `_parts` did not split when a schema was set, producing a single quoted identifier. Fixed: Databricks tables pass whole; `_parts` always
   splits dotted names (1-3 parts, more is refused). Tests: `test_databricks_table_names_split_into_catalog_schema_table`,
   `test_databricks_three_part_table_reaches_the_driver_whole` in `services/api/tests/test_integrations_units.py`.
No new dependencies, env vars or migrations. Still not done: HF dataset row preview before import; Comet history import.

## Branch tests (Docker) 2026-12-09

Branch runs cancelled; covered by campaign c1. No fixes made; runs integrations-py1/py2/ci1 never started (queued for a slot).
