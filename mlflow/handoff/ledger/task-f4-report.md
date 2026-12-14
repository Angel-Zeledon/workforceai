# F4: Spanish hyperparameter tooltips

Branch `feat/studio-v2-f4` (worktree `.worktrees/sv2-f4`), base `c8e6b851`.
Commit: `60c54a8e`. Nothing was pushed or merged.

## What was built

- **Source of the text.** `describe_model` builds `ParameterCard`s in
  `packages/engine/pycaret/api/catalogue.py`. They hold docstring prose (`long_description`/`description`),
  `valid_range` (`param_ranges.py`) and effect notes (`param_knowledge.py`). `list_steps()` builds the
  step params. The web renders model params in `ParameterField` → `ParameterHelp`, inside `InfoTooltip`
  (from `AlgorithmCard`). It renders step param hints inline in `StepConfigPanel` (`p.description`).
- **Catalogue** `hyperparams` (`apps/web/src/i18n/locales/{en,es}/hyperparams.json`) has these keys:
  - `models.<task>.<model_id>.<param>.what | validRange | effect.{increase,decrease,on,off,text,condition,options.<value>}`
  - `steps.<step_id>.<param>.description`
- **Generator** `apps/web/scripts/gen_hyperparams_i18n.py`. Run it from the repo root with
  `uv run python apps/web/scripts/gen_hyperparams_i18n.py`, or add `--check` for CI. It writes the
  English file from the engine. It fills the Spanish file from the translation memory
  `apps/web/scripts/hyperparams.es-memory.json` (English sentence → Spanish), so a sentence shared by
  many models is translated once. New sentences enter the memory as `""` and the run exits 1.
  - Models this environment does not list are kept. These are the xgboost, lightgbm and catboost
    models, which are in no extra. `--prune` drops them. To refresh them, run
    `uv pip install xgboost lightgbm catboost`, then `uv run --no-sync`.
- **Web** `src/i18n/hyperparams.ts` provides `useHyperparamLocalizer()`, `localizeParam()`,
  `modelParamKey()` and `stepParamKey()`.
  - English always returns the server card unchanged.
  - Other languages overlay the catalogue field by field and fall back to the server English per
    field and per option.
- **Wiring.**
  - `ParameterField` gets a `helpKey` prop, which `AlgorithmCard` passes.
  - `StepConfigPanel` localises the step hints.

## Coverage

There are 697 model parameters and 15 step parameters across 5 tasks, 120 models and 11 steps. They
hold 775 distinct English sentences (about 102k characters), all translated.

- The 111 range/condition templates were translated by hand.
- The prose was split across 4 parallel translator agents that shared the guide glossary.
- A token check confirmed that every identifier, `None`/`True`/`False` and every number survived the
  translation.
- "por defecto" was normalised to "predeterminado/a" where it is an adjective.

## Tests

- New tests:
  - `src/i18n/hyperparams.test.ts` (7): en→es parity listing the missing keys, no orphan Spanish
    keys, coverage, and `localizeParam` fallbacks.
  - `src/components/hyperparamHelp.i18n.test.tsx` (4): the tooltip shows the server English in `en`
    and the catalogue Spanish in `es`, a missing key falls back to English, and step hints are
    localised.
- Re-run and green: ParameterField, StepConfigPanel, i18n, AlgorithmsStep (+forecast), AlgorithmTuning,
  algorithms/studio/experiments i18n, PipelineStudio and NewExperiment.
- `npm run typecheck`, eslint on the touched files, ruff and `--check` are clean.

## Deviations and concerns

1. **The namespace is not in `resources.ts`.** The two files are about 570 kB raw, and English never
   reads its file. Registering the namespace would have added about 100 kB gzip to every user's main
   bundle. Instead, the Spanish file is a lazy chunk of about 50 kB gzip, loaded the first time a
   Spanish view needs help. That keeps the main bundle +3 kB. Typed keys add nothing for these
   dynamic ids. Parity is enforced by the dedicated test, not by `i18n.test.tsx`.
2. **The Spanish text is shown whenever its key exists.** If a library upgrade rewrites a docstring,
   the Spanish stays on the old wording until someone regenerates the files. `--check` catches the
   drift.
3. **Engine quirks were found and left alone.**
   - One `valid_range` reads "None, a number number, or other forms".
   - A few docstring sentences are truncated or broken at the source ("Takes one of", "Valid values
     for … are").
   - These were translated as they are.
4. **Possible glossary additions:** inlier (kept as is), tag (kept as is), Forecaster → Pronosticador,
   sparsity → dispersión (sparsity).
5. **The dev venv was resynced** with the documented task extras (sktime, pyod). xgboost, lightgbm and
   catboost were installed only temporarily to generate their entries and were then removed by
   `uv sync`.

## Fix round 1 (commit `9a688254`, base `60c54a8e`)

- **CI drift check.** `.github/workflows/test.yml` now runs
  `uv run python apps/web/scripts/gen_hyperparams_i18n.py --check` in the engine `test` job, after
  `pytest engine`.
  - It runs on one cell only (ubuntu, Python 3.12). Docstrings come from the lockfile-pinned extras,
    and the LF checkout matches the generator's LF output.
  - It fails when an engine parameter or sentence has no Spanish entry, or when the en/es catalogues
    or the memory differ from what was committed.
  - I checked that it passes locally in the plain synced env, without xgboost, lightgbm or catboost:
    the generator keeps their committed entries.
- **Engine bug.** `param_ranges._interval_in_context` returns "a number" for an unbounded real
  interval. `ap.preference` and `dummy.constant` now read "None, a number, or other forms".
  - The Spanish for it is in the memory ("None, un número u otras formas").
  - The old sentence was pruned.
  - Regression test: `test_unbounded_real_interval_beside_other_forms_reads_once` in
    `packages/engine/tests/test_param_help.py`.
- **Spanish.** All 10 corrections from the review table are applied in the memory and regenerated:
  learning_rate "por un factor de", "equilibrio", "Es lo correcto", "costo-complejidad mínimo",
  "Fuerza", "estimadores base", "pasabajos", the two condition phrasings, and "El valor predeterminado
  es 50".
- **Release notes.** The F4 line now names the CI check. A `FIXED` line for the range text was added
  under Fixed.
- **Verified.**
  - `test_param_help.py`: 20 passed.
  - `hyperparams.test.ts` and `hyperparamHelp.i18n.test.tsx`: 11 passed.
  - `npm run typecheck`, ruff and `--check` are clean, and the workflow YAML parses.
