# Design: governed metric definitions (WAVE9-METRICS, 2026-12-08)

Branch feat/studio-v2-metrics (worktree sv2-metrics, from int20 1a8672bb). Finding BA-P12 (biz-audit-packs.md): "ask your data" and drivers compute "sales" differently (gross vs net, cancelled included, tax), so two people asking "sales last month" get two numbers.

## How real businesses do it
A small semantic / metric layer (dbt Semantic Layer, Looker measures, Cube, Power BI measures): a named metric = aggregation + column/expression + default filters + time column, owned by someone, approved before it is "the" number; dashboards, chat and API read the same definition. Evidence in the audit: a semantic layer lifts LLM answer accuracy 17-23 points (arXiv 2604.25149; dbt 2026). The LLM only reads definitions; humans own them.

## What we build
Workspace > Settings > "Metric definitions" (admin and editor write, all members read).

Definition = identity (slug, data source, owner) + versions. A version holds:
- name, synonyms en/es, description, unit (money/count/percent/other) + currency, time column, owner;
- aggregation: sum | count | count_distinct | avg | ratio (of two other metrics of the same source);
- expression (sum, avg): from a small safe grammar: column names (quoted when they contain spaces), numbers, + - * /, parentheses, abs(), coalesce(x, 0), max(x, y), min(x, y). Parsed by our own parser, evaluated vectorised in pandas; no eval, no SQL, columns must exist and be numeric, <= 300 chars, <= 12 columns, depth <= 8. count_distinct names one column; count counts rows;
- default filters: the Ask-your-data filter grammar (column, op, value; AND, <= 8), e.g. counts_as_sale eq true, status not_in [cancelled, refunded].

Status per version: draft | approved | superseded. Only workspace admins/owners approve. Editing a draft changes it in place; editing an approved metric creates version N+1 as a draft while version N stays in force until N+1 is approved (then N becomes superseded). Approving a ratio needs both components approved. Delete (archive): drafts by writers, approved ones by admins. Audit events metrics.create / metrics.edit / metrics.approve / metrics.archive / metrics.suggest (record_event, with version and slug; no values).

Seeds: `POST /data-sources/{id}/metric-definitions/suggest` (idempotent) reads the columns, uses the customer-pack column detection (amount / tax / shipping / refund / status / counts_as_sale / order id / customer / date / currency) and creates drafts "Net sales", "Orders", "Customers", "Average order value" with the filters that exclude cancelled / test orders. The Settings page calls it once when a source has no definition yet. Seeds are drafts: nothing changes in answers until an admin approves.

## Use
- Ask your data: before planning, the question is matched (accent-insensitive whole phrase) against names and synonyms of APPROVED metrics of the data source. The planner prompt receives the approved definitions as read-only context and a rule "to answer with a defined metric use {"fn": "metric", "metric": "<slug>"}". New DSL aggregation `metric` (validated against the approved catalogue; unknown slug = coded error), run by our executor: filters + expression + aggregation (grouped too; ratio = sum(num)/sum(den) per group). If a matched metric is not used after the retry, we accept the ad-hoc plan and flag it. Every turn stores `metric_info = {used:[{slug,name,version,approved_by,...}], adhoc, matched}`; the UI shows "Using definition: Net sales v2 (approved by Ana)" or "No approved definition: computed ad hoc from the columns (check the numbers)". The LLM never creates, edits or approves a definition (no route reachable from the LLM path; definitions are only data in the prompt).
- Drivers: config key `metric_definition` (slug) replaces `metric`; we derive hidden columns (`__m_value`, `__m_den`) honouring filters and map to the existing sum / count / ratio engine (avg = sum / non-null count; count_distinct is not supported there and is not listed in the picker). Result carries `metric_definition` {slug, version, name}. The picker lists approved, drivers-compatible metrics.
- API (tag `metrics`): list/get/create/patch/approve/delete, suggest, plus `metric_definition` on drivers; MCP read tools `list_metric_definitions`, `get_metric_definition`.

## Data model (migration chained after f1a3c5e7b9d2)
`metric_definitions` (workspace, data_source CASCADE, slug unique per workspace+source, name, owner_id, created_by, archived_at, seeded) and `metric_versions` (definition CASCADE, version, status, spec JSON, note, created_by, approved_by, approved_at). `data_chat_turns.metric_info` JSON null.

## What we do not build
No raw SQL, no cross-source joins, no ratio of ratios, no cost-based or per-user variants, no metric-level permissions, no automatic approval, no LLM-proposed definitions, no dashboards. Builder UI measure picker is not extended (API accepts the metric aggregation). Count_distinct and avg not offered in Drivers.
