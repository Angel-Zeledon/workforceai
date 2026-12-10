# Security review: drivers (feat/studio-v2-drivers)

Static read only, no tests run. Files: api/drivers.py, drivers/{analysis,digest,narrative}.py, migration d6a4c8e1f3b5, config.py, demo.py, scheduler.py.

## LLM stays advisory, aggregates only (OK)
- The prompt carries only `facts()` (narrative.py:95-127): totals plus top 5 segments, formatted numbers and segment labels (column value text, `clean_text` capped 160/80). No raw rows go to the provider. Provider = the workspace's own key via LLMRouter; route gated by `_require_llm_caller` (writer role + shared LLM rate limit), api/drivers.py:276. Segment labels are cell values, so category values (e.g. a customer name used as a dimension) can reach the provider; cardinality is capped at 50 and min_support 1% by default, so only aggregated groups, consistent with "aggregates only".
- Injection from column values: `UNTRUSTED_INPUT_RULE` appended (narrative.py:223); output must be JSON sentences, `plain_text` strips links, every digit sequence must be in the facts (numbers cannot be invented), at most 6 sentences x 320 chars, fallback to template (narrative.py:264-284). Residual: non-numeric prose is free, so a poisoned cell value could steer wording. Acceptable because it is advisory and link-free; the caution sentence is always appended.

## Saved summaries and email
- Recipients: `normalise_delivery` requires ids in `recipients.eligible` (verified workspace members), cap `pred_max_recipients`, re-resolved at send time (`recipients.resolve`, digest.py:182). No free-form addresses. OK.
- Email HTML: `render_html` escapes paragraphs/heading; subject whitespace-collapsed and capped (mailer.py:120). OK.
- Writes need `require_workspace_writer` (create/patch/delete/run-now); source must be in the same workspace (drivers.py:351); creator identity re-checked each run (`_check_owner`, incl. SQL role); re-enable takes over ownership; auto-pause after 5 failures; failure mail only to owner once. Demo: create/patch/run-now restricted (demo.py). Good.

## Scheduler abuse / resource caps
- 10 digests per workspace, daily/weekly/monthly only, `max_instances=1`, `coalesce`, run-now 10 per 600 s per user, analysis 30 per 60 s per user, 1M row cap, 20 s analysis deadline, cardinality 50, depth 3, dims 8. Reasonable. Gaps (non-blocking): no cap on total digests across workspaces, so many workspaces firing at 08:00 all run in the scheduler pool; source is fully read before the 1M-row check (drivers.py:117-135, digest.py:136-142); jobs of deleted workspaces/sources stay registered and no-op (fire() returns, digest.py:271).

## Authz
- Analyze/schema: `_get_source` = member + SQL role for SQL kinds (drivers.py:105-114). Good.
- Cross-workspace: digest routes derive workspace from the digest row and call `_require_access`/`require_workspace_writer`; no IDOR found.
- GAP: `GET /driver-digests/{id}` and `GET /workspaces/{id}/driver-digests` (drivers.py:296-314) require only membership and return `latest` (segment labels and sums computed from the source) without the SQL-source role check that `_get_source` applies to analyze. A viewer-level member who cannot query a database connection can read aggregates of it; the same applies to email recipients (digest.py:182) and to `run-now` (drivers.py:439-459, no `_get_source`).

## Migration
- Single head (down_revision c5f1a8d3e7b9 is the current head on main), creates one table with FK cascade and 3 indexes, symmetric downgrade, server defaults for booleans. Safe, no data touched.

## MUST
1. services/api/pycaret_server/api/drivers.py:296-314 (list_digests, get_digest) and :439 (run_now): for digests whose data source kind is in `SQL_SOURCE_KINDS`, apply the same `_require_sql_role` as `_get_source` (or omit `latest` and `delivery` for members without it); add a test with a viewer on a SQL-source digest.

## SHOULD (non-blocking)
- drivers/narrative.py:179-186 template sentences and digest.py:187 put raw cell values into emails without `plain_text`; run labels through `plain_text` so a planted "https://..." value does not become a link-like phishing line in a platform email.
- unschedule jobs when the workspace or data source is deleted.

VERDICT: FIX
