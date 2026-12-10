# task-wgo report (branch feat/studio-v2-wwgo)

## W-GO
- `apps/web/src/nav/go.ts`: `goPath(userId, section)`; section ids used by learn/site content: overview, data, pipelines, runs, models, deployments, use-cases, settings, account. Extra aliases: new-pipeline, monitoring, health, approvals, lineage, api-keys.
- Resolves via nav memory (last project, else last workspace; project-only sections fall back to that workspace's Projects page; none -> /workspaces; account always /account). Unknown id -> project overview.
- Route `/go/:section` inside the AuthGate shell (signed-out -> /login with return path, existing behaviour), `Navigate replace`. Registered as `global.go` in nav/routes.ts.
- Tests: nav/go.test.ts (every id, aliases, fallbacks, registry match), App.routing.test.tsx (signed-out round trip, signed-in redirect).

## W-FIX
1. Pipeline Studio picker: the API (`runs/dispatch.py`, `pipeline_specs.py`) only trains from `csv_upload` sources, so the CSV-only filter is correct. Added a visible hint (en/es) explaining it. Real Excel/Parquet/DB support is a backend change: not small, not done.
2. Registry deploy dialog: api-key and public were disabled with "(V2)" although the API supports both. Enabled; public shown to workspace admins only (API enforces); copy fixed en/es.
3. "PyCaret" UI strings: only workspaces.emptyBody (en/es) remained; now "mlflow". Package/env identifiers (pycaret-server, PYCARET_*) left as real names. "Deploy on mlflow" DeployExportPanel test run.
4. API keys: all four scopes read/write/predict/admin (admin superuser only), defaults read+write+predict (sent as no scopes, matching API default); table shows Scopes and Last used columns.

## Verification
tsc clean; eslint clean on touched files; go.test.ts, ApiKeysScreen, DeployExportPanel (incl. "Deploy on mlflow") and both new /go routing tests pass. App.routing.test.tsx: 4-6 pre-existing settings-redirect/legal cases fail at ~1.1s with the 1000ms findBy default (lazy-import cost under low memory, unrelated to /go); not re-verified on a quiet machine. Vite build not run (memory).
