# Design: LLM vs classic models (task LLMVS, branch feat/studio-v2-llmvs)

## What
For classification on data with a free-text column, the Models step offers "LLM" candidates next to the
classic algorithms. An LLM candidate = a workspace LLM endpoint alias + a mode (zero-shot with the label
names, or few-shot with k examples from the training split only). After the run, one ranking shows every
model, classic and LLM, scored on the same holdout rows, with accuracy / F1, measured latency per
prediction and cost per 1,000 predictions.

## Reuse, no new outbound path
Calls go through `llm_endpoints/internal.py::chat_once`, which runs the gateway's own steps
(`core.prepare` authorize + alias + prices, `gateway._admit` rate limit + concurrency + atomic budget
reservation, `gateway._run_plain` egress-guarded `upstream.make_client`, settlement, usage row). Only the
HTTP request/response are skipped. Budgets, caps, usage logs apply to every call; a 402 stops the candidate.

## Data model (migration b4e8c1a7d352, parent a7d3c9e1b5f2)
- `llm_vs_candidates`: run_id, workspace_id, endpoint_id, alias, model, mode, k_shots, max_rows,
  text_column, status (queued|running|succeeded|partial|failed|cancelled), rows_planned/done,
  estimate_micro, confirmed_micro, result JSON (metrics, counts, latency, cost, sample meta), error_code.
- `llm_vs_classic`: run_id, trial_id, status, result JSON (metrics, latency, rows).
Numbers only: no text, prompt or prediction is stored.

## Config in the pipeline
`model_selection.llm = {text_column?, max_rows (default 200, max 1000), candidates:[{alias, mode, k}]}`
(validated at save, <= 5 candidates, classification only; dropped from plan params). One `max_rows` and
one text column per run so every candidate and every classic model is scored on identical rows.

## Prompt (fixed, shown read-only in the UI)
System prompt + user block: label list, optional examples (`<text>..</text>` + `{"label": ".."}`), then the
text in `<text>` tags (tags inside the text are stripped). Temperature 0, tiny max_tokens. Answer = JSON
`{"label": x}` or the bare label; exact match (surrounding quotes/space ignored, other letter case only if it
points at one label). Anything else is a wrong answer counted as "invalid answers". Failed calls and
timeouts are wrong answers too and are counted separately; rows never attempted (budget stop, cancel) are
reported as not run and left out of the metrics.

## Holdout, no leakage
`data.engine_split` repeats the engine's `train_test_split` (stratified, `session_id` or 0, `train_size`)
on the frame repaired by the same preflight the trials use. The scored sample is the first `max_rows` of one
seeded shuffle of the holdout (smaller cap = prefix of larger). Few-shot examples come from the training
side only (class round-robin, seeded), and an example equal to the scored text is skipped. Group splits
(`fold_groups`) are refused. Classic models are scored on exactly that sample (`classic.py`).

## Cost and confirmation
Estimate = real prompts of the sample (4 chars/token) x endpoint price + expected answer tokens; unknown
price refuses (422), a budget smaller than the run refuses (402). `POST /pipeline-specs/{id}/execute`
needs `llm_confirm_usd` >= the server estimate (409 `llmvs_confirm_required` carries it). Refusals happen
before any run exists.

## API
- `POST /pipeline-specs/{id}/llm-vs/preview` availability (never an error: `reason` flag_off | demo |
  no_endpoint | not_classification | no_text_column | no_data | group_split), template, labels, estimates.
- `GET /runs/{id}/llm-vs` unified ranking (rank by macro F1), `POST /runs/{id}/llm-vs/cancel`.
- Execute is `POST /pipeline-specs/{id}/execute` (+ `llm_confirm_usd`). Demo accounts blocked.

## UI
Models step: "LLM candidates" panel (hidden with a one-line reason when unavailable), template read-only,
rows/text column, per-candidate estimate and total; Train asks for the cost confirmation. Run results:
"LLM vs classic" table (metrics, latency, cost per 1,000, invalid answers). LLM rows: "cannot be deployed
as a model file" + a snippet calling the endpoint alias.

## Limits / open questions
Classic latency = median single-row predict (warm); LLM latency = wall time of one gateway call.
Evaluation runs in a worker thread of the API process (2 workers); a restart fails running candidates
(reaper, scheduler). Classic scoring starts when the run is finished (on first read).
Not supported: regression, time series, group split, multi-label.
