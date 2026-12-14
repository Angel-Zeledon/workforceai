# Review: package sll (LL-3, LL-4, LL-5)

Worktree `sv2-sll`, commit 75a1033c, base 38ee22fa. Read-only review; nothing edited.

## Findings check

### LL-3 (read-only roles and rate limit): fixed, with minor gaps
- Every caller of the LLM router lives in `api/llm.py` (grep of `get_router`, `.consult(`, `.complete(` across `pycaret_server`). There are 8 paid routes: test-connection (`:289`), analyze-dataset (`:319`), design-experiment (`:381`), explain-run (`:442`), debug-run (`:515`), review-deployment (`:583`), analyze-drift (`:647`), suggest-pipeline (`:749`). All 8 call `_require_llm_caller`. The other routes (get/put/delete settings, record_decision, list/get consultations) never call a provider.
- `_require_llm_caller` (`:141`) denies `viewer` and `service_account` via `READ_ONLY_WORKSPACE_ROLES`. Superusers are exempt, consistent with `_require_access`.
- Rate limit bypass: none through another route. The scope `llm` and subject `user.id` are shared by all 8 routes. Remaining weaknesses:
  - The limiter is per process memory unless Redis is configured, so N workers allow N times the limit (same as every other T37 limit).
  - A user with several workspaces shares one bucket (acceptable).
  - The limiter runs before validation, so calls that fail later (404, 409 on run status, 400 no LLM configured) still use quota. Minor.
- Explain-run and debug-run keep the project `viewer` read check and add the workspace gate. Intended.

### LL-4 (cell values): fixed for the two reported consultations; error text is the open leak
- `dataset_analysis` and `experiment_design` share `csv_column_profile`: name, dtype, n_unique, null fraction, row counts. No values.
- All other consultation types checked:
  - run-explanation, failure-debugging: snapshot, leaderboard (metrics), `events_tail`, `error`.
  - deployment-risk-review: pipeline metadata, snapshot, leaderboard.
  - drift-analysis: feature drift scores and kinds, prediction drift, deployment counters.
  - pipeline-suggestion: already value-free (T34).
  - None builds values from the data itself, apart from `error` and `events_tail`.
- **Error/event text leak (report open item 3). Judgement: real, Low to Medium; do it in this package.**
  - Typical leaks: `could not convert string to float: 'John Smith'`, tracebacks and event messages quoting a cell or row. These occur exactly on failed runs, where users press "debug".
  - Egress is one or a few values per failed run, needs an explicit user action and a configured provider, so it is not Critical. But the audit contract is "no sample values", and the stored `prompt` is also readable by all consultation readers.
  - Fix: a `scrub_error_text()` helper in `prompt_safety`. It replaces quoted literals (`'...'`, `"..."`), long digit runs and emails with `<value>`, and caps length (about 2000 characters). Apply it in `failure_debugging.build_prompt` (`:97-99`) and `run_explanation.build_prompt` (`:106-111`) to `error` and to each events_tail `message`/`error`. Test with `could not convert string to float: 'John'`. Optional extra: per-workspace opt-in for sending error text.

### LL-5 (prompt injection): partly sound, one real defect
- Instruction separation: `UNTRUSTED_INPUT_RULE` is on all 7 SYSTEM prompts and tested. Defence in depth only.
- `clean_text` drops Cc/Cf/Cs/Co/Cn. It does not break Spanish or Latin names. I ran `Año`, `código_país`, `Ñandú`, combining accent (e + U+0301), CJK and Devanagari, and they pass unchanged.
- Side effects (Minor): Cf also covers ZWNJ/ZWJ and soft hyphen. `می‌خواهم` becomes `میخواهم`, a family emoji splits into three, and `a­b` becomes `ab`. In dataset-analysis and experiment-design nothing maps the model's answer back to real names, so a suggestion may name a column that does not exist verbatim. The 120-character cut in `csv_column_profile` has no uniqueness tag (pipeline-suggestion has one), so two long names sharing a prefix collide.
- `prompt_name_map`: cleaned names get the `...#<index>` tag, the map stays one-to-one and tests show resolution still works. Plain names are unchanged. Sound.
- **Link stripping is safe in direction but has a false-positive bug.** Verified by running it: `_URL` treats `data:`, `file:`, `ftp:` without `//` as schemes, case-insensitively. So `Training data: 5 columns are numeric` becomes `Training [link removed] 5 columns are numeric`, and `See file: x` becomes `See [link removed] x`, plus a spurious `links_removed` flag. "data:" is common in dataset advice. Fix: require `//` for http/https/ftp/file, and for data/javascript/vbscript require a payload (`javascript:\S`, `data:[a-z]+/`).
- Gaps (Low, because the UI renders plain text): bare domains, `mailto:`/`tel:`, `hxxp://`, reference-style link definitions (only the URL part goes), HTML `<a href>` (tag kept), nested parentheses in a link target leave a stray `)`. Only `suggested_action` and `reasoning_summary` are scrubbed; `risk_flags` and strings in `suggested_config_json` can still carry a URL.

