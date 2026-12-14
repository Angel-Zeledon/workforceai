---
name: product-positioning-ds-mle
description: mymlflow must give data engineers, data scientists, data analysts, ML engineers and agentic engineers everything they need, tightly unified and easy (owner 2026-12-13)
metadata:
  node_type: memory
  type: project
  originSessionId: 97765a5b-93ee-4036-9c5e-b04e04cefeb2
  modified: 2026-12-09T21:25:55.802Z
---

Owner decision, 2026-12-09: "tenemos que mantener ser plataforma para cientifico de datos o ml engineers". It came up when the owner questioned "Mi tienda" (the wave 9 store dashboard and narrated report): "no se para que esa feature en un laboratorio de ml".

The storeboard branch (feat/studio-v2-storeboard) was dropped and not merged.

Owner ambition, same day: "quiero ser la mezcla de todos, tener lo que todos tienen como labs de ml y ser el mejor en ello, el mas completo". The target is feature parity with the union of ML platforms, plus being best-in-class. Owner, again on 2026-12-09: "no quiero ser un diferenciador, quiero tener todo lo que los grandes tienen". The strategy is to cover everything the big platforms have, not to compete by being different. Push to main only after the whole parity roadmap is implemented and green. A gap analysis was launched into research/dsmle-gaps-2026-12-09/.

**Why:** the benchmarks are ML platforms: MLflow, Azure ML, SageMaker, Vertex AI, Databricks, W&B, DataRobot, Dataiku. None of them ships a generic store BI dashboard.

**How to apply:**
- Judge every new feature by the question: does it serve a data scientist or ML engineer, in experiment, train, evaluate, deploy, monitor or govern?
- Business-facing pieces are fine only when they apply models, such as predictions, decisions or uplift. They are not fine as BI.
- Connectors exist to feed data to models.

Update, 2026-12-13: the owner widened the scope, in a message to the enterprise agent (feat/studio-v2-enterprise), to all three profiles: data engineer, data scientist and ML engineer. In their words, "lo que haga la app más completa": nothing is cut for positioning. Data engineering is now in scope: catalog and lineage, data contracts, streaming ingestion, backfills. Light BI is acceptable only where it closes the ML loop. Store dashboards stay dropped.

Update, 2026-12-13 (owner, in the main session: "si dale"): the data analyst profile and BI are now in scope too. This is the ANALYST wave: dashboard builder, SQL and visual queries, scheduled reports, pivots and exploration, visual prep flows, embed and share, one-click forecasts and cohorts. The goal is to replace subscriptions. The owner wants this coordinated from the main session, not from a sub-agent.

Related: [[business-model-license]], [[owner-preferences]], [[studio-v2-effort]]


Update, 2026-12-13 (owner): "necesito tener todo lo que un data engineer, un data scientist, un data analyst y un ml engineer y agentic engineer en la app, busquemos tapar cada hueco y dejar todo super unido y fácil en nuestro ecosistema". There are 5 personas: DE, DS, DA, MLE and agentic engineer (AI agents, tools, evals, guardrails). The goal is to close every gap. Cross-feature unity matters as much as features: shared lineage, one project view, consistent naming, easy hand-offs between personas.

Update, 2026-12-13 (owner): after persona wave 3, add science tools for chemists, physicists, statisticians and mathematicians. They are additive only, with no changes to existing flows. Plan: handoff/ledger/plan-after-int22.md.
