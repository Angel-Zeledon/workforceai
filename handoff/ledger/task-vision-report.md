# Task VISION report (2026-11-30)

Branch `feat/studio-v2-vision` (worktree `sv2-vision`). Design: `design-vision.md` (also `docs/superpowers/specs/2026-11-29-vision-design.md`). ADR: top of `docs/revamp/DECISIONS.md` (2026-11-29). Release notes: top of the Studio v2 block.

## What was built
- Image sources (`DataSource.kind="images"`, no migration): upload ZIP (folder per class) or CSV+ZIP, preview/warnings, authorised thumbnails, delete, sample set (synthetic fabric patterns generated with Pillow). `api/image_sources.py`, `images/*`.
- Hostile-input safe ingest: no `extract`, zip slip (5 spellings), symlinks, encryption, ratio bomb, entry-count bomb (read from the EOCD before zipfile builds objects), pixel bomb, magic-byte sniffing, EXIF stripped and orientation applied, re-encode to JPEG <= 1024 px, duplicates, ingest concurrency gates (429). Caps env-configurable and plan-aware.
- Embeddings: ONNX Runtime CPU, DINOv2 ViT-S/14, per-sha cache with checkpoints (resumable after the plan time budget), worker job `image_embed`, output is an ordinary `csv_upload` feature table that feeds the existing classification flow (`lr, svm, knn, mlp, lightgbm`, recipe auto) via `POST /image-sources/{id}/train`.
- Results: `GET /runs/{id}/trials/{id}/image-results` (confusion matrix, example photos per mistake cell, most confident mistakes); web Images tab. ONNX download refused with a coded reason for image classifiers.
- Predict: `POST /deployments/{slug}/predict-image` and the `/inference/...` twin (multipart or base64 JSON), caps, bounded pool, same auth/CORS/logs/`model` block; endpoint info reports `input_kind`; web tester and snippets (curl, fetch, requests).
- Web UI (en+es): Images entry in Add data, image source page with the 3 steps, results view, photo tester, snippets, use-case card "Classify product photos". (Written by a helper agent that was stopped after its commit; I verified and fixed its tests/lint.)
- MCP `quick_train(image_source_id=...)`. A ZIP URL input is phase 2.
- Docs en+es: guide `guides/data/classify-images`, API page `api/image-classification`, links from existing pages.
- Docker: stage `models` with `ADD --checksum`, manifest, build-time hash re-check; nginx limits.

## Model and licence
DINOv2 ViT-S/14 (`facebook/dinov2-small`), **Apache-2.0** (code and weights). ONNX: `Xenova/dinov2-small` commit `c2bb04a51fab207c420665f1946016107bffc701`, sha256 `83141175ec78b4ff9a2bb58a4c7c264ba0054d1c2e122e5a8114b79a8d4179ea`, 88,459,888 bytes. Rejected: OpenCLIP LAION-2B (model card: any deployed use is out of scope), ImageNet torchvision/timm weights (non-commercial data terms), MobileCLIP, Ultralytics (AGPL). Residual risk: the card does not name the training set (paper: LVD-142M curated from the web); see ADR.

## Measured speed (VPS pytest container, `--cpus 2`, shared with other agents, two runs)
- Embedding job end to end (decode + preprocess + model), 800x600 JPEGs, 2 threads: **9.3 and 9.5 images/s**. Model alone: 8.6-9.1 img/s. With 4 threads in the 2-CPU container: 5.1-5.6 img/s (worse), so the default is 2 threads.
- Ingest (validate + re-encode): ~230-260 images/s.
- One-photo prediction (sanitise + embed): p50 **120-142 ms**, max 230 ms (4 threads: 250-345 ms p50).
- Model load 0.5 s. 5,000 photos take about 9 minutes, which is why the free plan gets 15 min.
- Real-model check on the synthetic sample (3 patterns x 40): 5-fold CV accuracy 1.0.
Throwaway benchmark lived in a detached worktree commit (the 88 MB model was committed only there, never on the branch).

