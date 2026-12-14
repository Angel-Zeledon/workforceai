# Task report: byomodel (import models trained elsewhere)

Branch `feat/studio-v2-byomodel` (worktree `.worktrees/sv2-byomodel`, base int21 a1a85d53b). Not pushed / merged.

## What was built
- **Upload + check + register + deploy** of models trained elsewhere. Formats: `.onnx` (existing ONNX checks / sandbox reused), scikit-learn `.pkl/.pickle/.joblib/.sav` (incl. XGB/LGBM/CatBoost sklearn wrappers), XGBoost `.json/.ubj`, LightGBM `.txt`, CatBoost `.cbm`. Format by extension + magic bytes (a pickle under any name is a pickle). MLflow-format folders → refused with a pointer to the existing run importer.
- **Sandbox** `services/api/pycaret_server/model_upload/child.py` (plain script, `python -I`), parent `sandbox.py`: scrubbed env, own session/process group, temp cwd 0700, verified rlimits (AS 3 GB, CPU, FSIZE 65 MiB, NOFILE 256, no core), `unshare(CLONE_NEWNET)` when allowed (in Docker it is not → audit mode), irremovable audit hook blocking exec/spawn/fork/subprocess/sockets, dlopen outside the Python install, writes outside cwd, reads outside Python install / system libs (no `/proc/<api>`, no artifact dir), and every `pickle.find_class` global outside an allowlist (sklearn, numpy, scipy, pandas, joblib, xgboost, lightgbm, catboost, imblearn, category_encoders, pycaret + narrow builtins/collections/functools/copyreg; deny-names like load*/read*/system/exec/…; also covers joblib's nested object-array loads). Missing module → `model_upload_missing_module` naming it (found via `find_spec`, never imported, never pip-installed). API process made non-dumpable (`PR_SET_DUMPABLE=0`) before the first child. Timeout → process group killed; serving children (one per model, LRU `PYCARET_MODEL_UPLOAD_MAX_WORKERS`) restart on next call. Child answers treated as untrusted (size/shape bounded).
- **Check report**: framework, estimator, task, columns (+dtypes), classes, has_proba, predictions/probas on sample (user CSV/JSON or zeros), installed vs file versions (sklearn InconsistentVersionWarning, xgboost JSON version, pickle protocol) with `version_mismatch` warnings, warnings list (coded, localized in UI).
- **ONNX first**: sklearn models converted with skl2onnx inside the sandbox; served as ONNX only if answers match on the sample AND the converted file passes the existing ONNX checks (`onnx_model.inspect_onnx`); original kept.
- **Registry/deploy**: server-written Pipeline (`model_id` `onnx` or `upload`, wrapper `UploadedModel`/`UploadedClassifier` holding URI+sha+schema only) + `RegisteredModelVersion` (`source="upload"`, `kv_tags` format/framework/task/served_format/upload_id, status staging, `may_become_current` gate). Deploy-from-version, pipeline deploy, `_serialise_pipeline`, input-schema/test panel, drift training reference (upload sample), `serving._checked` all resolve uploads. Originals under `byo-quarantine/` (added to `agents.trust.is_quarantined`, so no server loader reads them); wrapper re-verifies SHA-256 on fetch.
- **Surfaces**: REST (below), web "Import model" dialog in Models (file, sample, task/columns/classes auto-filled after check, pickle warning, report with HelpTips on every concept, Register → Deploy), SDK `client.models.upload(ws, path, name=, sample=, task=, columns=, classes=)` / `client.models.uploads(ws)`, MCP read-only `list_uploaded_models` (scope read), docs `apps/site/content/docs/{en,es}/guides/models/import-models.mdx` (+nav), release notes section in `release-notes-int21.md`.

## Routes (tag `model-uploads`, registered in openapi.py)
viewer: `GET /workspaces/{ws}/model-uploads/options`, `GET /workspaces/{ws}/model-uploads`, `GET /model-uploads/{id}`; member (+ `models.upload_executable` for pickles): `POST /workspaces/{ws}/model-uploads` (multipart), `POST /model-uploads/{id}/check`, `POST /model-uploads/{id}/register`, `DELETE /model-uploads/{id}`. All demo-restricted. Upload-gate body cap added.

## Migration / env / caps
- Migration `7894a089fea5` (down `f7d2b4a6c8e1`): table `model_uploads`.
- Env: `PYCARET_MODEL_UPLOAD_PICKLE=sandbox|off` (default sandbox; off also stops serving imported pickles), `_EXECUTABLE_ROLES` (extra roles for pickles, admins always), `_MAX_BYTES` 200 MB, `_MAX_SAMPLE_BYTES` 5 MB, `_MAX_PER_DAY` 50, `_MEMORY_MB` 3072, `_INSPECT_TIMEOUT_SECONDS` 120, `_PREDICT_TIMEOUT_SECONDS` 30, `_MAX_PREDICT_ROWS`, `_MAX_WORKERS` 4, `_EXTRA_MODULES`.
- Eval caps (PlanLimits + PlanLimitsRead): `max_model_upload_bytes` 200 MB, `max_model_uploads_per_day` 5; usage meter `model_uploads` ("Models imported today").
- Deps: none added. skops not in uv.lock → not used.

## Tests (Docker, testrig)
- `byo-1`: `services/api/tests/test_model_uploads.py` 22 passed (joblib pipeline → ONNX served + deploy + predict + logs + schema; pickle RF with predict_proba served from sandbox; xgboost JSON by a member with class labels; ONNX upload; malicious pickle (os.system) refused, API loaders patched to explode + audit hook proves no find_class in API, marker absent; allowlist widened to `subprocess` → sandbox audit hook stops `subprocess.Popen`; missing module; member/viewer permissions + operator role grant; pickle off; unknown files; eval caps size/per-day; allowlist unit cases).
- `byo-2` (related suites): 129 passed, 10 failed → fixed (UsageItem key literal; plus base gap: no en/es string for `scale_dataset_too_large_for_memory`, added). `byo-3`: error_codes + evaluation_limits + model_uploads 44 passed. SDK `test_model_upload.py` (3) and MCP `test_tools.py` passed in byo-2.
- `byo-web-1`: tsc + eslint (my files) + vitest 10 files / 87 tests passed (incl. `ImportModelDialog.test.tsx`, 3 tests).

## Deviations / decisions
- Central RBAC map (route-walk, platform branch) is not on this base: route roles + `models.upload_executable` are in `model_upload/permissions.py` for the integrator; routes enforce the same rules themselves. Permission granted to extra roles by operator env, not per-workspace setting.
- `register` re-runs the sandbox check when task/columns/classes differ from what was checked.
- Refused uploads keep their row (status failed, hash, error code) but the file is deleted.
- Artifact signing seam (enterprise `artifact_integrity`): marked in `service.store_original` and `wrapper.UploadedModel._fetch`.

## Gaps
- Torch / Keras / TF files (out of scope). skops format (not in lock).
- Sandbox is a same-uid child of the API container (non-dumpable parent, audit hook, rlimits); native-code escapes are not contained by a kernel boundary. Next step: run it in the onnx_sandbox-style separate container/service (no secrets, no network) — docs tell operators to use `PICKLE=off` for untrusted uploaders.
- XGBoost/LightGBM boosters are not converted to ONNX (onnxmltools not in lock).
- Plots / reports / ensembles / clone() on an uploaded model wrapper are not supported (it is a predict-only proxy).
- Pre-existing unrelated ruff findings in `mcp-server/server.py` (duplicate `time` import) and `sdk resources.py` import block left alone.
