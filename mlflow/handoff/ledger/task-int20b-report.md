# INT20b report (branch feat/studio-v2-int20, worktree .worktrees/sv2-int20)

STATUS: submitted **i20b-py** (31 targeted pytest files) and **i20b-ci** (vpsci ALL) on **2dc2c7e8**, awaiting controller.
No local polling, nothing run locally. Not pushed, not deployed, main not touched. The INT20a runs (i20a-py / i20a-ci on a55beebf) were not touched.

Base: a55beebf (INT20a head, migration head d6a4c8e1f3b5).

## Merge order (each `--no-ff`, one merge commit, trailers on every commit)
| # | branch | branch tip | merge commit |
|---|---|---|---|
| 1 | sweep-a | b8730695 | 7490bb2b (no conflicts) |
| 2 | eupackfix | b4785951 | b0e63f27 |
| 3 | shopconn | a83fcac6 | aca55914 |
| 4 | custpack | eb1d73b8 | d3b40766 |
| 5 | recsys | 411ad60f | 09337602 |
| 6 | forecastfix | 55b8c772 | 36290a22 |
| 7 | actmon | 31375934 | 0bd5228a |
| - | integration | | 2dc2c7e8 (HEAD) |

feat/studio-v2-eupack (3e85d54a) had no commits outside int20, so eupackfix merged directly.
The first two merge commits were re-created with `git commit-tree` (same trees and parents) only to add the commit trailers.

## Conflicts and resolutions (both sides kept)
- i18n JSON (help/deploy, help/data, common, errors, nav, deploy; en+es): 3-way key merge from the index stages, re-serialised indent 2; no key had different values on both sides.
- eupackfix: api/compliance.py records export runs the opt-out identity check first, then writes the export audit row (a refused export leaves no audit row; external deployments share `_export`). api/deployments.py keeps text-unit helpers and `_with_suppressed`. db/__init__ exports Action* and Suppression*.
- shopconn: datasources/factory.py registers images + shopify/woocommerce/hubspot.
- custpack: App.tsx/nav routes (prepare + customers), endpoints.ts (drivers API then customer pack types/API), MCP server tools check_dataset + analyze_customers (TOOL_SCOPES already had both; test READ_ONLY set and both tests kept), MCP docs tables en+es, site nav (customers guide after ask-your-documents).
- recsys: **endpoints.ts brace seam**: the shared `};` closed customersApi only, so `};` was added before recommendersApi. **db/models.py interleaving**: git had mixed Client/AgencyProfile/ClientLink/DeploymentCompliance/Suppression* with Recommender; rebuilt as separate classes. app.py (uplift + recommenders routers), config.py (autofe + recsys), db/__init__, api/connections.py manual refresh (dataprep dependents queued AND auto-refresh recommenders rebuilt).
- forecastfix: errors.json; PlanLimits has model_approvals and max_forecast_series.
- actmon: **types.ts brace seam** (DriverDigestInput closed, then DecisionRule). public_forms.py: the deployment's action rule (`form_rule`) now also drives text-classifier forms. webhooks.py: approval events + `deployment.decision_rule_recalibrated`. batch_predictions.py and pred_schedules/runner.py: the opt-out filter runs FIRST (before filters, top-N and the control group, as the EU pack asked), and opted-out rows also leave the run's monitoring (model input, scored ids, control). `filter_frame` resets the index, so a positional marker column (`__mymlflow_row__`, never delivered, hidden from the no-identity error) tracks which rows stayed. Shaped has both `suppressed` and `monitor`; scheduled runs dispatch action rules, then record monitoring.
- use_case_text.py did not conflict: custpack's churn wording (watch and ask, 10-20% control, no "call the top of the list with an offer") is what is in the tree; actmon only changed use_case_templates.py (churn v3, control_pct=10).

Checks after every merge (scratch `i20b_check.py`): compile with warnings as errors of every changed .py, duplicate top-level defs / class members / dict keys, conflict markers, raw control bytes, JSON parse, help bodies <= 320 chars, es errors.json keys ending in `_many`. Also a brace-depth scan of endpoints.ts, types.ts, Customers.tsx. All clean on 2dc2c7e8 (213 files vs a55beebf).

## Control-group reconciliation (what I chose)
One concept, one draw, one default:
- **Draw**: `action_monitor.in_control(scope, id, pct)` = sha256(`scope|id`) < pct. It is used by `control_mask` (batch files, scheduled lists) and by the customer pack's `control_groups` (custpack's own sha256 `salt:id` 8-byte draw is gone). Stable: same customers every run.
- **Scope**: `action_monitor.control_scope(db, d)`: a deployment trained on a customer-pack table (training source has `config.customers_recipe`) uses the pack's **orders data source id**, which is also the scope of the pack's downloads. So the overdue-list CSV and the churn model's batch files/scheduled lists hold out the same customers. Other deployments keep their own id (actmon behaviour unchanged).
- **Default**: `RETENTION_CONTROL_PCT = 10`. `default_control_pct` returns it for the churn template (unchanged) and for models trained on a pack table with recipe role `churn` (value model: 0). The API never applies it on its own (actmon rule): the pack export keeps `control_percent` default 0; the My customers page now has one picker per list, overdue list pre-set to 10 %, all customers 0 %. The pack keeps its `group` column (contact/control); batch/schedules keep `control` 0/1.
- Help text `data.customersControlGroup` (en 299 / es 310 chars) and the customers guide (en+es) say the overdue list starts at 10 % and that models built from the same orders hold out the same customers.

