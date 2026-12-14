# WAVE11-FEATSTORE: report

Branch `feat/studio-v2-featstore` (worktree `.worktrees/sv2-featstore`), from int20 `dc771df7`.
Commits:
- `7ffa6e0a`: backend, client, MCP and error strings
- `e8a44744`: web and docs
- `732b7d6f`: controller follow-ups (schedule kind label, stored error params, sidebar entry, `docs/revamp` revert)

The worktree is clean.

Not pushed. Design note: `design-featstore.md` (this folder).

## Status: no tests have been run

The owner decided "haz las pruebas al final" (run the tests at the end). Following the controller's order, I submitted **no VPS run**: neither featstore-py1 nor featstore-ci1. Nothing ran locally either: no pytest, tsc, vitest or npm.

The tests below are **written but never executed**. They run at the end, on the integrated branch. Expect a first round of fixes there. I could not type-check or lint the web code, so typing and lint issues are possible.

Static checks done:
- `ast.parse` passes on the 30 changed `.py` files.
- `json.load` passes on every locale file.
- No control characters in changed files or Python string literals.
- HelpTip bodies are at most 320 characters.
- No `_many` keys.
- Every `featureStore.*` key and `data.*` help id used in the web code exists in both en and es.
- No new "pycaret" or "SDK" mention in UI or docs text.

## What was built

### Data model
Migration `a9f4c2e6b8d1`, chained after `f1a3c5e7b9d2` (single head). It adds five tables, is reversible, and uses only portable types:
- `feature_views`, versioned with unique (workspace, name, version) and an `is_latest` flag;
- `feature_online_rows`, unique (view, entity_key);
- `feature_materializations`;
- `feature_training_sets`;
- `deployment_feature_lookups`.

### Definitions
- Entity keys (1 to 5), optional event-time column, typed features (`int`, `float`, `string`, `bool` and `timestamp`, inferred when not given).
- Description, owner (must be a workspace member), tags, lookback (TTL) and project scope.
- Changing the dataset, keys, time column or feature list creates a new version. The old version stays readable, and the schedule moves to the new version.
- Metadata changes edit the view in place.
- Only the latest version can be changed (`featstore_not_latest`).

### Offline joins (`featstore/offline.py`)
- Uses pandas `merge_asof` per entity key: backward direction, a value at exactly the label's time counts, and the lookback is the tolerance.
- Static views (no time column) are joined by key, keeping the last row.
- Keys are canonicalised, so `7`, `7.0` and `"7"` match.
- Clashing feature names become `<view>__<feature>`.
- Labels without a time column are joined as of now.
- The preview shows the first 20 rows and, for each view, how many rows matched.
- A build saves a `csv_upload` dataset (dataset count, shape and upload limits apply) and records lineage edges.

### Online store (`featstore/online.py`)
- A table in the app database. I did not use Redis: it is only an optional extra, and this keeps self-hosted installs at one database.
- A refresh reads the source, keeps the newest row per entity, checks the online-row cap first, and replaces the view's rows in one transaction.
- A failed refresh keeps the old values and records an error code.
- Reads return `found`, `missing`, `expired` (older than the lookback) or `no_key`, in chunks of 500, with at most 1000 entities per call.

### Schedules
- Stored as `ScheduledJob` rows of kind `feature_materialize`; the handler is `run_feature_materialize` in `scheduler.py`.
- They are managed only through the feature-store API (create, patch, archive), not the generic schedules API.
- Freshness states:
  - `fresh`;
  - `stale`: more than twice the interval has passed, or 24 hours when there is no schedule;
  - `never`;
  - `off`.

### Statistics and drift
- After each refresh, every feature gets the null share, the distinct count, and either min/max/mean/std/quantiles or top values.
- The first refresh is the baseline: a sample of up to 1000 values per feature.
- Later refreshes are scored with `drift_monitor._score_features` (PSI). A feature is drifted at 0.2 or more.
- The baseline can be reset with PATCH `reset_baseline`.

### Deployment lookups
`PUT /deployments/{id}/feature-lookups` sets, per view, the features to read and a key map (entity key to request field). Features are filled from the online store by entity key in three places:
- REST predict, in `_execute_prediction`, before the prediction limit is checked;
- batch files (`batch_predictions.py`);
- scheduled predictions (`pred_schedules/runner.py`).

