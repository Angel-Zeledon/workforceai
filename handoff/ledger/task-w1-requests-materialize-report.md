# Report: requests-materialize (persona wave 1)

Branch `feat/w1-requests-materialize`, worktree `.worktrees/w1-requests-materialize`, Alembic `e56a92c1cb12`.
Spec: `handoff/research/personas-gaps-2026-12-13/waves.md` section 4. Brief: `brief-wave1-personas.md`.

## Base and merges

Base `feat/studio-v2-int22` at 9e4ec85b9. Merged with `git merge --no-ff`, keeping both sides, in this order: `feat/studio-v2-analyst-sql`, `feat/studio-v2-analyst-pivot`, `feat/studio-v2-bi-rls` (tips at merge time: ac0caa2af, 50c442501, d68947dc6). Conflicts were all append-only blocks (routes, i18n resources, nav, help data, errors, settings, usage caps in `config.py` / `billing.py` / `types.ts` / `UsagePlan.tsx`, openapi tags, demo restrictions, db exports, release notes); resolved by keeping both sides. Re-merge the later commits of those three branches if they moved (see "Still to do").

Merge fixes needed to make the merged tree work (integration work the P0 gate would do anyway):
- `UsageItem.key` literal and the web union now list `saved_queries` (analyst-sql never added it to the web union; the sync test `test_every_readable_cap_is_in_the_web_type` needs both sides equal). `UsagePlan.tsx` maps got `saved_queries`.
- `api/pivot.py::_run` called `_prepare(ds, user, db)`; bi-rls made `viewer` a required argument, so every pivot run was a `TypeError` after the merge. It now passes `_viewer(db, user, ds)`.
- Duplicate `max_saved_queries` / `max_query_rows` fields in `PlanLimitsRead` (from the merge) removed.

## What was built

### Requests (DA to DS)
- Tables `data_requests`, `data_request_events` (own `requests/models.py`). Status flow `open -> accepted -> in_progress -> delivered`, plus `declined` (reason required), `cancelled` (requester or admin) and reopen.
- Routes (`api/requests.py`, tag `requests`): list (status / mine / priority / search, counts, usage), create, get, patch, accept, start, decline, deliver, cancel, reopen, assign, links add / remove, comments (with `@name` mentions), brief save, `POST /llm/workspaces/{ws}/requests/{id}/brief-draft`.
- Context kinds: question, query, pivot, dashboard, dataset, none. The context is verified in the workspace and a small snapshot is kept (SQL text, pivot spec).
- Accept opens a draft project (assignee owner, requester viewer), creates a materialisation recipe from the query or pivot and runs it once, writes a brief. A failing dataset never fails the acceptance (reported in `setup.materialize_error`).
- Brief: template by default (en/es); the LLM draft goes through the workspace router, is advisory, nothing is saved until a person saves it, falls back to the template when no model answers.
- Deliver needs at least one verified link or a note. Linkable kinds: run, experiment, registered_model, deployment, dashboard, project, data_source, query, pivot.
- Notifications: `activity.emit` try-import seam (`request.*` verbs, categories `request` / `mention`), no-op until inbox-activity is on the branch.
- Lineage: `entities.link` try-import seam, falls back to direct `lineage` rows (same columns, idempotent). Registers kind `data_request` in the entity registry when it exists.

### Materialise (query / pivot to dataset)
- Table `materializations` (the recipe). Routes (`api/materialize.py`, tag `materialize`): `POST /queries/saved/{id}/materialize`, `POST /pivots/{id}/materialize`, list, get, patch, delete, run, schedule (off / hourly / daily / weekly), take-over, versions.
- A run executes the source as the recipe owner, writes the next immutable `Dataset` version of one `csv_upload` data source (`dataval.versions` guards immutability), skips the write when rows and columns are identical (`unchanged`), holds a scheduled version whose columns changed in a breaking way (accept it with the existing held-version flow), prunes old files with `data_refresh.prune_snapshots`.
- Scheduling: `ScheduledJob(kind="materialize")` plus handler `run_materialize` in `scheduler.py` (leader-gated like the others, `schedule.failed` webhook on error, minimum interval from `check_schedule`).
- Row security: documented rule "runs as the owner": an editor-level role is never row-restricted, a read-only role cannot own a recipe, the run is refused with `materialize_owner_not_allowed` when the owner lost write access. The new dataset gets copies of the source dataset's `RlsPolicy` rows; the run is refused (before any file is written) with `materialize_rls_column_missing` when the result lacks a policy column.
- Pivot flattening: row dimension columns, then one column per leaf of the header (column-dimension values joined with the measure); subtotal / total rows and total columns dropped; works for pivot, segment compare, cohort and funnel results.
- Heavy work: queries are pushed down to the source (read-only guard, row cap, timeout); pivots run in the Ask-your-data slot with row / cell / time caps; both bounded by `max_materialize_rows`. Nothing unbounded in the API process.
- `queries.run_saved_query` / `execute` accept `request=None` (scheduled runs have no HTTP request to rate-limit).

### SDK
`client.requests` (`mlflow_es/requests.py`) and `client.queries` (`mlflow_es/queries.py`: list, get, run, frame (pandas imported lazily), materialize, materialize_pivot, materializations, run_materialization, schedule, versions, delete_materialization). Exported as `Requests`, `Queries`.

