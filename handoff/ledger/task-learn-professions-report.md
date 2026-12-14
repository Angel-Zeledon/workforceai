# task: learn profession tracks (branch feat/learn-professions, base 837c916c6)

Three courses in apps/learn/content/courses (en + es, dsmle format, checkpoint per lesson, no quizzes):
- data-engineer: 9 modules, 10 lessons + 2 coming-soon placeholders
- data-scientist: 9 modules, 13 lessons + 1 placeholder
- data-analyst: 8 modules, 13 lessons + 2 placeholders
Every lesson: task walkthrough with real screen labels, checkpoint, "If you come from..." (DE: Airflow, dbt, Fivetran, Great Expectations, Feast, Spark/Databricks; DS: Jupyter, scikit-learn, MLflow, W&B, SageMaker/Vertex; DA: Excel, Power BI, Tableau, Metabase, Looker).
Notebook lesson covers both browser notebooks (JupyterLite, limits from locale strings) and notebook servers (VS Code/SSH, idle stop), with when to use each.
Mapping file: apps/learn/content/tracks-coverage.md (feature -> lessons, placeholders -> where to fill).

Verification: UI labels cross-checked against web i18n en/es; docs and theory slugs resolve; no plan/upgrade/PyCaret/GitHub wording.
Docker runs: learn-prof-1 failed at `npm run lint` (next lint not available in the installed Next; unrelated to content; typecheck passed before it).
learn-prof-2: typecheck, check-shared, catalogs, build all EXIT 0; new course routes prerendered.
Note: `npm run lint` is broken on the base for apps/learn (pre-existing), needs a separate fix.
