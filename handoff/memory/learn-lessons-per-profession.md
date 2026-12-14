---
name: learn-lessons-per-profession
description: As features finish, add learn lessons per profession (DE, DS, DA) on using the app for their job and how it maps to other software they know
metadata:
  type: feedback
---

Owner, 2026-12-13: "según vas creando y terminando vas metiendo a lo de las lessons de learning, según por profesión: data engineer, data scientist y data analyst. Más que nada de cómo usar la app para su trabajo y explicar similitudes entre otros softwares."

**Why:** learn (apps/learn) is how each profession onboards: practical "how to do your job here", not feature tours.

**How to apply:**
- Every time a feature batch is integrated, add or update lessons in the per-profession tracks (data engineer, data scientist, data analyst; MLE and agentic engineer can follow later).
- Each lesson shows how to do a real task in the app and includes a short "if you come from X" section with factual, descriptive comparisons. Examples: Airflow, dbt or Fivetran for DE; Jupyter, scikit-learn, MLflow or W&B for DS; Excel, Power BI, Tableau, Metabase or Looker for DA.
- Comparisons are clean-room: describe equivalents in our own words, and never copy those products' docs, text or screenshots.
- Lessons are en+es and follow the existing learn course format (checkpoints, no quizzes).
- Learn builds are tested in Docker.

Related: [[helptips-everywhere]], [[product-positioning-ds-mle]]
