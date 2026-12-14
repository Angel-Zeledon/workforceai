# F4 review: Spanish hyperparameter tooltips

Branch `feat/studio-v2-f4`, base c8e6b851, head 60c54a8e. Read-only review.
Verified: `npm run typecheck` clean; vitest `hyperparams.test.ts` (7) and `hyperparamHelp.i18n.test.tsx` (4) green; `npx vite build` run.

## Spec Compliance

1. Lazy loading: met.
   - `vite build` emits a separate `assets/hyperparams-*.js` chunk (241.9 kB raw, 49.7 kB gzip). The namespace is not in `resources.ts`, so the main bundle does not carry it.
   - The English file is imported only by tests and the generator.
   - Race: `useHyperparamLocalizer` returns the server card until the bundle is added. `getResource` returns undefined before that, so there is never a raw key. After the load, `bump()` re-creates the callback and the tooltip switches to Spanish. The test uses `waitFor`.
   - Language switch: `lng` is in the effect deps. en to es to en to es reuses the bundle via `hasResourceBundle`. In English the localizer returns the card untouched.
   - Failure: the `catch` removes the entry from `pending` and English stays. The next mount or language change retries. There is no visible error and no backoff, which is acceptable.
2. Fallback: met.
   - A missing key, a missing field and a missing option fall back to the server English, field by field (`localizeParam`).
   - Fields the server did not send are never added. English returns `param` by identity.
3. Spanish quality: good, see the table.
   - 1786 leaves; no key is missing and none is orphaned.
   - Numbers and identifiers were checked mechanically. The only numeric differences are trailing-period tokenisation artefacts, plus "5-fold" kept as "(5-fold)" in `rbfsvm.probability`, which is fine.
   - No vosotros or usted forms were found.
   - About 130 entries were read, across linear, trees, boosting, SVM, kNN, MLP, clustering, anomaly, time series and steps, and also all 80+ distinct range templates.
4. Generator: mostly met, see Issues.
   - Deterministic: `sort_keys` and a sorted memory. Documented in the module docstring. The English file is regenerated from the engine.
   - New sentences enter the memory as an empty string and the script exits 1.
5. Engine bug: located, see below.

## Strengths

- The lazy-load design is correct and cheap: a one-time chunk, shared promise, retry after failure, and no effect on English.
- Fallback is done per field, so a half-translated or stale entry never hides server text.
- A translation memory keyed by the English sentence means shared sentences (n_estimators, learning_rate, etc.) are consistent across models.
- The Spanish is natural Latin-American "tú" ("Consulta", "Ten en cuenta", "Déjalo en"). Identifiers and values are untouched. Terminology is consistent: sobreajuste/subajuste, tasa de aprendizaje, clúster, partición, "predeterminado" as an adjective.
- Range templates are handled well ("un entero ≥ 1 o una fracción en (0, 1]").
- Test coverage covers en verbatim, es, missing key and steps.

## Issues

### Critical
None.

### Important

1. **The parity test does not catch an engine change by itself.**
   - `hyperparams.test.ts` compares the committed `en` and `es` files. Both are produced by the same generator run, and `en` changes only when someone runs the generator.
   - A new engine param, or a sklearn docstring change, leaves the tests green until someone regenerates. The release note's claim (`docs/revamp/release_notes_pycaret4.md:61`) "fails while any engine text lacks a Spanish entry" is true only after regeneration.
   - `gen_hyperparams_i18n.py --check` is not referenced in any CI workflow, `package.json` script or Python test (grep of the repo found only the release note).
   - Fix: add a CI job or an npm script that runs `--check`. Alternatively, add an engine-side pytest that loads the committed en file and compares it with `describe_model` output.
2. **The generator output depends on the installed sklearn and other library versions** (docstrings), and on the optional libs for xgboost, lightgbm and catboost.
   - The `--check` run therefore needs the same extras and versions as the dev environment. This is documented, but the pinned versions are not.
   - Mitigation: state it in the CI job.