## Tests (final HEAD 65855fdd..e2496a79, VPS)
- pytest on the final HEAD: test_images_ingest 31 passed; test_images_embedder 8 passed, 1 skipped (real model, absent); test_images_api 18; test_images_predict 15 (incl. end-to-end training with the real engine, results, deploy, classify); test_error_codes 7; test_public_api 641; test_connections_new_kinds_api 39; MCP test_devpath 25. All green.
- Wider pytest regression (27 files, run before the last error-code rename and the maturity fix, whose two affected files were re-run green above): green except 3 failures unrelated to this work and present on the base: test_security_upload_workspace single-head migration check (head moved to b4e8c1a7d352), test_careless_requests NUL test, test_external_deployments non-finite test.
- vpsci ALL on the final web code: tsc 0, eslint 0 (max-warnings 0), vitest 211 of 212 files, 1869 of 1870 tests; the one failure is `PipelineStudio.steps.test.tsx` ("Results" heading), a file nothing in this branch touches; it also failed on one earlier run in another test file of the same area (drafts) and passes in others, so I treat it as a timing flake under the shared VPS load, not verified on the base.
New test files: test_images_ingest/embedder/api/predict, MCP test_devpath (+4); web ImageSource, ImageResultsPanel, ImagePredictTester, authImage, helpers, snippets, use-case gallery tests. Fake ONNX model is generated inside the test (`_images_kit.fake_model`).

## Not done / not verified
- No visual check of the web UI in a browser (not runnable locally); no run against the production stack; real Docker image build not run (the `ADD --checksum` stage is untested; the hash was verified by downloading the file).
- Pre-existing failures on this base, unrelated: `test_security_upload_workspace::test_upload_layout_migration_is_the_single_head` (head moved to b4e8c1a7d352), `test_careless_requests::test_nul_is_refused...`, `test_external_deployments::test_non_finite_values...`; web `PipelineStudio.drafts/steps` are timing flakes under load (pass alone).
- Prediction logs of image calls store the embedding row (about 2 KB per image) as request sample; counted in the daily log-byte quota.
- ONNX export of the whole image pipeline; ZIP URL for MCP; fine-tuning, GPU, detection: phase 2.

## Decisions for the owner
1. Accept DINOv2 data-provenance risk (ADR). 
2. The ONNX is a third-party conversion (HF staff mirror) pinned by hash; re-export from upstream weights if provenance must be tighter.
3. Plan numbers (free 5,000 images / 200 MB / 15 min; pro 20,000 / 500 MB / 40 min; team 50,000 / 1 GB / 2 h) are placeholders. A quantized uint8 model (22 MB) would be ~2-3x faster at some accuracy cost: not measured.
4. Image routes are separate (`predict-image`), not overloaded on `/predict`.
5. The `images` kind is shown as experimental in the maturity catalogue.

# Security review fix round (verdict CHANGES -> fixed)

Commits `0e55ebec` and the predict-queue follow-up on `feat/studio-v2-vision`. Verified on the VPS on that code: `test_images_hardening` 25 (new), `test_images_ingest` 31, `test_images_embedder` 8 (+1 skipped, real model absent), `test_images_api` 18, `test_images_predict` 16, `test_error_codes` 7, `test_public_api` 641, `test_connections_new_kinds_api` 39, `test_deployment_endpoint` 9, `test_security_datasources` 31, MCP `test_devpath` 25: all passed. `vpsci ALL`: tsc 0, eslint 0, vitest 212/212 files, 1871/1871 tests.

## Must-fix
1. Central directory: the end record is located, `size_cd` is capped at `max_entries x 600` bytes, the records are walked and counted by us (stop at `max_entries`), ZIP64 refused, all before `ZipFile()` (`guard_central_directory`). Tests: EOCD says 1 entry with 3,000 records (and ZipFile never opened), huge `size_cd`, ZIP64, garbage record.
2. Ingest no longer runs in an API thread: it runs in a `spawn`ed child process (address space capped on Linux) that the parent kills at `images_ingest_seconds + 30`; inside it, a cooperative deadline between photos and a total-pixel budget (1.5 gigapixels default); per-photo cap lowered to 12 MP, predict has its own cap. Tests: kill at deadline leaves no child, time budget, pixel budget, same answer and errors as in-process.
3. Auth before bytes: the upload route declares no body; it authenticates, checks role, rate limit, plan and Content-Length, takes the ingest slot, and only then streams the multipart body itself (`images/upload.py`), enforcing the ZIP cap while it arrives. nginx cap lowered to 520 MB (plan ZIP caps now 200/400/500 MB). Tests: anonymous, read-only and stranger refused with the body helper and the staging dir patched to explode; oversize Content-Length refused before reading; cap enforced mid-stream with the staging file removed; no Content-Length / not multipart / no file part coded.

