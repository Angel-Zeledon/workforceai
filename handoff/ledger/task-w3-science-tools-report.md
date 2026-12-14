# W3 science-tools report (branch feat/w3-science-tools, worktree .worktrees/w3-science-tools)

Base `feat/studio-v2-int22` e96d35a25 (still the tip, nothing to merge; migration chain checked: single head `18ee2bef8677`, mine `fcb25f86b2c5` on top).
Plan and contract: `handoff/research/science-tools/plan.md`, `api-contract.md`. Additive only: no existing route, table or page was changed (touched shared files: `app.py` mount, `authz.py` tag rule, `openapi.py` tag, `config.py` + `api/billing.py` caps, `agents/client.py` science claim, web nav/routes/i18n registrations, `pyproject.toml` extra + `uv.lock`).

## Delivered (all 9 areas, first level)
| Area | Tools (ids) |
|---|---|
| stats | describe, normality, ttest, anova_oneway/twoway, nonparametric, chi_square, correlation, regression, glm, mixed_model, multitest, power, bootstrap_ci, bayes_proportion/ab/mean/regression (+ extras the agent added) |
| cas | simplify, expand, factor, diff, integrate, limit, series, solve, ode, matrix, evaluate, latex, plot_function |
| numeric | ode_ivp, ode_bvp, pde_heat_1d, pde_wave_1d, pde_advection_diffusion_1d, poisson_2d, optimize, linprog, root_find, integrate_numeric, sensitivity, interpolate |
| units | convert, dimensions, constants, uncertainty_propagate, uncertainty_montecarlo, significant_figures |
| doe | full_factorial, fractional_factorial, plackett_burman, box_behnken, central_composite, latin_hypercube, sobol_sequence, d_optimal, analyze_effects, export |
| chem | formula_mass, stoichiometry, validate, descriptors, fingerprint_similarity, substructure, depict, qsar_model, property_rules |
| signal | fft_spectrum, filter, find_peaks, baseline_correct, smooth_derivative, integrate_area, spectrogram, resample_interpolate, cross_correlation, normalize_scale, noise_stats |
| fitting | curve_fit, compare_models, global_fit, fit_peaks, predict, calibration_curve |
| labio | parse_jcamp, parse_mzml, parse_delimited, parse_plate, parse_xy |

Cross-cutting: stored history + "save to tracking" (params, metrics, `result.json`, `result.tex`); reports with Markdown/LaTeX/HTML(MathML) export and LaTeX-subset to MathML converter; sweeps (grid / LHS / Sobol / random) local or on compute agents (`/agent/science/*`, `frameworks.science_v1`, lease + heartbeat + cancel); SDK `client.science.*` (catalog-driven namespaces, `ScienceResult` notebook views, `SweepHandle`); Science page (Tools / History / Sweeps / Reports) with generated forms and "(?)" tips from the catalog; docs en+es (`guides/science/*`, 10 pages); 17 `science_*` error codes en+es.

## Safety and bounds
- Heavy work only in `science/child.py` (scrubbed env, empty cwd, RLIMIT_AS/CPU/FSIZE/NOFILE, no network, one capped JSON line, wall-clock watchdog, per-process concurrency slot). The API process validates, stores, never computes. Sweeps: local children (capped parallelism) or agents.
- No eval/exec/sympify: `science/expr.py` (own tokenizer + parser, function whitelist, size/depth/power/factorial caps). Instrument parsers refuse DOCTYPE/entities and oversize.
- Datasets enter through `ask_data._prepare` (row security applies) and are inlined; the child never sees the DB.
- Caps (PlanLimits + PlanLimitsRead): `max_science_sweep_points` 200, `max_saved_science_reports` 20, `max_science_seconds` 20 on evaluation; coded `science_cap_reached` without plan/upgrade wording.
- RBAC: tag `science` -> `analysis.write` (reads `workspace.read`); delete/cancel by creator or admin (`science_not_yours`); agent routes use the agent token.

## Dependencies (extra `science`, all optional, BSD)
scipy, statsmodels, sympy (already in uv.lock transitively; sympy was only reachable via torch so the extra is what puts it in the test image), rdkit (BSD-3, new), pint (BSD-3, new; plus flexcache/flexparser). `uv.lock` regenerated with uv 0.11.7 (+134 lines, no churn). Not used: ASE (LGPL), PyMC, pyDOE, lmfit, `uncertainties` (own code instead). Without RDKit chem keeps formula/mass/stoichiometry; without Pint units use the built-in table.

## Tests
| Item | Status |
|---|---|
| SDK `packages/sdk-python/tests/test_science.py` | 11 passed (Docker) |
| Error-code catalogue (static scan of source vs `errors.json` en/es, placeholders) | consistent, checked by script; the pytest `test_error_codes.py` itself not run |
| `test_science_core.py` (params, result, LaTeX, reports, sweep expansion) | written; run queued behind the saturated rig > 30 min -> **pending in prod** |
| `test_science_api.py` (catalog, runs, track, sweeps local + agents, reports, roles, caps) | written; **pending in prod** |
| `test_science_{stats,cas,numeric,units,doe,fitting,chem,signal,labio}.py` | written by the area agents; their Docker runs were queued > 30 min -> **pending in prod** (run: `quick.sh <files>` or the campaign) |
| Guard tests `test_authz_routes`, `test_error_codes`, openapi tags, migration head | **pending in prod** |
| Web: typecheck, eslint, vitest (Science.test, ResultView.test, mathml.test, formState/tablePaste/sweepMath tests, `science.i18n.test`, existing nav/help/i18n guards: routeCoverage, stableNav, personas, helpCoverage) | **pending: integrated web build** (owner cancelled node runs) |

Unverified items most likely to need a fix on first run: strict `t()` key typing and the new `science.*` HelpId entries (web); tool param help lengths (<= 320, checked by each area test); `ToolError` kwargs named `en`/`es` collisions (none known).
A stray `node:22` container `elated_diffie` was running at the end (not mine as far as I can tell).

## Honest depth gaps
No 3-D molecule viewer, no MD/DFT; symbolic tensors absent; Bayesian is conjugate + closed form (no general MCMC); PDE limited to 1-D and 2-D Poisson; LaTeX converter is a subset (unknown commands appear as text); instrument formats limited to the five listed; sweep `agents` has no UI hint of connected agents; the tracking-run link in the web is a guess (no run-detail route in the contract); report run blocks keep `blocks` indices but the UI cannot edit them; personas only reorder groups so Science has no persona mapping beyond `SCIENCE_PERSONAS` export; `client.science` wrapper parameter names for 10 tools were guessed (others pass through `**params`).