Extra (EU pack merge note): customer pack downloads now drop people on the workspace opt-out list (`suppression.filter_frame` on `customer_id`, audited as source `customers`).

Tests added: test_actmon_decision `test_customer_pack_churn_models_share_the_packs_control_group`; test_customers_business_rules `test_pack_control_group_is_the_same_draw_as_model_lists`, `test_export_leaves_out_customers_on_the_opt_out_list`; Customers.test.tsx "starts the overdue list with a 10% control group and all customers with none".

## Alembic (single head f1a3c5e7b9d2, 69 revisions, linear, no cycles)
Re-chained (ids kept; `down_revision` + docstring `Revises:`):
d6a4c8e1f3b5 (drivers) <- f3a9c5e1b7d2 (eupackfix: suppression + ai_role) <- e4b7c9d2a6f1 (recommenders) <- f2a6d8c4b1e3 (recsys business rules) <- **f1a3c5e7b9d2** (actmon, HEAD).
Verified with scratch `i20b_alembic.py` (ast reads revision/down_revision: one head, one root, no unknown parent, no branch point, linear walk covers all 69).
Tests updated: test_actmon_runs (parent read from the script, asserted f2a6d8c4b1e3; stamp/downgrade at it), test_eu_optout (parent d6a4c8e1f3b5). test_recommenders_api (downgrade to e4b7c9d2a6f1) and test_agency (downgrade to c5f1a8d3e7b9) now also run the actmon / later downgrades on SQLite; test_sso and test_actions unaffected.

## VPS runs (submitted on 2dc2c7e8, results not read)
- **i20b-py**: packages/engine test_calendars; mcp-server test_tools; services/api test_actmon_decision, test_actmon_outcomes, test_actmon_runs, test_batch_predictions, test_compliance, test_customers, test_customers_business_rules, test_dataprep_api, test_eu_optout, test_forecast_business, test_pipeline_specs_time_series_anomaly, test_preflight, test_recommenders_api, test_recsys_engine, test_security_datasources, test_sheets_integration, test_store_connectors, test_store_sales, test_error_codes, test_public_api, test_data_refresh, test_sso, test_agency, test_actions, test_public_forms, test_pred_schedules, test_webhooks_events, test_use_case_templates, test_mcp_mount (31 files; list in scratch i20b-py-files.txt).
- **i20b-ci**: vpsci ALL.
Likely risk areas: test_public_api route/tag tables (5 branches added routes), test_data_refresh (`run_after_refresh` keys from custpack + recsys), batch/schedule opt-out + monitoring interplay (test_batch_predictions, test_pred_schedules, test_actmon_runs, test_eu_optout), vitest files that mock `@/api/endpoints` with an explicit list (customersApi, recommendersApi), Customers.test.tsx.

## Open / for the owner
- Full suites not resubmitted (i20a-py / i20a-ci still queued on a55beebf); a full run on the final INT20 head is still needed.
- Shopify/HubSpot write-back does not call actmon's `apply_rule_frame` / `record_run` nor the opt-out filter yet (both branch reports flag it).
- The pack's control group uses the orders source as scope; if a model is trained on a pack table and later on unrelated data, its scope follows its current training source.
- Names left as the branches have them ("Usage & plan"; the license branch renames it later).
- Carried: forecastfix template MASE range is a guess; recsys defaults (15 % repeat, 1 slot in 5); shopconn REST API and no live store test; custpack VAT+refund nuance.

## Round 2 (i20b-py results from the controller), commit 1a8672bb; submitted i20b-py2, awaiting controller
Branch already contained the controller's commits 6f8955b5..72ec21af (same branch, same worktree); fixes are on top.
i20b-py had 4 failures, all integration seams:
1. mcp-server test_tools `test_get_uplift_options_is_a_read_only_get` and `test_analyze_customers_is_a_read_only_summary`: not a route mismatch. The tools call the right routes (`GET /runs/{id}/uplift`, `POST /data-sources/{id}/customers/analyze`), but both tests had lost `@respx.mock`. The shared decorator sat above the conflict block, so only the first test of each union kept it. The uplift one was already missing at a55beebf (INT20a). Added the decorator to both. An AST scan of every test file using respx found no other test without a mock.
2. test_public_api `test_openapi_is_public_branded_and_documented`: the `data-doctor` tag was never in openapi.py TAGS (the datadoctor branch did not add it); added with an en description.
3. test_public_api `test_batch_idempotency_compares_file_contents`: the fake `_queue_batch_job` now accepts actmon's `extra=`. It is the only fake or monkeypatch of that function in the tests (grep); batch_definitions calls it without `extra` (saved jobs carry no id column / control group).
ast/compile check clean. **i20b-py2**: packages/mcp-server/tests/test_tools.py, services/api/tests/test_public_api.py (no other test files changed). i20b-ci still pending as far as I know.