### Web
- Page `pages/Requests.tsx` (route `/workspaces/:wsId/requests`, nav entry under Data, `?request=<id>` deep link), components in `components/requests/` (`NewRequestDialog`, `RequestDetail`, `RequestDialogs` (accept, decline, deliver, link picker), `MaterializeButton`, `AskDataScienceButton`, `requestUi`), API client `api/requests.ts`.
- Buttons: "Ask data science" on the Ask panel (`AskDataPanel`, uses the last question), the SQL editor (saved query), Explore (saved pivot or dataset); "Keep as dataset" on a saved query and on every saved pivot. The dashboard button needs the analyst-dashboards page (not on this base): `AskDataScienceButton` takes `context={{kind: 'dashboard', id, name}}`, one line to mount.
- en + es: `requests.json` namespace, help tips (`help/data.json`, 22 entries, 320 characters at most) beside every field, 3 usage tips (`help/workspace.json`), coded errors (34 codes in `errors.json` en/es).

### Caps (evaluation accounts)
`PlanLimits` / `PlanLimitsRead` / web `PlanLimits`: `max_open_requests` 20, `max_materializations` 10, `max_materialize_rows` 50000; Usage rows `open_requests`, `materializations` (+ labels and help on the usage page). Absent means unlimited on a licensed install. No upgrade wording in any message.

### Platform integration
- RBAC (`authz.py`): tag `requests` = `analysis.write`, tag `materialize` = `data.write`; overrides: accept / start / decline / deliver / assign / links / brief = `experiment.write`, comments = `comment.write`, brief draft = `llm.use`, materialisation schedule = `schedule.manage`. Analysts can ask and comment but not triage. Test walks every new route and asserts none falls back.
- OpenAPI tags `requests`, `materialize` registered. Demo accounts cannot materialise (4 routes in `demo.py`).
- Migration `20261213_1500_e56a92c1cb12_requests_materialize.py`: `down_revision` is the tuple of the four heads present after the three merges (`b3d5f7a9c1e2`, `c4e6a8b0d2f5`, `c4e8a2d6f0b7`, `e7b3d9f1a5c8`), so it is also the merge of those heads. No server defaults (model uses Python defaults; `compare_server_default` is on).

### Docs
`apps/site/content/docs/{en,es}/guides/data/requests-to-data-science.mdx` + nav entry in `lib/docs/nav.ts`. Release notes: section "requests-materialize" in `handoff/ledger/release-notes-int21.md`.

## Matrix rows moved to REAL
- DA-27 "Ask DS for a model (request handoff)": ABSENT -> REAL (request object, send from query / pivot / Ask / dataset, triage, delivery links, notifications seam).
- DS-32 "Pull an analyst's saved query or pivot into a dataframe or dataset": PARTIAL -> REAL (`client.queries.frame` and `run`, materialise as dataset version).
- unity.md section 6 row 2 (DA question to DS model): both missing pieces built.
- DE (data-source side): a saved query or pivot is now a versioned, scheduled dataset with lineage (supports DE-8 style freshness and DA-26 catalog work later, not closed here).

Rows touched that are still not REAL, and why:
- DA-27 dashboard entry point: the "Ask data science" button on dashboards is one line once the analyst-dashboards page is on the base (component and context kind are ready).
- Notifications reaching an inbox (U section 7, DE-27): `activity.emit` seam is in place, no-op until inbox-activity lands.
- DS-25 collaboration: request comments are not the generic comments-on-everything of that row.
- Scheduling of materialisation is verified by unit tests that call the tick directly; the APScheduler firing itself was not observed.

## Dependencies
None added. No new Python or npm packages.

## Seams (code against a try-import; where it is wired)
- `pycaret_server.activity.emit` (inbox-activity): `requests/seams.py::emit`.
- `pycaret_server.entities.link` / `registry.register` (entity-graph): `requests/seams.py::link`, `register_kinds`. Fallback writes `lineage` rows.
- `pycaret_server.dashboards.models.Dashboard` (analyst-dash): `requests/service.py::_dashboard_name`; without it a dashboard context is stored unverified (name given by the caller) and a dashboard cannot be linked as a deliverable.
- `pycaret_server.bi_security.rowsec` (bi-rls, already merged here): `requests/seams.py::policies_on`.

## Shared files touched (append-only unless noted)
`app.py` (router includes), `openapi.py` (2 tags), `authz.py` (tag rules + overrides), `scheduler.py` (handler + `JOB_HANDLERS` entry), `demo.py`, `config.py` / `api/billing.py` / `api/types.ts` / `UsagePlan.tsx` (caps), `db/__init__.py` (models import), `errors.json` en/es (block of 34 codes at the end of `codes`), `help/data.json` and `help/workspace.json`, `settings.json` (usage labels), `nav.json` / `common.json` (crumb and title), `nav/routes.ts` (one route, one nav child), `App.tsx` (one lazy import, one route), `resources.ts` (namespace). Edited in place: `api/queries.py` (request optional), `api/pivot.py` (viewer fix), `pages/Queries.tsx`, `pages/Explore.tsx`, `components/AskDataPanel.tsx` (buttons).

## Tests
- `services/api/tests/test_requests_materialize.py` (26 tests): the full flow, filters and counts, permissions per role, transitions, link verification, context verification, assignee rule, caps, brief and advisory draft, failed materialisation on accept, query and pivot versions (unchanged / new version / parent link), lineage edges, name uniqueness, empty result, caps and truncation, owner rules and take-over, row-security copies and refusal, scheduled tick as owner and after the owner loses access, schedule off and delete, held version on a breaking change, pivot flattening, mentions, route classification.
- `packages/sdk-python/tests/test_requests_queries.py` (4 tests).
- Web: `pages/Requests.test.tsx` (9), `components/requests/AskDataScienceButton.test.tsx` (3), `components/requests/MaterializeButton.test.tsx` (5).
