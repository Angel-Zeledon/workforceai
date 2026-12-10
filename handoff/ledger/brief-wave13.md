# WAVE 13 (2026-12-09) — DS/MLE parity roadmap, batch 3 — common brief
Read LEDGER/brief-wave11.md fully (goal, LICENSING hard rules, "check what exists and extend", conventions) — all apply.
Also read C:\Users\Jahir\Documents\mymlflow\research\dsmle-gaps-2026-12-09\inventory.md (what we have, with evidence)
and competitors-a.md / competitors-b.md (what parity means). Base: feat/studio-v2-int20 at dc771df7.
Parallel branches you must not duplicate: wave11 featstore (feature store), genaiops (prompt registry, tracing, LLM
eval on traces, gateway), dataval (validation suites, dataset versions, lineage graph), dltrain (custom code jobs,
DL flavors, GPU image/helm GPU pool, distributed, environments, external model import), finetune (model catalog,
fine-tuning), labeling. Wave10: valreport, reasoncodes (per-row reasons), fairness2. If you need one of those, define a
thin interface and note it for integration.
TESTS AT THE END (owner): do NOT submit any VPS run. Write thorough tests (pytest + vitest), run only local static checks
(ast.parse, json.load of locales, no control chars), commit, write LEDGER/task-<name>-report.md and STOP.

Also parallel (wave12): tracksrv (tracking API/compat/compare/Reports), hpo (sweeps), serving (runtime/autoscaling/streaming), monitor2 (monitoring, per-row SHAP, error analysis, RAI scorecard), pipedag (DAG pipelines, triggers, scheduler leader lock, CI/CD). Do not duplicate them.
