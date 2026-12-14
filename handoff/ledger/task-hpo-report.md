# Task report: hyperparameter optimization (WAVE12-HPO)

Branch `feat/studio-v2-hpo` (worktree `.worktrees/sv2-hpo`, from int20 `dc771df7`). Commits: `de091aae` (engine), `d31cdf9c` (server, SDK, MCP), `7a0644a0` (web, docs, release notes). Design note: `design-hpo.md` (same folder). Nothing pushed or deployed.

## What was built

- Engine `pycaret.core.hpo`: stateless ask/tell studies (spec + trial records in, next candidate out), so studies resume and workers share one.
  - Samplers: random, grid (conditional branches, `grid_points`), Bayesian TPE (optuna, constant liar when parallel), CMA-ES (`cmaes` direct, deterministic replay).
  - Pruners: median, percentile, ASHA, Hyperband, threshold (pure python, direction aware).
  - Search space: float / int / categorical / bool, log scale, step, conditional parameters (`when`).
  - Objectives with direction, constraints (`fit_time_s`, `latency_ms`, `model_size_mb`), up to 3 objectives with Pareto front, history, parallel coordinates, fANOVA importance (optuna, rank fallback).
  - `TabularObjective`: CV objective that reports per fold or per warm-start iteration (boosting / NN), measures time, latency, size.
  - `Experiment.hpo_prepare` / `hpo_fit` / `hpo_default_space`; orchestrator action `hpo_fit` trains the best configuration as a new trial (register as usual).
- Server: tables `hpo_studies`, `hpo_trials` (migration `a7d3b1c9e5f2`, down `f1a3c5e7b9d2`), service (ask / report / tell / prune / stale sweep / resume), runner (job kind `hpo_study`, `parallelism` threads, give-up breaker, cancel), REST router (tag `optimization`), caps, demo restrictions, errors `hpo_*` en+es.
- Custom training jobs (DLTRAIN): thin interface `pycaret.core.hpo.interface` (`TrialLauncher`: launch, poll, cancel; `register_launcher`; `run_launched_trial`). A study created with `launcher={kind, config}` is run by the server through it; otherwise any job runs REST ask / report / tell. DLTRAIN only needs to register a launcher for its job kind.
- SDK `client.optimization` (create, get, list, trials, analysis, best, importance, cancel, resume, delete, train_best, ask, report, tell, `optimize(study_id, fn)` loop, `TrialPruned`).
- MCP read tools `list_optimization_studies`, `get_optimization_study` (scope read).
- Web (en+es): Optimization list + new study form (editable space with conditional parameters, sampler, pruner, goal, limit, budget; defaults come from the model registry), study page (best settings, importance, history, trials, Pareto, resume, stop, train best, delete), "Optimize settings" in the model page Improve menu, 3 help tips (<= 320 chars), routes/titles/crumbs.
- Caps: `PlanLimits` `max_hpo_trials_per_study` 50, `max_hpo_parallelism` 2, `max_hpo_active_studies` 2, `max_hpo_studies` 20 (evaluation defaults; none when billing is off), hard ceilings 500 trials / 6 h / 16 workers. Errors say "ask sales@mlflow.es for a license".
- Docs `docs/api/optimization.md` + `.es.md`, ADR in `DECISIONS.md`, release notes entry.

## New dependency

- `cmaes>=0.11`, MIT, in the engine `tuning` extra (python >= 3.11). `optuna` was already present (MIT). No lockfile regeneration was done.

## Tests (written; owner override: run at the end)

- Engine `packages/engine/tests/test_hpo.py` (about 100 tests). I ran this one locally: 99 passed, 2 skipped.
- NOT run: `services/api/tests/test_hpo_api.py`, SDK tests in `test_resources.py`, MCP `test_tools.py`, web `Optimization.test.tsx`, and the existing suites touched indirectly (`test_error_codes.py`, `test_public_api.py`, demo route test, `catalogues.test.ts`, `routeCoverage.test.ts`, `App.routing.test.tsx`, help tip length test).
- Local static checks only: `ast.parse` of all changed .py, JSON loads and en/es key parity for the touched locale files (0 differences), no control characters.

## Things to watch in the integrated run

- Single alembic head: `a7d3b1c9e5f2` re-chains after `f1a3c5e7b9d2`; other branches adding migrations need a re-chain.
- `resources.ts` (new `hpo` namespace), `demo.py` (RESTRICTED_ROUTES), `PlanLimits`, `PlanLimitsRead`, `routes.ts`, `App.tsx`, `help/runs.json`, `TrialDetail.tsx` are shared files likely to conflict.
- `test_hpo_api.py` assumes the world's run gets `snapshot={"task": ...}` (helper sets it) and monkeypatches `runner.build_objective` and `limits.plans._workspace_limits`; adjust if names differ. The train-best test patches `_build_action_spec_from_trial`, `_check_action_quota`, `_submit_action` in `api/runs.py` and passes `db=` as keyword; verify those signatures.
- `hpo/runner.py` builds the objective with `_build_action_spec_from_trial(run, trial, action="hpo", ...)`; confirm the action name is accepted there (`hpo` may need adding to its allowed actions) and that `get_orchestrator().prepare_action` is reachable in the worker.
- Server `weights`: errors `hpo_no_launcher`, `hpo_data_unavailable`, `hpo_failed`, `hpo_no_trial_succeeded` are stored on the study, not raised; they are whitelisted in `tests/_error_codes.py` and have en+es strings.

