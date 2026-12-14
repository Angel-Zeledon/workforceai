# LLMEXTRACT report: submitted llmx-py1 and llmx-ci1, awaiting controller

Branch feat/studio-v2-llmextract, head 0d9d1924 (from INT18 3882a865). Design: design-llmextract.md (same folder).
Nothing was run locally; no test results exist yet.

## Built
- Backend: pycaret_server/llm_extract/{core,runner}.py, api/llm_extract.py (tag llm-extract), model LLMExtractJob, migration f1c8a3d5b7e2 (down e4b7a2c9d1f6, reversible), worker handler "llm_extract", settings extract_*, app mount and OpenAPI tag.
- Flow: options -> preview (20 rows, token estimate, accuracy vs true label column) -> start (budget_tokens + confirm_privacy) -> batch job (checkpoints, pause on budget / daily cap / provider error, cancel, resume, one active job per workspace, 5000-row cap) -> new Dataset version with added columns, confidence and undetermined flag.
- Safety: router with redact=True (prompt and answer not stored), cells sent as JSON data with server ids, PII masking on by default, strict validation (labels/enum exact, number/date coerced or null, links stripped, formula prefix neutralised), source hash checked between preview and run, writes under /llm/ (demo blocked), viewers 403, jobs visible to creator and admins only, provider config.allow_data_sharing=false closes the feature.
- Errors: 21 extract_* codes in en+es errors.json.
- Web: LabelExtractPanel (new "Label & extract" tab in data profile), helpers + vitest, 6 HelpTips, en+es copy.
- Docs: apps/site guides/data/label-and-extract.mdx en+es (stamped), added to nav. No MCP tool (ask-data and copilot have none).

## Submitted
- llmx-py1: test_llm_extract.py, test_error_codes.py, test_public_api.py
- llmx-ci1: ALL (tsc, eslint, vitest)

## Not verified / decisions
- All of it unrun: expect possible small fixes (timing of job polling in tests, budget numbers in the pause test, ruff/eslint style).
- Tokens are estimates (router returns no usage); no money cost shown.
- Output version is activated immediately (additive columns); a later refresh of a database/link source drops them (documented).
- allow_data_sharing is a new convention inside LLMProviderSetting.config, no UI toggle yet.
- Workspace concurrency is DB-based (one queued/running job; stale after 15 min).
