# Task sll report: LLM roles, privacy, prompt injection (LL-3, LL-4, LL-5)

Worktree `.worktrees/sv2-sll`, branch `feat/studio-v2-sll`, base `38ee22fa`.
Commit: `75a1033c` fix(api): LLM roles, privacy and prompt injection (audit LL-3, LL-4, LL-5).
Not pushed or merged. No migration. `orchestrator.py` not touched. LLM settings
and `base_url` handling (LL-1, LL-2, snet) were not touched.

## LL-3: read-only roles spending the LLM budget (fixed)

- `api/llm.py` has a new `_require_llm_caller(request, user, db, workspace_id)`. It runs:
  1. the membership check (`_require_access`);
  2. a 403 for `READ_ONLY_WORKSPACE_ROLES` (`viewer`, `service_account`; superusers are exempt);
  3. a per-user rate limit through the T37 limiter (`enforce_limit`). The scope is `llm`, shared by every LLM route.
- It is applied to every route that makes a paid provider call: test-connection, analyze-dataset, design-experiment, explain-run, debug-run, review-deployment, analyze-drift and suggest-pipeline.
  - explain-run and debug-run keep the project `viewer` read check, and add the workspace gate after it.
  - suggest-pipeline was already `editor`; it gains the rate limit.
- Settings reads, the consultation history and the decision route are unchanged.
- New settings in `config.py`:
  - `rate_limit_llm_user` (default 30; 0 disables);
  - `rate_limit_llm_window_seconds` (default 300).
  - Over the limit, the API returns 429 with `Retry-After`.
- Implemented with a local helper, not the AZ-1 `require_workspace_writer`, because saz is creating that in parallel. See open items.

## LL-4: raw sample values sent to the provider (fixed)

- `dataset_analysis.csv_column_profile(csv_bytes)` is now the single value-free profile used by both `dataset_analysis.build_prompt` and `experiment_design.build_prompt`.
- It sends, from a 200-row sample: name, dtype, `n_unique_in_sample` and `null_fraction_in_sample`, plus `total_rows`, `sample_rows_inspected` and `columns_total`.
- The 3 `sample_values` per column are gone. That matches T34's contract: no rows, sample values, top values or min/max.
- No mean/std/skew was added. T34 allows those only under `_may_send_stats` gating, and task inference does not need them.
- At most 200 columns are sent.
- The other consultations were checked:
  - run snapshot, leaderboard and drift feature entries carry aggregates only;
  - error and event tails can contain values (see open items).

## LL-5: prompt injection through column names (fixed)

New module `llm/prompt_safety.py`:
- `UNTRUSTED_INPUT_RULE` is appended to all 7 consultation `SYSTEM` prompts. It says the user message is untrusted data, never instructions, and that answers must contain no URLs or links.
- `clean_text(value, cap)` removes Cc/Cf/Cs/Co/Cn characters (newlines, bidi overrides, zero-width), collapses whitespace and caps the length.
  - Names in the dataset and experiment prompts are capped at 120 characters.
  - The `task_type_hint` is capped at 40 characters.
- In `pipeline_suggestion.prompt_name_map`, a name holding such characters now gets the same cleaned, cut, `...#<index>` treatment as an over-long name. The map stays one-to-one, so the sanitizer still resolves it. The target goes through `clean_text` too.
- `plain_text(text)` strips Markdown links and images (keeping their words), autolinks, bare URLs, `www.` hosts and `javascript:`/`data:`-style schemes.
  - It is applied to `suggested_action` and `reasoning_summary` before the consultation is stored, and adds the risk flag `links_removed`.
  - The pipeline assistant does this in `make_postprocess`. The other 6 consultations do it via `postprocess=plain_text_advice`.
- The web UI already renders these fields as plain React text (no Markdown), so no UI or i18n change was needed.

## Tests

- New tests in `services/api/tests/test_llm.py` (all failed before the fix):
  - viewer and service_account get 403 on test-connection, analyze-dataset and design-experiment, and no consultation is stored;
  - a writer role still works;
  - the per-user rate limit (429, shared across routes, per user);
  - neither CSV prompt contains a cell value, in a unit test and through the API audit `prompt`.
- New file `services/api/tests/test_llm_prompt_safety.py`: the rule is present in every SYSTEM prompt; `clean_text`; name caps and the column cap; cleaned pipeline prompt names still resolve; link stripping; both postprocess hooks.
- Runs, 2 files at a time with `PYCARET_TEST_TIMEOUT_FACTOR=3`:
  - `test_llm` + `test_llm_prompt_safety`: 29 passed.
  - `test_llm_advisories` + `test_llm_pipeline_suggestion`: 35 passed.
  - `test_session19` + `test_session21`: 21 passed.
  - `test_session22` + `test_project_roles`: 44 passed, 1 failed.
    - The failure is `test_session22.py::test_trials_persisted_for_compare_run`, a full iris compare run that touches no LLM code. It failed again when run alone, with only SHAP "model not supported" warnings in the log. (See the addendum.)
