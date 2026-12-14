# w2 catalog report (2026-12-14)

Branch `feat/w2-catalog`, worktree `.worktrees/w2-catalog`, base `feat/studio-v2-int22`, merged again at the end. Migration `7141635a6d88` (down `18ee2bef8677`, the int22 head after pred-sink).

## Built
- Backend package `services/api/pycaret_server/catalog/`: `models` (assets, columns, glossary terms, views), `columns` (column index written by a mapper event in the transaction of the dataset version, lazy backfill and rename follow), `service` (notes, certification gate, trust score, usage, facts for lists, facets), `sensitivity` (rules en+es on names and stored sample values, Luhn, advisory LLM with names and types only), `glossary` (links are ordinary entity-graph edges `glossary_term --defines--> catalog_column|data_source|metric`), `search` (entity-graph search regrouped by dataset), `detail`, `limits`, `push` (Purview). Router `api/catalog.py` (tag `catalog`).
- Reused: `DataSource.description`, `Dataset.schema_json` and sample rows, `contracts.freshness_of` and the stored contract, `dataval` suites, `entities` (registry kinds `catalog_column`, `glossary_term`, `link`, `search`, lineage graph, `LineageSidePanel`), `govern2.catalogs` (Purview), activity seam, LLM router.
- Web: page `/workspaces/:ws/catalog` (datasets with facets and search, glossary tab, dataset panel), `DatasetCatalogCard` on the dataset page, certification badge in the datasets list, nav item in Data, en+es strings, 27 help tips, coded errors en+es, usage rows.
- Docs `api/data-catalog` en+es.

## Matrix rows moved to REAL
- DE-17 data catalog (search, descriptions, tags, owner/steward, column docs, PII class, certified, glossary): REAL.
- DA-26 find "which table has X": REAL (column and glossary search, palette too).
- DA-28 and U§6 row 1 (trusted data / certified datasets): REAL for datasets; metrics get terms only. Not done: certification of metrics and models, a persistent "request access" flow.
- Not covered: Unity Catalog push of dataset tags (the connector publishes registered models only).

## Tests (Docker rig)
- Python `w2-catalog-1..4`: test_catalog (new, 20 tests), entity graph, authz routes, error codes, billing, contracts, govern2, leader lock. Two failures outside this package exist on the base: `test_error_codes` flags non-literal codes in `agent_runtime/executor.py` (agents-ship), not touched here.
- Web `w2-catalog-web-1`: tsc clean, eslint clean, 26 vitest files (357 tests) passed including the new catalog suites, nav, i18n, Layout, Datasets, usage.

## Seams and notes
- Catalog description is stored in `data_sources.description` (no duplicate field).
- Evaluation caps: `max_glossary_terms` 100, `max_catalog_llm_per_day` 20 (+ PlanLimitsRead, Usage rows).
- RBAC: tag `catalog` reads `workspace.read`, writes `data.write`; certify/deprecate also check admin/owner/steward in the handler.