## Should-fix, done
Per-workspace and global caps on preparing (429 `image_embed_busy`, stale jobs ignored); rate limit of `predict-image` for members and keys; admission to the bounded pool before the body is read, queue shortened to 6; cancel on timeout plus deadline checks between photos; model hash fails closed (manifest with sha256 required, the hashed bytes are the loaded bytes; `model_available()` requires it); ONNX session without spinning, no CPU arena or mem pattern; members see codes and fixed sentences (details in the log), `manifest_uri` never serialised; ingest slots are files in the artifact directory (shared by all processes of a host, stale ones swept); quota checked on stored (re-encoded) bytes; `csv.Error` -> coded 422; `pillow` and `onnxruntime` declared in `services/api/pyproject.toml` (`uv.lock` +4 lines, both already in the image); Pillow's pixel limit restored after each decode; formula-looking labels quoted in the features CSV; web photo cache cleared when the session ends (vitest). JSON base64 path: Content-Length check plus streaming limit were already there; now also behind admission.

## Not done (said plainly)
- Ingest is a child process of the API, not a job on the worker queue: it keeps the upload response synchronous (the UI contract) but it still uses API host CPU for up to 10 minutes per ingest; per-workspace/global slot caps bound it.
- Slots are host-local files, not Redis/DB: two API hosts would each allow their own caps.
- Thumbnails and the `emb-*.npz` cache are not counted in the storage quota (only the re-encoded photos are).
- `quick_train(image_source_id=...)` still creates a new project and run per call (S13); only the user rate limit and the project quota bound an agent loop.
- Model file ownership: now root-owned (COPY without chown); image build not run here.
- JPEG `draft()` mode for cheaper decodes (S1) not used.
- Redis queue backend with several worker processes still untested.

# Security review round 2 (verdict CHANGES -> fixed)

`main` (a9f11d74) merged first; conflicts resolved in app.py, config.py, uploads.py, dispatch.py (images are refused before main's snapshot path for database sources), the web add-data dialog, run page and locale files. Final commit `22e51604` on `feat/studio-v2-vision`. VPS, on that commit: `test_images_hardening2` 18 (new), `test_images_hardening` 24, `test_images_ingest` 31, `test_images_embedder` 8 (+1 skipped), `test_images_api` 18, `test_images_predict` 16, `test_upload_gate` 21, `test_public_api` 710, `test_error_codes` 7: all passed. `vpsci ALL`: tsc 0, eslint 0, vitest 224/224 files, 2001/2001 tests.

- A: ZIP64 refused in every form (locator or ZIP64 end record in the 98 bytes before the end record, 0xFFFF markers, ZIP64 extra field in any record). Tests: the reviewed exploit layout, a locator alone, an extra field, and the honest archive.
- B: parent reads `recv_bytes(32 MB)` and `json.loads` only; the child sends JSON bytes; no pickle anywhere. Tests: a child that sends a pickle with a code-running `__reduce__` (marker file never created), an oversize reply, and a source scan.
- C: upload gate: cap entry for the image ZIP route (largest plan ZIP + form overhead, about 500 MB), cap and public patterns for both `predict-image` routes; the gate test now checks them and a real 300 MB declared upload reaches the route while anonymous gets 401 unread and over-cap 413 unread.
- D: `audit.py` and `request_hygiene.py` untouched (another agent). Until that lands on main the audit middleware still buffers bodies of non-gated routes; the image ZIP upload is covered by the gate order but not by an audit skip rule from this branch.
- E: idle (30 s) and total (size / 1 MiB/s + 30 s) deadlines on the upload stream; idle (15 s) and total (60 s) on predict bodies and form parts; the slot is released on timeout (tested with a trickling fake client); an oversize predict body is refused before it takes a place in the line (tested with the line full: 413, not 429).
- F: parser caps header bytes (16 kB), parts (8), fixed field names, one file; header chunks are appended to a bytearray (no quadratic copy; 5 MB header refused in well under 5 s); file writes run on a worker thread.
- Should-fix done: `RLIMIT_CPU`, `RLIMIT_FSIZE`, `nice(10)`, parent-death signal in the child (Linux; probed in a test); other systems rely on the wall-clock kill and cooperative budgets; startup sweep of `pycaret-upload-*`; request cancellation is shielded so the slot and staging folder stay until the child is gone; slots are `flock` files (kernel frees them on a crash, one per person on top of workspace and global); `__MACOSX`/folder entries no longer starve `max_entries` (2 x photos + 2,000, default hard cap 110,000); staging disk capped (1 GiB); ingest 6/hour per person, preparing has its own limit; control bytes replaced by escapes (tested); docstring says 12 MP; sample route takes `?name=` and no body (OpenAPI test); web client and docs updated.

## Not done / not verified (round 2)
- Cancellation shielding has no automated test (cancelling a request mid-ingest); verified by reading only.
- `flock` slots are per host, not per cluster; the non-Linux fallback is a process-local counter.
- The audit middleware fix belongs to the other agent; the audit skip for image bodies is not in this branch.
- The Docker build and the Redis worker backend remain unrun here.