Values the caller sends always win. The predict response gains `feature_lookup` (found, missing, views) only when lookups exist, so other responses are unchanged. A view that a deployment reads cannot be deleted (`featstore_view_in_use`).

### Lineage
For a view, lineage lists:
- training sets built from it, and their datasets;
- experiments and pipeline specs on those datasets, and their runs;
- models (pipelines with `origin_run_id`);
- deployments, marked as trained on it and/or reading it online.

Experiments and specs in projects the caller cannot see are filtered out.

### Access
- Workspace viewers read; editors and above write.
- A view created in a project is visible only with access to that project, and writes need the project editor role.
- Outsiders get 404; read-only roles get 403 `featstore_write_forbidden`.
- Demo accounts are read-only (RESTRICTED_ROUTES).
- API-key scope overrides: `POST /feature-views/{id}/online` accepts `read` or `predict`, and the training-set preview accepts `read`.
- Rate limits: `featstore-build` (10 per minute, covers preview, build and refresh) and `featstore-online` (600 per minute).

### Evaluation caps
No feature is gated by plan; only volumes are limited.

| Plan | `max_feature_views` | `max_online_feature_rows` |
|---|---|---|
| Evaluation / free | 10 | 100,000 |
| Pro | 100 | 2,000,000 |
| Team | 1,000 | 20,000,000 |

- Errors are 402 `feature_view_limit_reached` (params `used`, `cap`) and 402 `online_feature_rows_limit_reached` (params `rows`, `used`, `cap`). A view's own current rows do not count against a refresh of that view.
- Both counters appear on Usage & limits (`UsageItem` keys `feature_views` and `online_feature_rows`).
- Install-wide limits: 200 features and 5 keys per view, 20 views per training set, 1000 entities per online read.

### REST
- Router `api/feature_store.py`, with tag `feature-store` registered in `openapi.py` with a description. Every route has a summary.
- Error codes have en+es strings: 25 `featstore_*` codes plus the 2 limit codes.

### Client library (`packages/sdk-python`)
`client.feature_store` offers:
- `create_feature_view`, `list_feature_views`, `get_feature_view`, `find_feature_view`, `update_feature_view`;
- `materialize`, `stats`, `lineage`;
- `get_online_features`, which returns `OnlineFeatures` with `.to_rows()`;
- `build_training_set`, which returns a `TrainingSet`, or a preview with `preview=True`;
- `set_feature_lookups` and `get_feature_lookups`.

The models `FeatureView`, `TrainingSet` and `OnlineFeatures` are exported.

### MCP
Read-only tools, scope `read`:
- `list_feature_views`
- `get_feature_view`, which includes stats, drift and "used by"
- `get_online_features`, up to 100 entities

The tool tables in the README and in `mcp/server.mdx` (en+es) are updated.

### Web
- **Feature store page** at `/workspaces/:wsId/feature-store`, with a route entry, page title and crumb (section `data`). It is reached from a button in the datasets list header; there is no sidebar item. It has:
  - catalogue search and a "show archived" option;
  - a detail panel with tabs for features (stats and PSI), freshness (state, schedule picker, refresh history), versions, "Used by", and an online try-out;
  - actions to refresh, archive or restore, and delete;
  - a training sets list.
- **New feature view dialog**: dataset, suggested key and time column from the profile, feature checklist, lookback, tags, online toggle and schedule.
- **Training set dialog**: label table, views, key mapping, label time column, preview table, build.
- **Deployment overview**: a "Feature lookups" card (add or remove views, request field per key). It is hidden for readers when the deployment has no lookups.
- **Pipeline builder**: "Or build one from the feature store" in the new-pipeline dialog builds a training set and selects it.
- **Usage page**: two new meters with help.
- Strings and HelpTips are in en and es (10 help entries in `help/data.json`, 2 in `help/workspace.json`). Light and dark classes are used throughout, and layouts wrap at 375 px.

### Docs
- New page `guides/data/feature-store.mdx` in en and es, added to `DOCS_NAV` after customers.
- The two limit codes are added to `api/errors-and-rate-limits.mdx`.
- The release-notes edit to `docs/revamp/` was **reverted** (archive, per CLAUDE.md). The text is below, under "Release-note text".