3. **Fixing the engine bug will break the committed catalogue until the memory is updated.**
   - The English sentence changes from "None, a number number, or other forms" to "None, a number, or other forms".
   - The memory is keyed by the English sentence, so the new sentence is empty and the parity test fails. The Spanish value "None, un número u otras formas" must be added in the same change.

### Minor

- `apps/web/scripts/gen_hyperparams_i18n.py` `_models`: a model whose describe call fails keeps its old entries, with only a stderr warning. A genuine engine error looks the same as a missing optional library. Consider erroring for models that are not in the known optional set.
- `apps/web/src/i18n/hyperparams.ts` loader: no retry cap or backoff. Every remount retries after a failure, which is harmless.
- Both 570 kB JSON files are committed. The en file is only for tests and the generator. This is fine.

## Engine text bug "a number number"

Source: `packages/engine/pycaret/api/param_ranges.py:76`, in `_interval_in_context`:

    return "a number " + _interval_compact(c)

When an unbounded real interval (`lo is None and hi is None`) is mixed with other alternatives, `_interval_compact` returns the bare word "number" (line 54), so the result is "a number number". The affected strings are in the generated catalogue at `apps/web/src/i18n/locales/en/hyperparams.json:1697` (affinity_propagation `preference`) and `:2240` (dummy `constant`).

Fix at the source, not in the web. In `_interval_in_context`, handle the unbounded case before the prefix:

    if lo is None and hi is None:
        return "a number"

(Unbounded integers already work: "an integer".) Then add the new English sentence to `hyperparams.es-memory.json` and regenerate.

## Spanish corrections

All are minor wording or consistency points; none changes the ML meaning.

| Key | Current | Suggested |
|---|---|---|
| models.classification.gbc.learning_rate.what (also regression.gbr) | "reduce la contribución de cada árbol en learning_rate" | "reduce la contribución de cada árbol por un factor de learning_rate" |
| models.classification.gbc.learning_rate.what (also gbr) | "Hay un compromiso entre learning_rate y n_estimators" | "Hay un equilibrio entre ..." (ada.learning_rate.what already uses "equilibrio") |
| models.*.fit_intercept.effect.on (15 keys, e.g. classification.lr) | "Lo correcto para la mayoría de los datos." | "Es lo correcto para la mayoría de los datos." (sentence fragment) |
| models.*.ccp_alpha.what (8 keys, e.g. classification.dt) | "poda de mínimo costo-complejidad" | "poda de costo-complejidad mínimo" |
| models.classification.mlp.alpha.what (also regression.mlp, huber.alpha) | "Intensidad del término de regularización L2" | "Fuerza del término de regularización L2" (13 other entries use "fuerza") |
| models.classification.gbc.subsample.what (also gbr) | "aprendices base" | "estimadores base" (or "modelos base") |
| models.time_series.stlf.low_pass.what | "filtro pasa-bajos" | "filtro pasabajos" |
| models.clustering.optics.eps.effect.condition | "cluster_method es dbscan (el valor predeterminado, xi, lo ignora)" | "cluster_method es dbscan (con el predeterminado, xi, se ignora)" (the source is ambiguous and the Spanish copies it) |
| models.clustering.dbscan.p.effect.condition | "metric es minkowski (el valor predeterminado, euclidean, lo ignora)" | "metric es minkowski (con el predeterminado, euclidean, se ignora)" |
| models.time_series.arima.maxiter.what | "Por defecto es 50" | "El valor predeterminado es 50" (the report says "por defecto" was normalised, but about 26 uses remain; all others read fine as adverbs) |

Count: 10 corrections (about 40 keys once the repeated templates are expanded).

## Assessment

**Needs fixes** (small).

### Must-fix

1. Wire `gen_hyperparams_i18n.py --check` into CI, or add an engine-side drift test, so that a new engine param without an es entry actually fails a test. Today it fails only after someone regenerates.
2. Fix the engine bug at `packages/engine/pycaret/api/param_ranges.py:76`, together with its Spanish memory entry, or record it as a tracked follow-up. The wording is currently frozen into both catalogues.