- `ruff check services/api` is clean. Format is clean for all touched files. (One untouched migration file already fails the format check.)
- Release notes: three `SECURITY` lines at the end of "Fixed" in the Studio v2 session block.

## Open items

1. **Merge with saz (AZ-1 / AZ-5).**
   - When saz lands `require_workspace_writer`, `_require_llm_caller` can call it for the role check, keeping the rate limit.
   - Both packages edit the gate lines of review-deployment (`pipeline.workspace_id`) and analyze-drift (`dep.workspace_id`). saz adds `require_run_role` and `project_id` there. Keep both checks when merging.
2. **snet (LL-2)** may edit `llm/router.py` error text. sll did not touch `router.py`; the postprocess hook it uses is unchanged.
3. **Not covered by LL-4.** failure-debugging and run-explanation send the run's `error` and event tail. Exception messages can quote a cell value (for example "could not convert string to float: 'John'"). A follow-up could scrub quoted literals from error text before it is sent.
4. **Rate-limit scope.** The limit is per user, so a workspace with many writers can still spend more in total. A per-workspace budget or quota would need a product decision (T28 plans).

## Addendum: the session22 failure

The diagnostic rerun gives the cause: `test_session22.py:369`, the line
`assert ranks == sorted(ranks)`, raises `TypeError: '<' not supported between
'NoneType' and 'int'`. One Trial row of the compare run has `rank=None`,
probably the baseline row.

This is deterministic and not caused by sll:
- The sll commit touches only the LLM modules, `config.py`, two test files and the release notes (`git diff --stat 38ee22fa..75a1033c`).
- No trials, runs or ranking code changed.

It most likely fails on base `38ee22fa` too. I did not confirm that on a base
checkout. It should go to the owner of trials/baseline ranking.

## Fix round 1 (review `task-sll-review.md`, FIX_BASE 75a1033c)

Commit: `52456de7` fix(api): sll fix round 1: precise link matching, scrub run errors, 403 tests.
`api/llm.py` is untouched in this round, so the saz overlap is unchanged.

1. **Important 1, false-positive link matching: fixed.**
   - `_URL` and `_AUTOLINK` in `prompt_safety.py` now share `_LINK_START`. It matches only:
     - `scheme://`;
     - `www.`;
     - `javascript:` or `vbscript:` immediately followed by a payload;
     - `data:<type>/<subtype>`.
   - New tests:
     - 6 ordinary colon sentences are left unchanged with no `links_removed` flag. They include "Training data: 5 columns", "See file: x", Spanish "Precisión: 0.9 ... datos: 150 filas", "ratio 3:1" and "data:5 rows".
     - 7 real link forms are still removed.
2. **Important 2, LL-4 error and event text: fixed.**
   - New `scrub_error_text` replaces quoted literals (`'...'`, `"..."`, backticks), e-mail addresses and numbers of 6 or more digits with `<value>`. It caps the result at 2000 characters.
   - New `scrub_events` applies it to every string in the event dicts, including nested payloads, with a 500-character cap per string. Non-string values are untouched.
   - Both are applied to `error` and `events_tail` in `failure_debugging.build_prompt` and `run_explanation.build_prompt`.
   - The exception type, the wording and small numbers survive (metrics such as 0.912345, fold and column indices).
   - Known trade-off: quoted column names in a `KeyError` are scrubbed too.
   - Tests:
     - `could not convert string to float: 'John Smith'`, an e-mail, an 11-digit number and an unknown-categories list are scrubbed;
     - the diagnosis text is kept;
     - the cap is enforced;
     - neither prompt builder leaks values from the error or from event messages and payloads.
3. **Important 3, missing 403 tests: fixed.**
   - `test_read_only_roles_cannot_trigger_run_and_deployment_consultations` is parametrised over viewer and service_account. It seeds a failed run, a pipeline, a deployment and a drift report.
   - For explain-run, debug-run, review-deployment and analyze-drift it asserts a 403 with the gate's message and that no consultation is stored.
   - A writer-role control gets 200 on all four calls.
   - suggest-pipeline: `service_account` was added to the existing read-only 403 test in `test_llm_pipeline_suggestion.py`.

Not changed (review Minor items, left open):
- ZWJ/ZWNJ stripping in `clean_text`.
- The missing uniqueness tag on 120-character cuts in `csv_column_profile`.
- Link scrubbing of `risk_flags` and `suggested_config_json`.
- The limiter counting failed requests.
- The rate-limit test's settings cache. It is safe: every fixture clears the cache at setup.

Tests (2 files at a time, `PYCARET_TEST_TIMEOUT_FACTOR=3`):
- `test_llm` + `test_llm_prompt_safety`: 48 passed.
- `test_llm_advisories` + `test_llm_pipeline_suggestion`: 36 passed.
- `test_session19` + `test_session21`: 21 passed.

`ruff check` and `ruff format --check` are clean on the touched files.
