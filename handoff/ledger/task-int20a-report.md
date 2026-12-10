# INT20a report (branch feat/studio-v2-int20, worktree .worktrees/sv2-int20)

STATUS: submitted i20a-py (full pytest) and i20a-ci (vpsci ALL) on a55beebf, awaiting controller.
I did not poll locally (brief-common, 2026-12-07 later: no local polling). Not pushed, not deployed. main not touched.

Base: feat/studio-v2-int19 bb5097d5 (production).

## Merge order (each `--no-ff`, one merge commit)
| # | branch | branch tip | merge commit |
|---|---|---|---|
| 1 | sso | e077ef16 | 8af5f9ff |
| 2 | actions | 41d58df8 | 74073479 |
| 3 | approvals | b0cf1df0 | b940b1ad |
| 4 | datadoctor | 43700a48 | 27df4c4a |
| 5 | textclf | ed82d910 | fdead69f |
| 6 | sweep-b | f0a83608 | ae17800b |
| 7 | autofe2 | 6d1ba53b | ffa40a97 (no conflicts) |
| 8 | llmextract | 0d9d1924 | 6d551f78 |
| 9 | rag | a199414b | 4eba1d93 |
| 10 | llmeval | 2bbe23c3 | b69cce07 |
| 11 | drivers | f8eaf2cc | 6d05ab8f |
| 12 | upliftfix | e3656f9c | 1a54f704 (no conflicts) |
| - | integration fixes | | a55beebf (HEAD) |

uplift (f634c4db) has no commits outside int19, so it was not merged separately.

## Conflicts and resolution (both sides kept everywhere)
- i18n JSON (errors, nav, settings, help/*, deploy, data, common, en+es): 3-way merge by key (base/ours/theirs from the index), no key had different values on both sides, output re-serialised with indent 2 (same format the files already use). All locale JSON parse.
- app.py: router imports and include lists (sso, actions, model_approvals, batch_definitions, data_doctor, text_features, drivers, llm_extract + knowledge mounts), scheduler imports (record_retention + audit_retention + status_probe).
- db/__init__.py / models.py: all new models exported; LLMExtractJob and RagDocument/RagChunk classes had been interleaved by git, rebuilt as three separate classes.
- openapi.py TAGS: compliance, actions, model-approvals, evaluations, llm-extract, knowledge, data-prep, llm-eval; two textual unions had produced dicts with duplicate keys (fixed) and a duplicate external-deployments tag (kept the mymlflow wording).
- config.py: PlanLimits (agency, max_record_retention_days, model_approvals in all plans) and settings (doctor, extract_*, rag_*, actions_*, drivers_*).
- worker.py: image_embed / text_embed / llm_extract handlers (the union had cut the body of _handle_image_embed; rebuilt).
- demo.py RESTRICTED_ROUTES, auth/scopes.py SESSION_ONLY routes (agency + action destinations), _error_codes.py HELPERS (ImageError, TextError, RagError).
- web: api/types.ts and api/endpoints.ts (agency/autofe/compliance + sso, actions, approvals, drivers: missing closing braces at each seam added), DeploymentDetail tabs (compliance + approvals), DataProfile (DataDoctor + TextClassifyCard; tabs ask + extract + why).
- docs: site nav.ts (classify-images, data-doctor, classify-text, label-and-extract, ask-your-documents), integrations-and-automation.mdx en/es (actions link + mymlflow paragraph), DECISIONS.md (pypdf ADR above vision ADR, newest first).
- pubform/page.py: duplicate schema import collapsed. mcp-server test_tools.py: READ_ONLY has list_action_rules + get_uplift_options; both new tests kept.
- uv.lock: pillow `>=11` and `>=11.0` (pyproject lists both since int19) + pypdf entry from rag. uv lock was NOT re-run (no network); worth `uv lock` on a machine with network.

## Alembic (single head d6a4c8e1f3b5, 65 revisions, linear, no cycles)
Re-chained (revision ids unchanged, `down_revision` and docstring `Revises:` edited):
e8b2d4f6a1c3 (int19 head, eupack) <- d9a3c5e7b1f4 sso <- e4b8d2f6a1c7 actions <- a5e1c7d3b9f2 approvals <- e8b2c4d6f1a3 datadoctor <- f1c8a3d5b7e2 llmextract <- f5c2b8d4a1e7 rag <- f6c2a9d4e8b1 llmeval <- d6a4c8e1f3b5 drivers (HEAD).
Checked with a script that ast-parses every file in migrations/versions, reads revision/down_revision, and verifies one head, one root, no unknown parent, no cycle, and a linear walk covering all 65.
Tests updated for the chain: test_actions (single head instead of exact id), test_sso (parent read from the script, asserted e8b2d4f6a1c3; stamp/downgrade at it). test_agency still upgrades to head and downgrades to c5f1a8d3e7b9, so it now also runs all 8 new downgrades on SQLite.

## Other fixes in a55beebf
- test_security_auth_sessions::test_legacy_stored_empty_scopes_are_read_only: stale on int19 itself (scopes.py `write` expands to read/write/predict/track since the tracking API). Expectation now includes track. MCP TOOL_SCOPES (28 tools) matches test_tools' sets and test_mcp_mount compares against TOOL_SCOPES directly.
- llm_eval/judge.py: `"<\/"` (SyntaxWarning) written as `"<\\/"`, same value.
- Merged docs: prose "mlflow" -> "mymlflow" and host app.mlflow.es -> app.mymlflow.com in llm-evaluation, label-and-extract, classify-text (en+es); es sourceHash refreshed for the two guides whose stamps were fresh. Header `x-mlflow-signature` and MCP config identifiers left as they are.

## Local checks (no tests run locally)
ast.parse + compile with warnings as errors of all 150 changed .py files; no conflict markers; no raw control characters; all changed JSON parse; dict-literal duplicate-key scan of changed .py; brace-seam scan of types.ts/endpoints.ts.

## VPS runs (submitted, results not read)
- i20a-py: pytest, 302 files one by one: all services/api/tests/test_*.py (220), packages/engine/tests/test_*.py (73), packages/mcp-server/tests/test_*.py (6), packages/sdk-python/tests/test_*.py (3). List in scratch i20a-py-files.txt; long run on one lane.
- i20a-ci: vpsci ALL (tsc, eslint, vitest).
Expected/known: test_account_limits::test_prediction_log_bytes_per_day (stale, fixed on license branch); test_phase9_finish::test_alembic_baseline_creates_schema needs `uv` in the image (failed the same way in int17 runs).
Likely risk areas if something fails: vitest files that mock "@/api/endpoints" with an explicit object list (new api objects: approvalsApi, batchDefinitionsApi, evaluationsApi, statusApi, driversApi, actions, llmEval, knowledge, llmExtract); test_public_api tag/scope tables; test_uplift (sweep-b time budget + upliftfix control share both changed it).

## Open
- Results of i20a-py / i20a-ci, then any fixes (next labels i20a-py2 / i20a-ci2).
- es api/text-classification.mdx stamp was already stale on the textclf branch (en changed in 26f7fba4); left as is.
- Owner items carried from branch reports: PYCARET_SSO_ALLOWED_DOMAINS must be set in prod compose for SSO; pypdf ADR added, uv lock not regenerated; rag dense embedder now possible with textclf merged (PYCARET_RAG_EMBEDDER=texts), untested.