## Overlap with package saz (exact places)

All in `services/api/pycaret_server/api/llm.py` (saz diff in `.worktrees/sv2-saz`). Keep both sides at each point.

1. **review_deployment**
   - Gate: sll `:583` `_require_llm_caller(request, user, db, pipeline.workspace_id)` replaces `_require_access(user, db, pipeline.workspace_id)`. saz keeps the `_require_access` line and replaces the next line (`origin_run = db.get(Run, ...)`) with `origin_run, origin_exp = _readable_origin_run(db, user, pipeline)`. Keep the sll gate, then saz's call.
   - Context end: sll adds `postprocess=plain_text_advice,` directly above `run_id=pipeline.origin_run_id,` (sll `:612`). saz replaces that `run_id=` line with `project_id=`, `experiment_id=`, `run_id=`. Adjacent hunks, will conflict. Result: `postprocess` plus saz's three fields.
2. **analyze_drift**
   - Gate: sll `:647` `_require_llm_caller(request, user, db, dep.workspace_id)` replaces `_require_access(user, db, dep.workspace_id)`. saz keeps that line and adds the `_readable_origin_run` block after `pipeline = db.get(...)`.
   - Context end: sll adds `postprocess=plain_text_advice,` after `output_schema=drift_analysis.OUTPUT_SCHEMA,` (sll `:704`); saz adds the `project_id/experiment_id/run_id` lines at the same spot. Keep all four.
3. Likely trivial context conflicts: saz's `_readable_origin_run` helper sits between `debug_run` and `review_deployment` (next to sll's `request: Request` parameter edits); imports (saz adds `Experiment` to the `db` import, sll edits other import lines); `config.py` (both add +4 lines near settings).
4. Once saz lands `require_workspace_writer`, it can replace the role check in `_require_llm_caller`, keeping the limiter.

## Issues

### Critical
None.

### Important
1. `llm/prompt_safety.py`, the `_URL` regex: `data:`/`file:`/`ftp:` without `//` mangle ordinary advice text (reproduced). Fix the regex and add a test with a sentence containing `data:`.
2. `llm/consultations/failure_debugging.py:97-99` and `run_explanation.py:106-111`: `error` and `events_tail` are sent unscrubbed and exception text quotes cell values, so LL-4 is not fully met. Scrub here, or record a tracked follow-up with an owner.
3. `tests/test_llm.py` (new LL-3 tests): only 3 of 8 routes have a read-only 403 test. Missing: explain-run, debug-run, review-deployment, analyze-drift, suggest-pipeline.

### Minor
1. `prompt_safety.clean_text`: strips ZWJ/ZWNJ and soft hyphen; breaks Persian/Indic names and emoji; no mapping back for the older consultations.
2. `dataset_analysis.csv_column_profile`: names cut at 120 characters can collide (no `#index` tag).
3. `plain_text`: `risk_flags` and `suggested_config_json` strings are not scrubbed; bare domains, `mailto:` and reference-style links are missed; nested parentheses leave `)`.
4. `api/llm.py:141-162`: the limiter hits before validation, so failed requests spend quota. Consider moving it just before `consult`.
5. No route-level test that `postprocess=plain_text_advice` is wired (only unit tests); no test with non-ASCII or Spanish names.
6. The rate-limit test sets an env var and clears the `get_settings` cache; confirm the cache is cleared again after the test so later tests do not see limit 2.

## Test quality
- Good: tests fail before the fix, use the real HTTP path, check that no consultation is stored on 403, history stays readable for viewers, a writer role still works, the limit is per user and shared across routes (test-connection included), the no-cell-value test checks both the builder output and the stored audit `prompt`, and the SYSTEM rule is parametrised over all 7 modules. Name cleaning, caps and the one-to-one name map are tested.
- Gaps: see Important 3 and Minor 5 to 6. No test would have caught the `data:` false positive.
- Test run: see the result line at the end of this file.

Test run result: I started `test_llm.py` + `test_llm_prompt_safety.py` but it had not finished when this review was written. I rely on the report (29 passed) and did not independently confirm it. Behaviour checks of `plain_text` and `clean_text` above were run directly.

Update: the test run finished afterwards: `test_llm.py` + `test_llm_prompt_safety.py` gave 29 passed (283 s), matching the report.