## Honest limits

- xgboost / lightgbm / catboost are pruned per CV fold only; per-iteration pruning uses warm-start estimators.
- Compute agents take part through ask / report / tell, not a native agent job type.
- The Algorithms step and the existing Tune dialog are unchanged (no regression risk, but two ways to tune).
- No NSGA-II (design note mentions it; dropped). Multi-objective uses TPE or random, no pruning.
- Charts are simple SVG and tables (no parallel-coordinates plot in the UI yet; the data is in `analysis`). Curves are returned by the API but not drawn.
- Studies run on server threads in the API/worker process; no distributed execution of model studies.

---

# Update after coordinator round 2 (commit `252fb22e`, branch `feat/studio-v2-hpo`, worktree clean)

## DONE

- (3) NSGA-II restored: sampler `nsga2` (optuna, MIT, no new dependency). Optuna keeps generations in a trial attribute, so the rebuilt study restores `NSGAIISampler:generation` per stored trial (stateless, resumable). Works for 1 to 3 goals; multi-objective studies default to it. Engine tests added (2 passed locally: listed and valid, evolves toward the front, same history gives same answer). It had been dropped only for lack of time, not for a blocker.
- (4) `_build_action_spec_from_trial(action="hpo")` verified: `action` is a free string, nothing whitelists it, and `prepare_action` does not dispatch on it. Same path as `calibrate`.
- (5) Native compute-agent job type `hpo_worker`: `agents/hpo_service.py` (claim descriptor, job-scoped ask/report/tell/finish, heartbeat cancel, sweep of lost agents, last finish settles the study), agent side `agents/hpo_worker.py` (downloads data, fits the model recipe locally, builds the objective, loops ask/evaluate/tell, uploads numbers only), `client.process_job` dispatches on kind, protocol routes `/agent/jobs/{id}/hpo/ask|trials/{t}/report|trials/{t}/tell|finish`, `POST .../optimization-studies` accepts `agent_id` (one job per parallel slot, `queue="agent"`), `hpo_worker_lost` / `hpo_agent_needs_model` strings en+es. Model studies only.
- (2, server half) Algorithms-step tuning on the new engine: `tuning.method = "hpo"` (keys `sampler`, `pruner`, `space`, `seed`, `n_trials`, `timeout`, `folds`) validated in `model_selection` (also listed in `tuning_methods()`), run in both the server trial path (`orchestrator`) and the agent path (`agents/runner`) through `hpo/inline.py`. Existing tests asserting the method list updated.
- (6) Reverted my edits under `docs/revamp/` (DECISIONS.md, release_notes_pycaret4.md) to the int20 version. Texts are below.
- Tests written this round (not run): `test_hpo_agent.py`, `test_hpo_inline.py` (one marked slow), updated `test_task30_optuna_tuning.py`, `test_hpo_api.py` (nsga2 in sampler list).

## NOT DONE

- (1) UI plots: parallel coordinates, learning curves, Pareto scatter. Only the history line, importance bars and trial tables exist (data is in `GET .../analysis`). No new vitest for plots.
- (2, web half) The Tune dialog (`TrialActionDialog.tsx`) and the Algorithms-step UI are unchanged: no editable ranges / TPE / pruning there yet, and no "train best when finished" option. Users reach the new engine through "Optimize settings" on the model page and through the Optimization page; the API already accepts `tuning.method="hpo"`, only the controls are missing.
- Web UI does not yet offer "run on a compute agent" or the NSGA-II hint beyond the sampler list (sampler list comes from the options endpoint, so nsga2 appears automatically; help text updated).
- Nothing from this round was run: all server, SDK, MCP and web tests are unrun. Engine: `test_hpo.py` ran earlier (99 passed, 2 skipped) plus the 2 NSGA-II tests.
- Possible follow-ups seen: external (non-model) studies cannot use the agent worker; agent `hpo_worker` loses trials of a cancelled study only after the 15 min stale sweep.

## Release-note text (for whoever owns docs/revamp, since I may not edit it)

