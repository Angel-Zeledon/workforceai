# Design: foundation model catalog and fine-tuning (wave 11, branch feat/studio-v2-finetune)

## What exists (checked, extended, not duplicated)
- `api/model_library.py`: workspace view of the sklearn-style algorithm registry. Not a foundation-model catalog; left alone.
- `api/registry.py` + `RegisteredModel/RegisteredModelVersion`: where imported and fine-tuned models are recorded
  (`stored_path` is an opaque URI; we use `hf://...` and `agent://...`).
- `llm_endpoints/` (providers with keys + egress guard, endpoints, gateway) and `llm_eval/` (test sets, runs with
  several candidates, checks): reused for provider-hosted fine-tuning (key, guarded client) and for the
  base-vs-tuned comparison of provider models and for deploying a model behind the gateway.
- `agents/` (compute agents): job claim/heartbeat is built around trials. A generic "run a command" job is the
  DLTRAIN branch's work; we define a thin interface (`finetune/submit.py`) and do not touch the agent protocol.
- `texts/`, `api/text_features.py`: embeddings/text features for classic ML. Fine-tuning here is separate (transformers).
- `billing/account_limits.py` + `PlanLimits`: evaluation volume caps; we add `max_finetune_jobs_per_month`.

## Licensing
No code or text from other products. New dependencies: none on the server. The training script runs on the user's
compute agent and imports lazily `torch` (BSD-3), `transformers` (Apache-2.0), `peft` (Apache-2.0), `datasets`
(Apache-2.0), `accelerate` (Apache-2.0), optional `bitsandbytes` (MIT) for QLoRA. Model weights have their own licenses:
every catalog entry carries `license` (SPDX or a named custom license), `license_url`, `commercial_use`
(`yes` | `conditions` | `no`) and `gated`. Non-commercial (`no`) models are flagged in the list, and importing or
fine-tuning one needs `acknowledge_license: true` (coded 409 otherwise). Catalog data is hand-curated from the model
cards at the date in `CATALOG_CHECKED_AT`; custom Hub ids are looked up live (license tag) and unknown license is
treated as "conditions, verify".

## Foundation model catalog
Static curated list in code (about 28 entries): kind `classifier-base | ner-base | embedding | llm | vision`, Hub id,
parameters, download size, tasks, min VRAM for inference and for fine-tuning (full / LoRA / QLoRA), context, license
fields, languages. Routes: list/filter, detail, import to registry (creates `RegisteredModel` + version `hf://id@rev`,
params record license; no weights are downloaded by the server), import any Hub id, deploy.
Deploy: `target=gateway` (an OpenAI-compatible server URL the user runs, e.g. vLLM: creates an `LlmProvider` +
`LlmEndpoint` through the existing validation) or `target=agent` (submits a `serve` job to a GPU agent through the
interface; the agent reports its URL back).

## Fine-tuning
Modes: `classification`, `ner`, `llm_lora`, `llm_qlora`, `hosted` (provider). A job = base model + data source +
column mapping + hyperparameters + eval split. Validation is strict and bounded (epochs, lr, batch, max length, LoRA
rank/alpha/dropout/target modules from an allow-list). Local modes run `python -m pycaret_server.finetune.train_script`
on a compute agent, built by `finetune/spec.py` as `{command, env, inputs, resources}` and handed to
`finetune/submit.py` (`JobSubmitter`). The script emits `@@FT {json}` lines (loss, eval metrics, step) and a final
`result.json`; it evaluates the BASE and the TUNED model on the same eval split with the same metrics
(`finetune/metrics.py`: accuracy, macro F1, entity F1, exact match, token F1, loss/perplexity), so the comparison is
produced where the weights are. Weights/adapters stay on the agent (the server never loads agent bytes, see agent
design); the registry version points at `agent://<agent>/<job>/adapter` with flavor `hf-peft` or `hf-transformers`.
Server entry points for the agent protocol: `service.record_progress(job_id, points)` and
`service.record_result(job_id, result)` (integration with DLTRAIN wires its job events to them).
Hosted: OpenAI-compatible `/files` + `/fine_tuning/jobs` through the workspace gateway provider (guarded client),
refresh polls the provider; success registers the provider model name and optionally creates a gateway endpoint so
`llm_eval` can compare base vs tuned (`POST /finetune/jobs/{id}/evaluate` builds a test set from the eval split).

## Data model (migration `fa1e7c3b9d21`, after f1a3c5e7b9d2)
`finetune_jobs`: workspace, creator, name, mode, status (`queued|running|succeeded|failed|cancelled`), base model
(+ license snapshot), data_source_id, config JSON, progress, history JSON (capped 1000 points), base_metrics,
tuned_metrics, samples (<= 20 pairs), agent_id, job_id (jobs row), provider_id/provider_job_id/provider_model, registry ids,
error code/params, `deleted_at` (soft delete so deleting does not refund the monthly cap), timestamps.

## Limits
Evaluation cap `max_finetune_jobs_per_month` (3; shown in usage). Server settings: max rows per job, max active jobs
per workspace (1), epochs/length bounds, rate limit on create. Viewer reads, writer creates/cancels, admin deploys, demo
accounts blocked.

## Not done / open
Agent-side delivery of the dataset and result upload is DLTRAIN's protocol; tests use a fake submitter. The training
script is unit-tested for its pure parts only (no torch on CI). Provider fine-tuning is tested against a fake HTTP
upstream, not a live provider. No vision/embedding fine-tuning (catalog only).
