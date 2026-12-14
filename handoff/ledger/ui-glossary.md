# UI glossary (en + es)

One concept, one word; one word, one concept. Source of truth in code: `apps/web/src/i18n/glossary.ts` (tested by `glossary.test.ts`: the sidebar and the renamed page titles must use these words). Decided by the ui-review package under the owner's "decide with best judgment" rule; nav-personas fixed the first six.

## Nouns

| en | es | Means | Do not use for it |
|---|---|---|---|
| Recipe | Receta | What Pipeline Studio builds: preprocessing steps plus a model choice, before training | pipeline |
| Workflow | Flujo | A DAG of steps run on a schedule or a trigger (orchestration). Tip title: "Workflow (DAG)" | DAG pipeline |
| Model | Modelo | A trained artifact in the registry (AutoML, package, upload, fine-tune) | saved model, registered model |
| Endpoint | Endpoint | A model served for predictions at a stable address. "Deploy" stays the verb | deployment |
| Run | Ejecucion | One execution that trains or evaluates (AutoML, code, HPO, training job). Trials are the attempts inside a run | experiment run, job |
| Worker | Equipo de computo | A machine that executes work for the workspace | machine, compute agent |
| Agent | Agente | An AI agent (LLM with tools); never a worker | |
| Subscription | Suscripcion | A report or dashboard delivered on a schedule. Webhooks are "Registered webhooks" | scheduled report |
| Statistical tests | Pruebas estadisticas | The page of t-tests, ANOVA, regression, survival, forecasting | Analyses |
| Dataset | Conjunto de datos | A table the workspace can train on or query | |
| Data source | Fuente de datos | Where datasets come from (file, database, connector) | |

## Verbs

| Verb | Promise |
|---|---|
| New | Opens a flow that makes a thing from nothing ("New recipe"); the dialog's confirm button says Create |
| Add | Attaches something that already exists to a container (member, column, step) |
| Save | Keeps edits to what you are looking at |
| Apply | Uses settings now without keeping a new version |
| Delete | Destroys the thing and its data; always asks first, naming it |
| Remove | Detaches it from here; the thing survives |
| Revoke | Invalidates a key, token or link; always asks first |
| Archive | Hides from lists and new work; nothing is lost |
| Stop | Interrupts running work; asks first; "Stop" or "Cancel run", never a bare Cancel on a confirm button |
| Cancel | Closes a dialog without doing anything |
| Retry | Repeats the request that just failed (never "Try again") |

## Where it is applied

Nav and crumbs (nav-personas), plus page titles, subtitles, empty states, help tips and dialogs listed in `ui-review-findings.md` ("Fixed" and "Open").
