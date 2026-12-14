## Task 12: API — portable model bundle, and proof that exports are correct

**Context.** Branch `feat/portable-model-bundle` (WIP commit `198ba6b4`)
holds `services/api/pycaret_server/exports/bundle.py`, changes to
`exports/*`, `api/runs.py`, `services/api/pyproject.toml`, `uv.lock`,
`apps/web/src/api/endpoints.ts`, and ~500 lines of new tests in
`services/api/tests/test_exports.py`. Gap analysis Tier 1 item 3 (c, d, e)
and Tier 3 item 8 describe the intent.

**Do:**
1. `git merge --no-ff feat/portable-model-bundle`; finish it: one
   authenticated `GET` returns a zip with the fitted pipeline (joblib), the
   generated Python script, `requirements.txt` with pinned versions of the
   packages actually needed, an input schema JSON (column names + dtypes),
   and a README explaining how to load and predict.
2. Prove correctness with tests: (a) ONNX export predictions
   `np.allclose` the sklearn pipeline's on a holdout (add `onnxruntime` to the
   `export` extra if missing; skip cleanly if the extra is not installed);
   (b) the generated Python script runs in a subprocess and its predictions
   equal the pipeline's; (c) the notebook executes with `nbclient` (skip if
   not installed) and matches; (d) `exports/notebook.py` guards its
   `nbformat` import so a core-only install returns 422, not 500.
3. Keep `endpoints.ts` changes minimal (a download-URL helper for the bundle);
   no UI in this task.
4. Any new dependency: ADR text in the report; release-notes text in the
   report (do not edit docs/revamp).

---

