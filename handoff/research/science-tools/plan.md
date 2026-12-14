# Science tools: plan (wave 3, package `science-tools`, 2026-12-14)

Owner ask: add tools for chemists, physicists, statisticians and mathematicians, additive only
(no existing flow changes), covering every candidate area of plan-after-int22.md ("After wave 3").
Rules: clean-room, permissive licenses only, deps optional (extra `science`), en+es, "(?)" tips,
coded errors, OpenAPI tag, RBAC matrix, evaluation caps, heavy work off the API process,
no eval/exec on user input.

## Principles

1. One generic engine, many tools. Every tool is a typed function `run(params) -> result` listed in a
   catalog (id, area, bilingual title/summary, typed parameters with bilingual (?) help, example).
   The API and the web page are generated from the catalog; adding a tool never touches routes or UI.
2. Never unbounded in the API process. The API validates and stores; computation runs in a child
   process (`python -E -s science/child.py`): scrubbed env, empty cwd, address-space/CPU limits, no
   network, one capped JSON line out, wall-clock watchdog, bounded concurrency slot. Sweeps run many
   such children (local, capped) or are leased by the user's compute agents (`/agent/science/*`).
3. No `eval`/`exec`/`sympy.sympify`/`parse_expr` on user text. Formulas go through our own tokenizer +
   precedence parser (`science/expr.py`) with a function whitelist, size/depth caps and exponent guards,
   producing SymPy objects directly. Numeric callables come from `sympy.lambdify` over those objects.
4. Result envelope (JSON only, finite numbers): blocks of `table`, `scalars`, `plot`, `equation`
   (LaTeX + MathML), `text`, `molecule`; plus `metrics` (floats, for tracking) and `warnings`.
5. Results are savable: stored `ScienceRun` rows (history), "save to tracking" (a tracking run with
   params, metrics and `result.json` / `result.tex`), and report blocks (reproducible LaTeX/HTML/MD).

## Areas, libraries, licenses

| Area (id) | What we build | Library (license) | In uv.lock |
|---|---|---|---|
| stats | descriptive summary, normality, t-tests (1/2-sample, paired, Welch), ANOVA (one/two-way) + Tukey, chi-square, Fisher, Mann-Whitney / Wilcoxon / Kruskal, correlation (Pearson/Spearman/Kendall), OLS / WLS / logistic / Poisson / GLM, mixed models (random intercept/slope), multiple-testing correction, power / sample size, bootstrap CI, Bayesian (beta-binomial, normal-normal, A/B, Bayesian linear regression, credible intervals) | SciPy (BSD-3), statsmodels (BSD-3), patsy (BSD-2) | yes |
| cas | symbolic: simplify, expand, factor, diff, integrate, limit, series, solve, ODE (dsolve), matrix ops (det, inverse, eigen), LaTeX + MathML rendering | SymPy (BSD-3) | yes |
| numeric | ODE initial value (solve_ivp), boundary value (solve_bvp), PDE 1-D (heat / wave / advection-diffusion, method of lines) and 2-D Poisson/Laplace, optimization (unconstrained, bounded, constrained, LP), root finding, quadrature | SciPy | yes |
| units | unit conversion and dimensional analysis (built-in SI table + prefixes; Pint (BSD-3) optional fallback for rare units), uncertainty propagation (linear GUM with SymPy derivatives, and Monte Carlo) | own code; Pint optional; `uncertainties` (BSD-3) not needed | no (optional) |
| doe | full / fractional factorial, Plackett-Burman-style screening via Hadamard, Box-Behnken, central composite, Latin hypercube, Sobol, effects analysis + response-surface fit | own code on NumPy/SciPy (`scipy.stats.qmc`); pyDOE is BSD-3 but not needed | yes |
| chem | SMILES validation/canonical, formula, molar mass, descriptors (Crippen logP, TPSA, HBD/HBA, rotors, rings), Lipinski/Veber flags, Morgan fingerprints, Tanimoto similarity, substructure (SMARTS), 2-D depiction (SVG), property prediction (QSAR: fingerprints + scikit-learn, cross-validated), formula/stoichiometry fallback with no RDKit | RDKit (BSD-3) optional; scikit-learn (BSD-3) | no (optional) |
| signal | FFT/PSD (Welch), filtering (Butterworth, Savitzky-Golay), peak detection + widths/areas, baseline correction (asymmetric least squares), smoothing, derivative, integration, spectrogram, resampling | SciPy | yes |
| fitting | curve fitting with a model library (linear, polynomial, exponential, Gaussian, Lorentzian, pseudo-Voigt, Arrhenius, Michaelis-Menten, Hill, logistic, power law, decay + offset) and custom formulas, bounds, fixed parameters, confidence intervals, residuals, R2/AIC/BIC, model comparison | SciPy (lmfit BSD-3 is not needed) | yes |
| labio | instrument file import: JCAMP-DX (IR/NMR/UV/MS), mzML (spectra, TIC), delimited instrument exports with metadata headers (XRD, UV-Vis, DSC/TGA), plate-reader grids; safe (no entity expansion, size/entry caps) | stdlib | yes |
| reports | science reports with text, equation and result blocks; export to Markdown, LaTeX (.tex), HTML (MathML); LaTeX-subset to MathML for typed formulas | own code | n/a |
| sweeps | parameter sweeps (grid, list, Latin hypercube, Sobol) of any tool; run locally in bounded children or on the workspace compute agents (including pool nodes); per-point results, table + plot of an output metric | own code | n/a |

Not allowed and not used: ASE, GROMACS-style GPL/LGPL stacks, PyMC/Stan (heavy, left to notebooks), Mathematica/Maple bindings.

Extra `science` in `services/api/pyproject.toml`: `scipy`, `statsmodels`, `sympy`, `rdkit`, `pint`
(all BSD). SciPy/statsmodels/SymPy are already present transitively (engine); RDKit and Pint are the
only new ones and every tool degrades to a coded `science_missing_dependency` (names the extra) or
to a reduced mode (chem formula/mass without RDKit; units without Pint).

## Surface

- Backend `services/api/pycaret_server/science/`: `errors`, `params`, `result`, `expr`, `catalog`,
  `runner` + `child`, `tools/<area>.py`, `datasets` (rows from a dataset through row security),
  `service` (history, caps), `sweeps`, `reports`, `latex`, `tracking_save`, `agent_tasks`, `models`.
- API tag `science` (`api/science.py`) and `compute-agent` routes `/agent/science/*`.
- RBAC: tag default `analysis.write`; the catalog and reads are `workspace.read`.
- Caps (evaluation accounts): `max_science_sweep_points`, `max_saved_science_reports`,
  `science_seconds` (per tool run), shown in the page and in the coded error.
- SDK: `client.science.tools()`, `.run(tool, **params)`, `.sweep(...)`, `.save_to_tracking(...)`,
  `.report(...)`, typed helpers per area (`stats`, `cas`, ...).
- Web: nav item "Science" (Build group), page `/workspaces/:wsId/science` with an area rail and a
  generated panel per tool (form from the catalog with (?) tips, result blocks, save / track / add to
  report), Sweeps and Reports tabs. Math is rendered with native MathML (no new npm dependency).
- Docs en+es, one guide per area in `apps/site/content/docs/{en,es}/guides/science/`.

## Honest depth limits (first level, listed again in the report)

No interactive 3-D molecule viewer, no molecular dynamics/DFT, no symbolic tensor algebra, no
full Bayesian MCMC sampler (conjugate + grid + Metropolis only), PDE limited to 1-D and 2-D Poisson,
LaTeX-subset converter is not a TeX engine, instrument formats beyond the five listed are left to
notebooks.
