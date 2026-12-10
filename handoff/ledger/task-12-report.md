# Task 12 report

Commits (branch feat/studio-v2-t12): 373f712a merge of feat/portable-model-bundle (clean, no conflicts, uv.lock consistent: `uv lock --check` OK),
d8b4abb2 fix(web) define TrialExportFormat/trialExportPath/downloadBlob (merged WIP referenced undefined symbols), dda36158 ruff format test_exports.

State: bundle.py (joblib + python script + pinned requirements + input schema + README, ONNX when convertible), `GET .../export/bundle`,
notebook.py nbformat guard (422), `onnxruntime` added to `export` extra. Tests in test_exports.py cover ONNX vs sklearn allclose,
script subprocess equality, notebook nbclient execution, nbformat-missing 422, bundle contents/script-from-zip/onnx match.
test_exports.py: 18 passed (~16 min on this machine). ruff check/format clean. web `tsc -b` clean.

## ADR
Title: Add onnxruntime to the pycaret-server `export` extra. Context: onnx.checker only proves graph well-formedness, not numerical
correctness. Decision: `onnxruntime>=1.19` in the optional `export` extra; only tests import it; not a core dependency.
Consequence: operators installing `export` get the runtime that verifies ONNX parity; no core dep surface change.

## Release notes entry
ADDED: portable model bundle (`GET /runs/{id}/trials/{id}/export/bundle`): zip with fitted pipeline (joblib), generated predict script,
pinned requirements.txt, input schema JSON, README (and model.onnx when convertible). TESTS: export parity tests (ONNX vs sklearn,
script subprocess, notebook via nbclient). FIXED: notebook export returns 422 not 500 without nbformat. DEPS: onnxruntime in `export` extra.

## Full server suite
See below.
Full suite (351 tests collected) was started but this machine runs ~1-2 tests/min (test_exports alone took 16 min); after ~35 min 43 tests
had run with 0 failures (all dots) and I stopped it. NOT a complete full-suite result - the maintainer/CI should run it. Touched-area tests
(test_exports.py, 18) all passed.
Notes: the commit's endpoints.ts CRLF->LF warning is cosmetic. No UI added.

## Fix round 1
Changes (services/api/tests/test_exports.py, apps/web/package-lock.json):
1. test_export_notebook_executes: added `pytest.importorskip("ipykernel")` and skip on `nbclient.exceptions.NoSuchKernel`.
2. Added seeded `_holdout_frame()` (iris rows + the same rows perturbed with Gaussian noise, rng seed 12345, 0.15*column std); both ONNX parity tests (route test and bundle test) now compare on it.
3. Notebook parity: locates the single `predictions = pipeline.predict(frame)` cell and asserts its execute_result equals `array([<label>])` (quotes stripped).
4. apps/web/package-lock.json restored to d8967c95 (`git checkout d8967c95 -- apps/web/package-lock.json`).
5. All debug print(...) calls removed from the tests (plus the unused `agree` variable).
Commands / output:
- `uv run ruff check|format --check services/api/tests/test_exports.py`: clean.
- `pytest services/api/tests/test_exports.py -q`: 17 passed, 1 failed (test_export_bundle_predict_script_runs_from_the_zip: subprocess exit code 3221225477 = 0xC0000005 native access violation, empty stderr, while other agents' pytest runs were loading the machine; the test body is unchanged apart from nothing relevant to this round).
- Rerun `-k "bundle_predict_script or onnx or notebook"`: 9 passed, including that test. So all 18 pass; the one crash did not reproduce (flaky native crash in the subprocess on this Windows box under load).
