# Task report: WAVE11-FINETUNE

Branch `feat/studio-v2-finetune` (worktree sv2-finetune), from int20 dc771df7. Not pushed. Design: `design-finetune.md`.

## Built
- Foundation model catalog (curated open models, license level yes/conditions/no, gated flag, VRAM needs); live Hub lookup via the egress-guarded client; import into the registry (non-commercial needs `acknowledge_license`, else coded 409); deploy to gateway endpoint or agent command.
- Fine-tune jobs: classification, ner, llm_lora, llm_qlora (agent-side `finetune/train_script.py`, base and tuned scored on the same held-out split) and provider-hosted (OpenAI-compatible files + fine_tuning/jobs, polled with refresh). Results registered with `agent://` or `provider://` paths; weights never leave the agent.
- Base-vs-tuned comparison route; hosted comparison through llm_eval.
- Evaluation cap `max_finetune_jobs_per_month` = 3 (counts deleted/failed rows), plus active-job, row, rate and hyperparameter bounds. Usage meter in billing.
- Migration `fa1e7c3b9d21` after `f1a3c5e7b9d2` (single head). OpenAPI tags and summaries, SDK `foundation_models` / `finetuning`, MCP read tools `list_foundation_models`, `list_finetune_jobs`, web tab "Fine-tuning" in Models (en+es, HelpTips <= 320), docs en+es `api/finetune`.

## Dependencies
No new server dependency. Training script lazy-imports torch, transformers, peft, trl, bitsandbytes, datasets on the GPU agent only (Apache-2.0 / MIT, installed by the agent operator; versions not pinned by this repo). Missing libs yield coded `finetune_dependency_missing`.

## Integration notes for DLTRAIN
Thin seam `finetune/submit.py: JobSubmitter.submit(AgentJob(command, env, resources, inputs))`. Default `DbJobSubmitter` creates a `Job` row (kind `agent_command`, queue `agent`). The agent must run the command, stream `@@FT {json}` lines to `service.record_progress`, and post `out/result.json` to `record_result` / `record_failure` (keyed by finetune job id). Swap via `set_submitter`.

## Owner decisions
- License levels shown but not blocking except non-commercial ack. Cap value 3/month. Hosted fine-tuning supports OpenAI-compatible protocol only.

## Not done / not verified
- Per owner "haz las pruebas al final": NO VPS run, no pytest/tsc/vitest/ruff executed. Only ast.parse, JSON load and control-char checks passed.
- Tests written (unrun): `services/api/tests/test_finetune.py`, SDK and MCP additions, and `apps/web/src/components/finetune/FinetunePanel.test.tsx` (badges + non-commercial ack, per-mode form, job progress + comparison).
- Agent-side GPU training path is untested on real hardware. Agent failure codes now have en+es strings in errors.json: `service.failure_error` builds literal-coded ApiErrors (raised when registering a failed job), so test_error_codes sees raise sites. No docs/revamp edits were made.
