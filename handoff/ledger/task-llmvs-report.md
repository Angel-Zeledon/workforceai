# Task LLMVS report: LLM vs classic models on the same holdout

Branch `feat/studio-v2-llmvs` (worktree `sv2-llmvs`), final commit `b0944575`. Base: merge of `feat/studio-v2-int7` (single alembic head). Nothing pushed. Design: `design-llmvs.md`.

## What was built

Classification on data with a free-text column: the Models step offers "LLM candidates" (workspace endpoint alias + zero-shot / few-shot) next to the classic algorithms; the run result has one ranking with accuracy, F1, measured latency per prediction and cost per 1,000 predictions for every model.

Backend (`services/api/pycaret_server/`):
- `llm_endpoints/internal.py`: `chat_once` runs the gateway's own path (`core.prepare`, `gateway._admit`, `_run_plain`, `upstream.make_client`, settlement, usage row) without HTTP. No new outbound path; budgets, caps, egress guard and usage logs apply to every call.
- `llm_vs/prompt.py` fixed template + strict answer parser; `data.py` engine-identical split, seeded sample, training-only few-shot pool; `estimate.py` cost from real prompts and endpoint prices; `runner.py` async scoring (2 in flight, 429 retried, 402 stops, failures/timeouts/invalid counted); `classic.py` scores the classic trials on the same sample (metrics + measured single-row latency); `service.py` validation, preview, confirmation, start, reaper; `models.py` + migration `b4e8c1a7d352` (parent `a7d3c9e1b5f2`, reversible).
- `api/llm_vs.py`: `POST /pipeline-specs/{id}/llm-vs/preview`, `GET /runs/{id}/llm-vs`, `POST /runs/{id}/llm-vs/cancel`. Execute is the existing `POST /pipeline-specs/{id}/execute` with `llm_confirm_usd`; candidates live in `model_selection.llm`.
- Hooks: `model_selection.validate_model_selection` (shape, <= 5 candidates, classification only, `llm` dropped from plan params), `pipeline_specs.execute` (priced and confirmed before any run exists), `demo.py` (routes restricted), `scheduler.py` (reaper), `app.py` (mount). 13 new error codes, en+es.

Web: `components/llmvs/` (`LlmCandidatesPanel` in the Models stage, `LlmVsPanel` as a "LLM vs classic" tab in Results, helpers, vitest), `api/llmVs.ts`, i18n en+es (`studio` + help), docs en+es in `llm-endpoints.mdx`.

## Behaviour that matters
- Holdout: same `train_test_split` as the engine (stratified, `session_id` or 0, `train_size`) on the frame after the trials' own preflight; sample = prefix of one seeded shuffle (smaller cap is a prefix of larger; one cap per run so classic and LLM share rows). Few-shot examples come from training rows only; an example equal to the scored text is skipped. Test compares to `ClassificationExperiment.X_test.index`.
- Answer must be a label (JSON `{"label": x}` or bare label, exact; other case accepted only if it points at one label). Invalid, failed, timed-out rows are wrong answers and counted separately; rows never attempted (budget stop, cancel) are "not run" and outside the metrics.
- Cost: estimate shown and confirmed (409 `llmvs_confirm_required` carries it); unknown price 422, budget smaller than the run 402, flag off 404, demo 403, group split / no text column refused. Cost per 1,000 for LLM = usage / answered x 1000; classic = 0 ("runs on your server").
- LLM rows `deployable: false`; UI says so and shows curl / Python for the alias with the same prompt.
- UI hidden when flag off, demo, no endpoint, not classification; one-line reason when no text column or group split.

## Tests (VPS, final commits)
- `test_llm_vs.py` 25 passed (prompt, parsing, engine-holdout equality, no leakage, prefix, cap, text-column detection, cost, scoring maths)
- `test_llm_vs_gateway.py` 13 passed (fake provider via `httpx.MockTransport`, as `test_llm_endpoints.py`: usage rows per call, invalid/failed/timeout counts, template-only prompts, budget stop, preview reasons, demo, confirm / price / budget refusals, flag off, cancel, reaper)
- `test_llm_vs_e2e.py` 2 passed (execute with LLM candidates, one ranking with classic + LLM rows, same rows)
- `test_error_codes.py` 7 passed, `test_migration_text_revisions.py` 4 passed (single head)
- `test_llm_endpoints.py` 124 passed, `test_demo.py` 36 passed (after adding the two routes to the demo list), `test_pipeline_specs_execute.py` 3 passed, `test_pipeline_specs_models.py` 43 passed
- Web `vpsci ALL`: tsc 0, eslint 0, vitest 192 files / 1748 tests passed (run on commit `761aaf35`+; later commits changed only Python). The new `LlmVs.test.tsx` has 11 tests.
- Not re-run after the last commit: `error_codes`, `migration`, `e2e`, `pipeline_specs_*` (only `demo.py` changed since they ran).

## Not done / not verified
- No visual check in a real browser (light/dark, 375 px) of the new panel and tab.
- Real providers not exercised (fake transport only). No real-Postgres run of the migration.
- Evaluation runs in a 2-thread pool of the API process; a restart marks running candidates failed (`llmvs_interrupted`) via the reaper (30 min running / 3 h queued), it does not resume.
- Classic scoring starts when the run is finished, triggered by the first read of the comparison (or the end of LLM scoring if the run is already done).
- Regression, time series, group split and multi-label are out of scope. `docs/revamp` release notes not appended.

## Decisions for the owner
- Candidates are saved in the pipeline's `model_selection.llm`, not as Trials: they do not appear in the classic leaderboard, only in the new tab (so nothing that assumes a trial artifact can deploy them).
- One text column and one row cap per run (needed so every model scores the same rows). Default 200, max 1000, 5 candidates max.
- The ranking is sorted by macro F1 (accuracy as tie-break); the user can read latency and cost beside it.
- Classic latency = median single-row predict (warm); LLM latency = wall time of one gateway call, retries excluded.
- Demo accounts get 403 on the preview route; the UI then simply hides the section.