- `ADDED`, `DEPS` — Hyperparameter optimization studies. New engine package `pycaret.core.hpo` (stateless ask/tell, resumable, shareable by several workers): random, grid, Bayesian TPE and NSGA-II (optuna, MIT) and CMA-ES (`cmaes>=0.11`, MIT, in the `tuning` extra); median, percentile, ASHA, Hyperband, threshold early stopping for CV folds and warm-start iterations; spaces with float / int / choice / bool, log scale and conditional parameters; constraints on fit time, prediction time and model size; up to three goals with Pareto front; history, parallel coordinates data, fANOVA importance. Tables `hpo_studies`, `hpo_trials` (migration `a7d3b1c9e5f2`). REST under `/projects/{id}/optimization-studies`, `/optimization-studies/{id}`, `/optimization-trials/{id}/report|tell`. Model studies run as a `hpo_study` job or on a compute agent (`hpo_worker` jobs); external studies and custom training jobs use ask/report/tell or a registered launcher (`pycaret.core.hpo.interface`). New action `hpo_fit` trains the best configuration. Algorithms-step tuning gains `method: "hpo"`. Caps `PlanLimits.max_hpo_trials_per_study` 50, `max_hpo_parallelism` 2, `max_hpo_active_studies` 2, `max_hpo_studies` 20; ceilings 500 trials / 6 h / 16 workers. SDK `client.optimization`, MCP `list_optimization_studies` / `get_optimization_study`, web Optimization pages en+es, `hpo_*` errors en+es.
- ADR (2026-12-09, hyperparameter studies): optuna is the search backend (MIT, already optional); CMA-ES uses `cmaes` directly with deterministic replay because optuna's CMA-ES keeps state in trial attributes; pruners are pure python because optuna's Hyperband is storage-coupled; NSGA-II restores generation attributes on a rebuilt study; studies are a pure function of spec + stored trials so they resume and parallelise through the database.

---

## Session 2026-12-09 (Mac)

