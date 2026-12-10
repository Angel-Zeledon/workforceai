# Security review: datadoctor (sv2-datadoctor, head da44a7e5 vs main)

Scope: `git diff main...HEAD -- services packages apps/web/src`.

## Authz
- `GET /data-sources/{id}/doctor` uses `_require_profile_access` (same as `/profile`: workspace membership; SQL-backed sources need the SQL role). Dismissal POST needs a writer; dismissal DELETE needs profile access and only touches the caller's own rows (`user_id` filter). Unknown task -> 422. `_get_source` is by id then workspace membership check, so no cross-tenant access.
- Cache (`data_doctor/cache.py`) is keyed by data_source_id + (stamp, target, task, version), bounded (256 sources x 8 variants), cleared on refresh/replace/delete. The cached base report is user-independent and dismissals are merged per user afterwards. OK.
- MCP `check_dataset` (`mlflow_es_mcp/server.py:604`): scope "read" added to TOOL_SCOPES, `read_only` annotation, goes through the caller's SDK key so server authz applies; output trimmed to 30 findings and a fixed field set (no `params`).

## Compute bounds
- Rows sampled to 100k (stratified by target for classification), columns capped at 200, 17 checks run under a 2.5 s budget checked between checks, one broken check cannot fail the report, per-user rate limit 60 / 5 min. Deterministic, no LLM, seeded sample.
- Caveats (SHOULD): the budget is not preemptive (one slow check, e.g. pairwise signals on 200 columns, can overrun); `read_source_frame` reads the whole table before sampling (same as the existing profile path; SQL drivers keep their row cap).

## Raw data exposure
- No dataframe rows are returned. But some findings embed individual raw cell values, untruncated:
  - `bad_dates`: up to 5 unparseable values per column in `params.examples` (3 per column returned) and the first one is pasted into `message` (`_example`), from `_unparseable_dates` / `_mostly_dates_with_junk`. A free-text column heuristically seen as "mostly dates" can put arbitrary text (names, emails, notes) there.
  - class labels in `params.classes` and in `fixes[].params.classes` (up to 5), and `'{majority class}'` in the imbalance sentence.
  The `message` field is returned by the MCP tool, so those cell values reach the LLM; viewers also get them in the REST report. Class labels are low risk (the profile already exposes class counts); free-text cell values are the concern.

## MUST items
1. `services/api/pycaret_server/data_doctor/checks.py:659,673` (and the use at `:566-570`, `_example` at `:642`): truncate each example value (e.g. 40 chars, strip control chars) and only emit examples for columns where the value is short/date-like; do not put raw cell values into `message` that the MCP tool returns. At minimum drop `message` examples from the MCP output (`packages/mcp-server/mlflow_es_mcp/server.py:604` uses `message`, `why`) or sanitise them there. Add a test with a long text value.

## SHOULD
- Dismissal `key` is not validated against a real finding key and rows per user are unbounded; cap count per user/source.
- Make the time budget enforceable inside the heavier checks (check `time.monotonic()` per column batch).
- `check_dataset` MCP tests were never verified on the VPS (31 failures in the package are an environment issue per the report); re-run before merge.

VERDICT: FIX
