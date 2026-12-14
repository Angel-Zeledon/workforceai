# INT20c report (branch feat/studio-v2-int20, worktree .worktrees/sv2-int20)

STATUS: submitted **i20c-py** (full pytest, 321 files) and **i20c-ci** (vpsci ALL) on **dc771df7**, awaiting controller.
No local polling, no tests run locally. Not pushed, not deployed, main not touched.

Base: 1a8672bb (INT20b round 2). Migration head unchanged: **f1a3c5e7b9d2** (69 revisions, single head, single root, linear; neither branch adds a migration; scratch `i20c_alembic.py`).

## Commits
| # | what | commit |
|---|---|---|
| 1 | Merge feat/studio-v2-license (tip a23f8d10) | 116b86ed |
| 2 | License wording/gating sweep over branches merged after the license cut | 2ee05a5d |
| 3 | Merge feat/studio-v2-evalfix (tip 813462ae) | 5fff9174 |
| 4 | Fixes: `text` OpenAPI tag, sentence-embeddings test isolation, route docstrings | dc771df7 (HEAD) |

## Conflicts and resolutions
License merge:
- Locale JSON (errors, help/workspace, settings; en+es): 3-way key merge from index stages (scratch `i20c_json3.py`), no key changed on both sides. The stale `usagePlan.limits.*` block (license removed it, forecastfix had added `forecastSeries`) replaced by one key `usagePlan.forecastSeries`.
- `types.ts` PlanLimits and `billing.py` PlanLimitsRead: `max_forecast_series` + the evaluation fields (license side had a duplicate `max_runs_per_day`; dropped).
- `UsagePlan.tsx`: license page (no plan cards); the forecast series cap is a row in the account card when set.
- `api/deployments.py`: EU opt-out masking first, then `check_endpoint_predictions` counts only the rows actually scored.
- `config.py` evaluation account also gets the caps of later branches: `max_action_rules` 5, `max_action_destinations` 5, `max_forecast_series` 20, `model_approvals` True (agency already True). Numbers are my choice (free had 2/2/20/False) — owner may tune via PYCARET_PLAN_LIMITS.

Evalfix merge:
- errors/runs JSON en+es: key merge, no clashes.
- `api/decision.py`: actmon's `_price()` gets an optional `trial_id`; with no explicit class it passes evalfix's `saved_positive(...)` as `preferred` to `holdout_scores`. Recalibration still passes the rule's saved class.
- `retraining.py`: approvals' `beats` text now includes evalfix's "on the same N held-out rows" so `retrain_promoted_same_rows` parses (gated variant keeps approvals wording).
- `app.py`: `outcomes` + `gains` routers. Release notes: both entries.
- Cherry-pick 6f8955b5 == 813462ae: `datasets.py` identical; `engine/tests/conftest.py` kept int20's import-time `PYCARET_DATASETS_DIR` (ea3398ed) instead of evalfix's fixture-time copy (duplicate).

Checks (scratch `i20c_check.py`, `i20c_tags.py`, `i20c_decos.py`): compile with warnings as errors of every changed .py, no dup defs/keys, no markers, no control bytes, JSON parse, help bodies <= 320; decorator survival per function for both merges (only 2 false positives: parametrize lists int20 changed in files neither branch touched); all `tags=[...]` in services/api vs openapi TAGS: only `text` was missing (added; `from-code`/`onnx` are model tags, not route tags).

## Wording / gating sweep (license model)
Logic:
- `billing/plans.require_team_feature` (SSO, audit export, audit retention): no gate for self-hosted or evaluation; only a retired Free/Pro plan with `PYCARET_LEGACY_PLANS` still gets 402 `plan_feature_required` (new wording, license CTA).
- `llm_eval/service.is_free`: evaluation caps now apply to the evaluation account (it checked only `"free"`).
- Model approvals: evaluation has `model_approvals=True`; legacy wording reworded.
Files changed for wording: apps/web/src/i18n/locales/{en,es}/{errors,settings,runs,text,help/workspace}.json (incl. paidThrough help reworded for the license), api/types.ts + pages/WorkspaceSecurity.tsx comments; services/api: billing/plans.py, model_approvals.py, challengers.py, dataprep/service.py, images/features.py, images/ingest.py, texts/service.py, api/compliance.py, openapi.py (sso, agency tags), api/audit.py, api/sso.py, sso.py, audit_export.py, db/models.py, api/model_report.py, api/public_forms.py, api/shares.py, api/text_features.py, api/autofe.py, api/challengers.py, api/data_import.py; docs en+es: api/image-classification, api/text-classification, api/llm-evaluation, api/llm-endpoints, api/errors-and-rate-limits, guides/data/classify-images (Free/Pro/Team table -> evaluation vs self-hosted), guides/data/classify-text, guides/data/add-data, guides/deployments/actions-after-prediction, guides/deployments/model-approvals, guides/deployments/scheduled-predictions, guides/runs/improve-a-model, concepts/roles-and-permissions, mcp/quickstart, mcp/server, security/trust; es getting-started/tour; packages/sdk-python/README.md. es sourceHash restamped where it was fresh before (classify-text, model-approvals); the others were already stale.
Left on purpose: `billing/account_limits.py` messages ("your plan allows", parsed by runs/failure_codes regex; UI shows coded en+es strings instead), license branch's own "on the Evaluation plan" message, legacy billing/onvo/webhook code, provider-plan wording (LLM provider, Claude Desktop), internal docs/revamp and docs/superpowers.
Tests: test_audit_export / test_sso gate tests split into "evaluation has it" + "retired plan gate with legacy on" (the old monkeypatched settings lacked `legacy_plans` and would 500); test_evaluation_limits `test_evaluation_has_every_feature_of_later_branches`.

## Sentence embeddings (test_fast_load_is_cached_within_timeout)
Stale test, not a bug. `test_hung_download_raises_classified_timeout` abandons a loader thread with `_Hang` (same model name); after `release.set()` it builds and appends to `_FakeModel.instances` whenever it gets scheduled, which can land in a later test's count. Fix: join the `pycaret-text-model-load` thread after release, and the fast-load test counts only plain `_FakeModel`s. The cache itself (`_MODEL_CACHE` per key, under a key lock) is correct.

## VPS runs (submitted on dc771df7, results not read)
- **i20c-py**: every `test_*.py` in services/api/tests (+ bugbash/test_bugbash_smoke.py), packages/engine/tests, packages/mcp-server/tests, packages/sdk-python/tests: 321 files (list in scratch `i20c-py-files.txt`). Long run.
- **i20c-ci**: vpsci ALL.
Expected/known: test_phase9_finish alembic baseline skips without uv (626366f2).

## Open items / risks
- i20a-py/i20a-ci, i20b-ci and i20b-py2 results superseded by this full run (controller may cancel stale ones).
- Evalfix interactions only the full run can show: new pipelines on dated data default to time_holdout (tests of customers/recsys/forecast/use-case templates creating pipelines on dated tables), date parts on the engine default path (autofe2/textclf/drivers engine tests), AUC default ranking (web tests of other pages expecting Accuracy).
- Uplift keeps its own holdout logic (not evalfix's time holdout); image/text predictors use random splits (no dates).
- Owner: evaluation caps for action rules/destinations (5/5) and forecast series (20) are placeholders.
- Gated retrain reason ("... requires approval ...") has no reason-code pattern (pre-existing from approvals).
