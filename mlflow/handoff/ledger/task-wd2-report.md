# Task D2 report (docs build guides)

Branch feat/studio-v2-wd2. 10 pages written, status: complete, ~1000-1550 words each: guides/data/{add-data,connections,explore}, guides/pipelines/{pipeline-studio,templates-and-wizard}, guides/runs/{read-a-run,improve-a-model}, guides/models/registry, guides/notebooks-and-analyses, guides/ai-advisor.

Checks: no PyCaret/GitHub/open source/TODO left; every internal /docs link resolves to an existing en file; all 26 lesson slugs (frontmatter and inline) exist in apps/learn. `npm run catalogs` and builds not run (no node_modules in the worktree).

## Discrepancies and notes (code wins)
- Pipeline Studio New pipeline lists only CSV data sources (documented as limitation; W-FIX1).
- Registry deploy dialog marks api-key/public "(V2)" though API supports them (documented in a note; W-FIX2).
- Workspace roles in code are owner/admin/project_admin/ml_engineer/data_scientist/member/viewer/service_account; project roles viewer/editor/owner. Docs say "a workspace role that can write" for data/connections, "Editor in the project" for pipelines/runs.
- Use cases gallery is reached via "Start from a use case" on the workspace Projects page; Notebooks/Analyses via the project Tools menu.
- Quick train wizard always runs a compare (old run-plan selector gone); submit label "Create & run experiment".
- Connections and Secrets live in Settings > "Connections & secrets". Connection maturity: only PostgreSQL and MySQL stable; rest Experimental.
- UI strings still containing internal text (candidates for W-FIX3, not quoted): connections empty body mentions Postgres/S3 only; secrets hint mentions PYCARET_SECRETS_KEY; LLM settings hints mention PYCARET_ALLOW_PRIVATE_EGRESS and DECISIONS.md; analyze modal advisory mentions ROADMAP/RunConfig; Model library notice.
- Quick-tune dialog on a candidate is random search only; grid/Bayesian tuning is set per algorithm in Pipeline Studio before training.
- Registry UI has no delete-model button; documented as API-only.
- New registry versions start as staging and become the model's current version immediately (registry code).

## Skipped / unverified
- Screenshots: placeholders referenced (add-data-dialog, explore-overview, pipeline-studio-canvas, read-a-run-training, registry-model-detail, ai-advisor-dataset).
- Notebook kernel choices and idle timeout default (1800 s) taken from config; not exercised.