Worktree `.worktrees/sv2-hpo`, branch `feat/studio-v2-hpo`. Commits: `8165dad2a` (Algorithms step), `260a8d5e2` (charts + Tune dialog), plus a docs/report commit. Web only; nothing pushed. Checks run: `tsc --noEmit -p tsconfig.app.json` (clean, using a temporary symlink to the main checkout's node_modules, removed), `eslint` on every touched file (clean), JSON load and en/es key parity (0 differences), HelpTip bodies <= 320 chars asserted, no control bytes. No vitest run (owner rule: one campaign at the end).

### Built

1. Charts (`apps/web/src/pages/HpoCharts.tsx`, pure transforms in `hpoPlots.ts`), on the study page:
   - Progress: all trials as dots (limit-breakers in another colour) plus a step line of the best so far (Plotly).
   - Learning curves from `analysis.curves` (Plotly; stopped-early trials dotted; hidden when no trial reported).
   - Pareto front for 2 or 3 goals (Plotly; front vs other trials, third goal as colour).
   - Parallel coordinates: hand-drawn SVG, because the repo bundles `plotly.js-basic-dist` which has no `parcoords`. One axis per setting plus the result, log axes follow the study space, categorical axes evenly spaced, best trial green, stopped-early dotted; the SVG scrolls horizontally on a 375 px screen (96 px per axis).
   - Param importance already existed (accessible bars); it now has a HelpTip.
   - Charts use the existing `PlotlyFigure` wrapper (dark re-colouring, text summary, named figure) and Tailwind `dark:` classes for the SVG. No new dependency.
   - Fixed `HpoAnalysis` types to the real API shape (`curves[].steps` map, `parallel.rows[].params`).
2. Tune dialog (`TrialActionDialog.tsx`): with a workspace and project it asks `GET .../optimization-defaults`; when supported it shows goal, number of trials, search method, early stop, creates an optimization study (`source_trial_id`, model default space, 1 trial at a time) and navigates to the study page. The old `trialTune` random search remains only as fallback for models the engine reports unsupported (other task types) or when no project is known; no duplicated path for supported models. `TrialDetail` passes the ids.
3. Algorithms step (`AlgorithmTuning.tsx`): the "Bayesian" option is replaced by "Smart search" (`tuning.method = "hpo"`) with trials, timeout, folds, search method (tpe, random, cmaes, nsga2) and early stop (median, percentile, asha, hyperband) and HelpTips. A stored `method: "optuna"` still renders as "Bayesian" so old pipelines show correctly. `AlgorithmCard` checks `tuning_methods` for `hpo`. Sampler/pruner lists are static (`components/hpoChoices.ts`); the server validates them and returns coded errors.
4. Strings en+es: `hpo.json` (`plots.*`, `tune.*`), `experiments.json` (smart search, samplers, pruners), `runs.json` (`tuneHint`), `help/runs.json` new tips `hpoPareto`, `hpoCurves`, `hpoParallel`, `hpoImportance`, `hpoSmart` (all <= 320 chars). Sampler/pruner/constraint tips existed.
5. Tests written (not run): `pages/hpoPlots.test.ts` (history, curves, Pareto split/figure with 2 and 3 goals, parallel model: axes kinds, linear/log, categories, missing values, best direction, one/zero trials, axis ends), `pages/HpoCharts.test.tsx` (figures, empty states, dark theme layout, SVG scroll wrapper and theme classes), `Optimization.test.tsx` (study page draws parallel / curves / Pareto; Plotly and ResizeObserver stubbed), `TrialActionDialog.test.tsx` (study creation payload, goal direction, unsupported fallback, no-project fallback; router + hpoApi mock added), `AlgorithmTuning.test.tsx` and `algorithms.i18n.test.tsx` rewritten for smart search.
6. Docs en+es: `docs/api/optimization.md` / `.es.md` gain "where you start a search" and "charts" sections.

### Not done / to verify in the integrated run

- Vitest never ran: expect small fixes (e.g. the `figure` accessible-name query in `Optimization.test.tsx`, `userEvent.selectOptions` label queries).
- Compute-agent option and "train best when finished" are still not in the Tune dialog or Algorithms step (study page has "Train best settings").
- The Algorithms step has no editable space/ranges (the server accepts `tuning.space`; no UI).
- Multi-objective Pareto chart is Plotly scatter; no 3D view.
- Not run in a browser, so visual 375 px / dark checks are by construction, not seen.

### Seams / decisions

- Shared files touched: `api/types.ts` (`TuningMethod` + `hpo`, `TuningConfig.sampler/pruner`, `HpoAnalysis` shape), `AlgorithmCard.tsx`, `TrialDetail.tsx` (two props), locale files. Likely merge conflicts with other branches editing `experiments.json` / `runs.json`.
- Decision for the owner: "Smart search" replaces the "Bayesian" radio for new selections (old `optuna` data still displayed). The server still accepts `optuna`.
- New deps: none. New env vars: none. Migrations: none (head stays `a7d3b1c9e5f2`).

### Follow-up (same session): the three "not done" items

Commits `c3f7ebd1d` plus a fix and a docs commit. Checks now run in Docker per the new owner rule: `git archive HEAD | docker run node:22 ... npm ci && tsc -b --noEmit` and `eslint src/components src/pages` (clean; one old warning), `ast.parse` in `python:3.12-slim`. (Earlier in this session I ran node/tsc/eslint on the host before the rule arrived; nothing since.) Vitest still not run.

- **Editable search ranges** (`components/HpoSpaceEditor.tsx`, rules in `hpoSpace.ts`): per setting From / To, log scale, choices, with inline en+es errors (missing number, From >= To, whole-number bounds, log needs > 0, >= 2 distinct choices, duplicate/empty name, "only when" must point earlier) and `aria-invalid`. Three uses: Optimization form (free editing; the old ParamRow was moved here, no duplicate), Tune dialog (`rangesOnly`: names/types fixed, ranges editable, a setting can be left out), Algorithms step (Smart search, collapsible "Search ranges", stored as `tuning.space`, "Use the model's own ranges" resets, settings fixed by hand are not offered). Submit is disabled while invalid; the Algorithms step blocks Train with `algorithms.step.reasonSpace`.
- **Server** (needed by the UI): `GET /describe/models/{id}` now returns `hpo_space`; `POST /optimization-studies` accepts `train_best` (stored only for a model study with one goal); `train_best_of()` is shared by the endpoint and by `hpo/runner._finish`, which queues the fit when the study completes and only logs a warning if it cannot (never fails the study). Tests added in `test_hpo_api.py` (two).
- **Compute agent**: Tune dialog and Optimization form embed the existing `ComputeTargetPicker` (sends `agent_id`; shown only when the workspace has agents). Not in the Algorithms step: there the trial itself already runs where the pipeline's Train step sends it.
- **Train best when finished**: checkbox in Tune dialog and Optimization form (hidden for several goals), not in the Algorithms step (inline tuning already refits the best settings).
- Strings en+es (`hpo.json`, `experiments.json`), help tips `hpoLogScale`, `hpoTrainBest`, `hpoRanges` (<= 320 chars), docs en+es.
- Tests written (not run): `hpoSpace.test.ts`, `HpoSpaceEditor.test.tsx`, `AlgorithmTuning.test.tsx` (ranges), `AlgorithmsStep.space.test.ts`, `TrialActionDialog.test.tsx` (ranges + agent + train payload, invalid blocks, no option for several goals).
- Open: `hpo_space` for models without registry space is `[]` so no ranges block shows; `ComputeTargetPicker` copy ("Where to train") is reused as is; no migration, no new dependency.

## Branch tests (Docker) 2026-12-09
Branch runs cancelled; covered by campaign c1. (hpo-ci1 was OOM-killed, exit 137; hpo-py1 never started; no fixes made.)
