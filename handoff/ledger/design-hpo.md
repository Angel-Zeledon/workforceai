# Design note: hyperparameter optimization (HPO) studies (WAVE12-HPO)

Branch feat/studio-v2-hpo (base int20 dc771df7). Tests run at the end on the integrated branch (owner override).

## What exists (checked) and what we extend

- Engine `Experiment.tune_model` (`packages/engine/pycaret/core/supervised.py`): random / grid (sklearn searches) and
  `optuna` (TPE only, `core/optuna_search.py`). Space = registry `tune_grid` / `tune_distribution` or `custom_grid`.
  No pruning, no constraints, no resume, one process.
- Server: `tuning_limits.py` (limits), `POST /runs/{run}/trials/{trial}/tune` (the Tune button: n_iter + optimize,
  always random), orchestrator `_run_action` (re-loads data, refits the experiment, runs the verb, stores a follow-on
  Trial), pipeline "Algorithms" step with optuna. Compute agents (`agents/`, `api/compute_agents.py`) only run
  Run/Trial jobs.
- Jobs + worker (`worker.py`, `register_handler`), `llm_extract` as the template of a feature with its own table, job
  handler, API, SDK and MCP tool.

We keep the engine verb and the Tune button untouched (existing tests). New work lives next to them:

1. Engine `pycaret.core.hpo` (pure python, optuna optional): search space spec, samplers, pruners, ask/tell `Study`,
   Pareto, importance, tabular objective with fold and iteration reporting, `Experiment.hpo_prepare/hpo_fit`.
2. Server `pycaret_server.hpo`: tables `hpo_studies`, `hpo_trials`; service (ask / report / tell / best / analysis);
   runner (job kind `hpo_study`); REST `api/hpo.py`; training of the best config as a follow-on trial.
3. SDK `client.hpo`, MCP read tools, web pages (study list, new-study dialog from a trial, study detail), en+es.

## Study model

`HpoStudy`: workspace, project, kind (`model` = tune the model of a trial; `external` = driven by anything that can
launch a job with hyperparameters and read back a metric), status (`created`, `queued`, `running`, `completed`,
`failed`, `cancelled`), stop_reason (`max_trials`, `timeout`, `cancelled`, `exhausted`, `error`), `spec` JSON, the
source run/trial, counters are derived from trials. `HpoTrial`: number (unique per study), state (`running`,
`complete`, `pruned`, `fail`), params, values (list: one per objective), metrics (secondary values such as
`latency_ms`, `model_size_mb`, `fit_time_s`), intermediate (`{step: value}`), feasible flag, duration, worker label.

`spec` (validated, size-capped, the same shape in UI, REST and SDK):

```
objectives:  [{metric, direction: maximize|minimize}]        1..3 (more than 1 = Pareto front, NSGA-II or TPE)
constraints: [{metric, op: "<="|">=", value}]                 metric = any trial metric (latency_ms, model_size_mb...)
space:       [{name, type: float|int|categorical|bool, low, high, log, step, choices, when:{param, in:[..]}}]
sampler:     {name: random|grid|tpe|cmaes|nsga2, seed, grid_points}
pruner:      {name: none|median|percentile|asha|hyperband|threshold, ...knobs}
budget:      {max_trials, timeout_s, parallelism}
cv:          {folds}                       (model studies)
resource:    cv_folds | iterations         (what a report step means for pruning)
```

Conditional parameters: `when: {param: "kernel", in: ["rbf","poly"]}`; a parameter is sampled only when its parent was
sampled and has one of the values; parents must come earlier in the list (validated, no cycles).

Defaults per algorithm come from the engine registry (`tune_distribution` ranges, else `tune_grid` choices) converted
to the same JSON space and shown, editable, in the dialog (`GET .../optimization/space`).

## Algorithms (own orchestration, optuna only as the search backend, MIT)

- random, grid: native python (work without optuna). Grid = cartesian product of the active params (float/int ranges
  discretised to `grid_points`, default 5; conditional branches enumerated); refused above the engine grid limit.
- tpe (Bayesian), cmaes, nsga2: optuna samplers. Each `ask` rebuilds an in-memory optuna study from the stored trials
  (finished ones as complete/pruned trials, running ones as running = constant liar for parallel workers), seeded with
  `seed + number`. The database is the single source of truth, so a study can be resumed, shared by several workers or
  continued after a restart. Infeasible trials (constraints) are fed to the sampler with a penalised value so it moves
  away from them; they are never reported as best.
- cmaes needs the `cmaes` package (MIT) and numeric params, categorical ones are sampled independently by optuna.

## Pruning (own implementation, pure python, deterministic, no optuna coupling)

median, percentile, asha (successive halving, asynchronous), hyperband (asha brackets, trials spread over the
brackets), threshold. Direction aware. Model studies report either per CV fold (running mean after fold k) or per
iteration (resource `iterations`: warm-start estimators such as gradient boosting, random forests, HistGB and MLP are
trained in chunks on fold 0 and scored on its validation part; a pruned trial stops early). xgboost / lightgbm /
catboost wrappers have no incremental API here, so they prune per CV fold only.

## Execution, parallelism, resume

- Job kind `hpo_study` (worker handler, or in-process executor like other jobs): loads data once, builds the objective
  and runs `parallelism` threads, each looping ask -> evaluate -> tell until budget, timeout or cancel.
- Any other process can drive a study through REST `ask` / `report` / `tell` (this is how compute agents, scripts and
  custom training jobs take part, in parallel). `report` returns `should_prune`.
- Thin interface for custom training (DLTRAIN integration point): `hpo.interface.TrialLauncher` with
  `launch(params) -> handle`, `poll(handle) -> {state, intermediates, metrics, value}`, `cancel(handle)`. DLTRAIN
  implements it with "start custom job with env HPO_PARAMS", we ship a callable-based launcher and the SDK helper
  `client.hpo.optimize(study_id, fn)`.
- Resume: `POST .../resume` (more trials and/or time). Trials stuck `running` past a stale window are failed on resume.
  Cancel stops asking; running trials finish.

## Results

Trials table, optimization history (value and running best per trial), parallel coordinates, parameter importance
(optuna fANOVA-like evaluator, falls back to a rank-correlation estimate), Pareto front, best feasible trial, intermediate curves.
Best config -> `POST .../train-best`: queues a trial action `hpo_fit` on the source run that fits the model with the
best params and stores a normal follow-on trial (kind `tuned`, `_best_params`, `_hpo_study_id`) that registers like any other.

## Limits (evaluation account caps, `PlanLimits`)

`max_hpo_trials_per_study` (50), `max_hpo_parallelism` (2), `max_hpo_active_studies` (2), `max_hpo_studies` (20).
Hard server ceilings regardless of plan: 500 trials, 3600 s per start, 8 parameters... (see `hpo/limits.py`).
No licence ("no plans") wording: errors say ask for a licence.

## Not built / noted

- Pipeline Studio "Algorithms" step keeps its own optuna options (unchanged).
- GPU / distributed trials: via the ask/tell interface only.
- Multi-fidelity by data subsample: not offered.