## Tests written (not run)

**`services/api/tests/test_feature_store.py`**:
- Unit tests:
  - point-in-time join: no future values, exact time counts, a lookback drops stale values, unknown and early keys stay empty;
  - static view with name clashes;
  - canonical entity keys.
- API tests:
  - create, search (by feature description and tag), materialize, freshness and stats;
  - online lookup with found, missing and no_key;
  - lookback expiry;
  - versioning (metadata change keeps the version, a feature change makes v2, the old version is not latest and refuses edits);
  - drift after the source data shifts;
  - training set preview, build, the dataset it saves, and lineage;
  - deployment lookups (viewer gets 403, editor succeeds), predict with only the key, `enrich_frame` for batch (caller value wins), lineage `online_lookup`, delete refused while in use;
  - roles and project scope;
  - refusals (bad keys, key used as a feature, name, TTL, schedule, name taken, offline-only view);
  - scheduler handler and archiving (removes the job and the online rows);
  - evaluation caps with a monkeypatched `plans._workspace_limits`.

**Other test files**:
- `packages/sdk-python/tests/test_feature_store.py` (respx).
- `packages/mcp-server/tests/test_tools.py`: the READ_ONLY set is updated and `test_feature_store_read_tools` is added.
- `apps/web/src/pages/FeatureStore.test.tsx`: list, detail with drift, online try-out, empty state for readers, refresh. Mocks of `featureStoreApi` are added to `pages/tabs.test.tsx` and `pages/deploy.i18n.test.tsx`, because DeploymentDetail now renders the lookups card.

**Most likely to need a fix on the first run**:
- `test_evaluation_caps` expects the failed refresh to leave an `error` materialization row with that code.
- Exact numbers in the drift test (PSI after a shift ×10 + 500).
- In the web test, text queries may match more than once.

## Dependencies
None added (Python or npm). The code uses pandas, SQLAlchemy, APScheduler and lucide-react, which are already in the project.

## Decisions
1. The online store is an app-database table, not Redis. It is one less service for self-hosted installs, and Postgres serves 1000-key lookups with the unique index. A Redis backend could be added behind `online.fetch` later.
2. Feature-view schedules are not offered on the generic Schedules page. `feature_materialize` is not in `_VALID_KINDS` of `api/schedules.py`, so you cannot create orphan jobs there. Existing jobs show as "Other task" on that page, because `ScheduleKind` and its `satisfies Record` maps were left alone.
3. The demo is read-only for the feature store.
4. Training sets are saved as ordinary `csv_upload` datasets (source format `feature_store`), so experiments, the pipeline builder and dataset limits work unchanged.
5. Drift reuses the deployment monitor's scoring and threshold, so the two screens agree.

## Not built (stated in the design note)
- Streaming ingestion.
- On-demand or request-time transformations.
- A Redis online backend.
- Point-in-time joins inside the SQL warehouse: sources are read through `read_source_frame`, in memory and bounded by the dataset limits.

## Controller follow-ups (all done, commit `732b7d6f`)
1. **Schedules kind label.**
   - `ScheduleKind` gains `feature_materialize`. The label is "Refresh feature values" / "Actualizar valores de variables", and the target label is "Feature view".
   - `useScheduleTargets` names the view (`customer_stats v2`) through `featureStoreApi.list(ws, {include_archived: true})`.
   - The form still does not offer the kind.
   - Test: `automation.behaviour.test.tsx` "labels a scheduled feature refresh and names its feature view".
2. **Error params.**
   - New JSON columns `feature_views.last_error_params` and `feature_materializations.error_params`. They were added to my own migration `a9f4c2e6b8d1`, which is not merged yet, so no new revision was needed.
   - `_failed` stores `ApiError.params`, and both are serialised (`freshness.last_error_params`, run `error_params`).
   - UI helper `refreshErrorSentence` (in `featstoreUi.ts`) returns null if any placeholder in the template lacks a stored value. Its output is also re-checked for `{{`. The UI then shows only the generic line.
   - Tests:
     - `featstoreUi.test.ts`;
     - FeatureStore page test "fills a failed refresh's values ... never shows placeholders";
     - API assertions in `test_evaluation_caps`.
