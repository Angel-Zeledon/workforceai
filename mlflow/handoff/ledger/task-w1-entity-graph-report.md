# Report: W1 entity-graph (branch feat/w1-entity-graph, base ac1c737b1)

## What shipped
- `services/api/pycaret_server/entities/`: `registry.py` (40+ kinds: model, name columns, workspace/project scope, page URL, permission; optional kinds resolve lazily), `links.py` (`link`, `unlink`, `links_of`, `workspace_of`), `scope.py`, `graph.py` (derived edges, names, pages, visibility masking), `search.py`, `limits.py`, `models.py` (indexes on `lineage`).
- `dataval/lineage.py`: `KINDS` from the registry, node attrs merge, `build()` calls `entities.graph.extend/finish`, `impact()` adds dashboards, reports, agents, queries, notebooks, workflows, features.
- `api/search.py` (tag `entity-graph`): `GET /workspaces/{ws}/search`, `/entities/kinds`, `/entities/{kind}/{id}`, `/entities/{kind}/{id}/lineage`, `POST|DELETE /workspaces/{ws}/lineage/links`. `/lineage/graph` and `/lineage/impact` now mask names in projects the caller cannot read.
- Cap `max_manual_links` (evaluation 500): `PlanLimits`, `PlanLimitsRead`, `UsageItem(manual_links)`, UsagePlan row. Search rate limit `PYCARET_RATE_LIMIT_SEARCH` (120 per 60 s).
- Migration `b5fb209db1e8` (down `b3d5f7a9c1e2`): lineage composite indexes; Postgres `pg_trgm` + GIN trigram indexes (skipped if the role cannot create the extension). No new tables.
- Web: `api/entities.ts`, `components/lineage/{LineageExplorer,LineageGraph,LineageSidePanel,LineageToggle,EntityPicker}.tsx`, `hooks/useEntitySearch.ts`, palette entity groups + recents, `pages/Lineage.tsx` now renders the explorer (+ column lineage). Mounted via `LineageToggle` on RegisteredModelDetail and OrchestrationDetail.
- i18n: namespace `entities` and `help/entities.json` (en+es), 6 error codes, usage label. Docs `guides/data/lineage-and-search` (en+es, stamped, in nav).
- Separate commit: `authz.TAG_RULES["workspace-ownership"] = "workspace.read"` (unclassified on the base; coordinator approved; integrator may dedupe).

## Seams (not on base)
`dashboard`, `query`, `report`, `pivot`, `agent`, `agent_version` resolve models by path (`pycaret_server.db:Dashboard|SavedQuery|ReportSchedule`, `pivot.models:SavedPivot`, `agent_runtime.models:AgentRtAgent|AgentRtVersion`) and are skipped when absent. Their page URLs are guesses (`/dashboards/{id}`, `/queries?query=`, `/reports?schedule=`, `/pivot?pivot=`, `/agents/{id}`) and the side panel's "open graph" link is `/workspaces/{ws}/models?tab=lineage&node=kind:id`: nav-personas / the integrator must keep them. Other packages should call `entities.link(...)` (tools of agents on deployments, dashboards on queries and reports are derived defensively from their JSON specs where the shape is known).

## Not done / for the integrator
- `LineageToggle` not mounted on DeploymentDetail / RunDetail (owned by api-only-ui); one line each.
- Search is by name, description and id prefix; not by column name.
- Dependencies: none added (pg_trgm is a Postgres extension).
- Postgres path of search (FTS, similarity) is untested: tests use SQLite.

## Matrix rows
- DE-18 (lineage): stays REAL, now covers every kind (the "stops at ML assets" note is closed).
- DE-17 / DA-26 (catalog search, "which table has X"): improved (global search by name/description across all kinds) but still PARTIAL: no column-name search, tags, owners, certification (that is `catalog`, wave 2).
- Unity gaps U§1 and U§3 (lineage chain, global search): closed by this package.

## Test runs (Docker rig)
- Python `w1-entity-graph-1/3/4`: `test_entity_graph.py` (all pass), `test_dataval.py` pass, `test_authz_routes.py` passes except 3 base failures (`test_reads_need_read_permissions`, two annotator cases). `test_installation_mfa_required` failed only in a multi-file run (route-permission cache keyed by `id(route)`) and passes alone. Baseline run on `ac1c737b1` (`w1-entity-graph-base`): the same 23 failures in test_error_codes / test_govern2 / test_feature_platform / authz (plus `test_every_route_is_classified`, fixed here): all inherited.
- Web: `tsc` clean; eslint 2 errors in files not touched (`ArtifactBrowser.tsx` unknown jsx-a11y rule, a duplicate `annotator` key). Full vitest `w1-entity-graph-6`: 18 failures; baseline run (`w1-entity-graph-base-web`) shows routeCoverage (dashboards collision), RegistryGovernance x2, models.i18n and deploy.i18n are inherited; the rest (ComputePools, NotebookServers, NewTrainingJob, WorkspaceMembers.customRoles, TrainingEnvironments, FeaturePlatformPanels, Dashboards, es/errors and es/boards mirror) are in files this package does not touch. Mine: `automation.i18n` lineage case (rewritten, see label `w1-entity-graph-8`).
