# task-domain report (domain mlflow.es -> mymlflow.com, brand mlflow -> mymlflow)

Branch feat/studio-v2-domain, worktree sv2-domain, final commit 92c40b81 (main merged twice, up to e18f9fe0, no rename needed in the merged code beyond what is committed).

## Domain
- All mlflow.es / *.mlflow.es / @mlflow.es replaced outside docs/revamp (sales@, ops@ -> contacto@mymlflow.com; no-reply@ -> no-reply@mymlflow.com; sender still configurable). MCP `_meta` keys are now `mymlflow.com/scope|costly|requires_confirm` (code and tests).
- infra/docker/Caddyfile.mymlflow.example: literal hosts (apex, www redirect to apex, app, learning, notebooks) plus 301 redirects from each old mlflow.es host to the same path (`redir ... {uri} permanent`). Pointer added in infra/docker/Caddyfile.
- Remaining `mlflow.es` matches: only the legacy redirect list (Caddyfile.mymlflow.example, its pointer comment in Caddyfile) and docs/revamp (archival, untouched).

## Logo
- scripts/brand/outline_logo.py: tile/mark = "myml" white over "flow" cyan (both left-aligned, the wider line "myml" fills the content box, baseline step increased so the y descender clears "flow"); lockup = "mymlflow" on one line, cyan bar under "myml" (below the y descender), 363x96. aria-label mymlflow.
- Small icons: kept the stacked tile (same artwork for all sizes, as before; the bold 700 "mark" is used in the PDF path) because flow line has the same size as before and myml is only larger; checked renders at 32 px.
- Regenerated with the existing generators (Geist 5.2.8 from npm, sharp + png-to-ico in a scratch dir): logo-tile/lockup/mark.svg, favicon.svg/.ico, favicon-16..512, apple-touch-icon in apps/web, apps/site, apps/learn. Cache-busting icon files renamed mlflow-icon-N.png -> mymlflow-icon-N.png and the references updated.
- BrandMark.tsx, both Wordmark.tsx, academy/brand_paths.py (certificate PDF), both OG images (site uses new lockup, learn uses new tile), webmanifests.
- Renders: LEDGER/qa-shots/brand-mymlflow-tile-512.png, brand-mymlflow-lockup.png, brand-mymlflow-favicon-32.png, brand-mymlflow-favicon-32x8.png (256 px view of favicon svg).

## Name
- Product name in user-facing copy: "mlflow" -> "mymlflow", "Mlflow" -> "Mymlflow" (title case, e.g. "Mymlflow Learning"): en+es locale files, site/learn pages, docs (prose only, not code blocks/inline code), titles/meta/OG, emails, PDFs, OpenAPI title, legal pages, MCP gate text, share pages, academy course/questions, installer banner, manifests, config defaults (app_name, smtp_from_name = "mymlflow"). Python: only string literals changed.
- Not changed on purpose: open-source MLflow mentions ("MLflow" capital), the `mlflow` export format key and `_mlflow_model.zip`, package/module names (mlflow_es, mlflow-es-mcp), env vars (MLFLOW_*), Docker names/DB user+name `mlflow`, kubectl namespace/helm names in docs, `mlflowctl`, installer file names and log prefix `[mlflow]`, localStorage keys, the engine/ExperimentConfigForm comments about the real mlflow library, docs/superpowers, .superpowers, CHANGELOG, docs/revamp.

## Ambiguous, left for the owner
- `claude mcp add ... mlflow https://app.mymlflow.com/mcp` and `"mlflow": {` server key in docs; web ConnectEditor uses `mlflow-es` (kept). User-chosen label, could become mymlflow.
- Installer: `[mlflow]` log prefix, bundle file names `mlflow-<version>-<arch>.tar.gz`, backup name `mlflow-backup-*.tar`, `mlflowctl` command name, example host `mlflow.example.com` (docs show these; renaming needs installer changes).
- Docker/DB/k8s identifiers `mlflow` in install templates and docs.
- docs/infra/learning-mlflow-es.md file name kept (content updated).
- Legal pages: controller contact in Privacy still the `[Contact email]` placeholder in code (was so before); public contact address elsewhere is contacto@mymlflow.com.
- Email sender display name default is now "mymlflow".

## Verification (VPS, committed HEAD 92c40b81)
- vpsci ALL (tsc, eslint, vitest): TSC=0, ESLINT=0, 214 files, 1942/1942 tests passed (label domain-ci7).
- pytest (label domain-py6), per file: all passed except three that are not about the rename:
  - services/api/tests/test_mcp_mount.py::test_real_mcp_client_session: asserts 17 tools, server exposes 23 (tools added on main); also the failure output shows `mlflow.es/` meta keys, i.e. that run imported a stale installed copy of the mcp package, not the worktree. Needs checking on main (the 17 comes from main).
  - services/api/tests/test_academy_auth.py::test_name_is_stripped_of_control_and_bidi_characters: new upload-gate rejects NUL with 422 text_has_a_nul_character; came with main, unrelated.
  - packages/mcp-server/tests/test_packaging.py::test_uv_takes_both_from_the_workspace: uv/workspace environment in the container, unrelated.
  - Passed: test_public_api 680, test_error_codes 7, academy_exams 41, billing_onvo 33, email_verification 28, exports 17, google_auth 15, llm_endpoints 124, mcp_flow_e2e 3, model_report 19, public_contact 23, run_shares 73, webhooks_events 7, pred_schedules 37, upload_gate 20, notebooks (infra 9, lite 16, session33 4), mcp tools 32, sdk-python http 25 / resources 20 / inprocess 1, plus others in the list.
- Site and learn builds: the brief has no script for them and nothing was built or run locally; unverified (the OG and Wordmark TSX edits are not type-checked, vpsci only covers apps/web).