3. **Sidebar.**
   - `NavItemDef.children` (`NavSubItemDef`, label `nav:subItems.*`). The Data item lists "Feature store".
   - In the shell it is indented in the expanded sidebar, an icon in the rail, and in "More" on mobile.
   - On the feature-store page only the sub-item is `aria-current="page"`; Data stays highlighted.
   - Test: `Layout.a11y.test.tsx`.
4. **`docs/revamp/release_notes_pycaret4.md`** is restored to `dc771df7`.

## DONE
- Design note, data model and migration (single head after `f1a3c5e7b9d2`).
- Feature views with versions, point-in-time training sets, online store, schedules, freshness, stats and drift, lineage.
- Deployment lookups (REST, batch, scheduled).
- Roles and project scope, demo read-only, API-key scopes, rate limits.
- Evaluation caps and usage meters.
- OpenAPI tag, error strings (en+es).
- Client namespace, 3 MCP read tools.
- Web: page, dialogs, lookups card, pipeline-builder option, Schedules label, sidebar entry.
- Docs (en+es) and the errors-page limit codes.
- Tests written: backend, client, MCP, web.
- Static checks:
  - `ast.parse` on all changed `.py` files;
  - `json.load` on all locale files;
  - no control characters;
  - help bodies at most 320 characters;
  - no `_many` keys;
  - every used i18n key exists in en and es.

## NOT DONE
- **No test has been run** (pytest, vitest, tsc, eslint, site build): owner decision, tests run on the integrated branch. Expect first-run fixes; the likely spots are listed above.
- No VPS run was submitted.
- Generic Schedules-page actions (edit interval, run now, delete) on a `feature_materialize` row still go through the generic schedules API. Deleting there leaves the view without a schedule (handled: `schedule_of` returns None), but the view's schedule picker is the intended place.
- Not built, by design: streaming ingestion, on-demand transforms, a Redis online backend, in-warehouse joins.

## Release-note text (for whoever owns `docs/revamp/`)

- `ADDED` — **Feature store (WAVE11-FEATSTORE).** Feature views over existing data sources (entity keys, optional event-time column, typed features, description, owner, tags, lookback; definition changes make a new version, older versions stay readable), point-in-time training sets (`merge_asof` backward per key, exact time counts, lookback as tolerance, static views joined by key; saved as a `csv_upload` dataset usable by experiments and the pipeline builder), materialization to an online store in the app database (`feature_online_rows`, newest row per entity, replaced in one transaction, cap checked first) by hand or on a schedule (`ScheduledJob` kind `feature_materialize`, managed only through the feature-store API), freshness (`fresh` / `stale` / `never` / `off`), per-feature statistics and drift against the first refresh (reuses `drift_monitor._score_features`, PSI >= 0.2), lineage (training sets, datasets, experiments, pipeline specs, runs, models, deployments; hidden projects filtered), and deployment feature lookups: REST predict, batch files and scheduled predictions fill missing features from the online store by entity key (caller values win; response `feature_lookup`). Router `api/feature_store.py` (tag `feature-store`), package `pycaret_server/featstore/`, migration `a9f4c2e6b8d1` (five tables, after `f1a3c5e7b9d2`). Roles as projects (workspace viewers read, editors write, project views scoped to project members, outsiders 404); demo read-only; API-key scopes (`online` and training-set preview accept `read`); rate limits `featstore-build` and `featstore-online`. Evaluation caps `PlanLimits.max_feature_views` (10) and `max_online_feature_rows` (100,000), shown on Usage & limits (402 `feature_view_limit_reached`, `online_feature_rows_limit_reached`). Client `client.feature_store` (create / get / find / list / update view, materialize, stats, lineage, online features, training sets, lookups); MCP read tools `list_feature_views`, `get_feature_view`, `get_online_features`. Web: Feature store page (catalogue search, detail with features, stats and drift, freshness and schedule, versions, used by, online try-out, new view and training-set dialogs), Feature lookups card on deployments, "build from the feature store" in the new-pipeline dialog, en+es strings, errors and help. Docs `guides/data/feature-store` en+es. No new dependency. Tests: `services/api/tests/test_feature_store.py`, `packages/sdk-python/tests/test_feature_store.py`, MCP `test_feature_store_read_tools`, web `pages/FeatureStore.test.tsx` (written, not yet run: tests run on the integrated branch).
