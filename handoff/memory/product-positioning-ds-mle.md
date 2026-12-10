---
name: product-positioning-ds-mle
description: mymlflow must stay a platform for data scientists and ML engineers; generic BI or e-commerce dashboards are out of scope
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

Related: [[business-model-license]], [[owner-preferences]], [[studio-v2-effort]]
