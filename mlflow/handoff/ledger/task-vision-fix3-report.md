# Task VISION-FIX3 report (2026-12-06)

Branch `feat/studio-v2-vision` (worktree `sv2-vision`). Review: `task-vision-review3.md` (CHANGES: 4 MUST, 9 SHOULD). Commits: merge `6a39acbb`, fixes `8b19262d`, test fixes `9cde82b6` (final commit; see totals below).

## 1. Merge (MUST 1)
Merged `feat/studio-v2-int16` (contains main, auditfix, pubform, tracking). Not merged `main` separately. Conflicts, all resolved keeping both sides:
- `apps/web/src/i18n/locales/{en,es}/errors.json`, `help/runs.json`: vision + pubform/tracking keys (JSON validated).
- `infra/docker/nginx.ui.conf`: image-sources (520 MB, unbuffered), predict-image (40 MB) and tracking-files (55 MB) locations.
- `api/deployments.py`: endpoint info uses the new `_deployment_schema()` helper, then the image branch sets `schema = None`.
- `upload_gate.py`, `tests/test_upload_gate.py`: image patterns and tracking patterns side by side.
- Alembic: this branch adds no migration; the heads come from int16 (no new head here).

MUST 1 test: `tests/test_images_hardening3.py::test_neither_audit_nor_hygiene_reads_image_upload_or_predict_bodies`. Whole app, real middleware stack: ZIP upload to `/image-sources`, JSON and multipart to `/predict-image`. A `get_db` override records `scope["audit_bytes_read"]` before the route runs (0 or never set for all three), `AuditLogMiddleware._persist` shows `_body_stored: False` and no base64, and `request_hygiene.clean_body` is never called. To make the last part true, `request_hygiene.py` now skips `predict-image` routes (`_IMAGE_BODY`), because up to 4 MB of JSON predict-image bodies were buffered there before.
Side effect: `test_upload_gate.py::test_image_routes_have_...` used to pass only because the audit middleware read the body; it now asserts the gate's own 413 code is absent.

## 2. MUST fixes
- MUST 2 (RLIMIT_CPU): `api/image_sources.py:223` passes `cpu_seconds=s.images_ingest_seconds + 30` (the sample route uses the same helper). Test: `test_the_ingest_route_passes_a_cpu_limit` (patches `run_ingest` in the route module).
- MUST 3 (child reply): `images/ingest_child.py` `validate_reply` / `validate_error`, called from `run_ingest` before anything else. sha256 must be exactly 64 lowercase hex and unique; label 1-64 chars; name <= 255; width/height/bytes bounded real ints (bool and float refused); `orig_format` in jpeg/png/webp; `len(images) <= max_images`; classes equal the recount and <= `max_classes`; warnings: <= 64, code in a fixed set, only the keys count/examples/classes/min/ratio, bounded; `ignored` bounded. Errors: code must be in `CHILD_ERROR_CODES` else `image_ingest_failed`; status clamped to 400-599 (else 500); params max 8 scalar items with plain names. Tests: 29 parametrised bad fields, too many images/classes, allow-list and clamp, and a fake child that answers with `../../etc/passwd` hashes, unknown codes, status 200, wrong shapes (all become coded 500 `image_ingest_failed`; an honest scripted reply is returned).
- MUST 4 (Docker): `infra/docker/Dockerfile.api`: `ADD --chmod=0644 --checksum=...`, `COPY --chmod=0644` for the model, manifest and the licence, and after `USER pycaret` a `RUN python -c` that opens all three files as the runtime user (build fails if unreadable). `images/embedder.py`: `model_available()` requires `os.access(R_OK)`, and the read is wrapped so a `PermissionError` becomes the coded 503 `image_model_unavailable` (test patches `read_bytes`). Licence: `infra/models/LICENSE-dinov2.txt` (Apache-2.0 text with the DINOv2 / Xenova attribution) is shipped at `/opt/models/LICENSE-dinov2.txt`. A static test checks the Dockerfile lines.

## 3. SHOULD fixes
- S-C watchdog: `run_ingest` starts a `threading.Timer(hard_seconds, proc.kill)` before `poll`, cancelled in `finally`; a kill by the timer gives the 408 `image_ingest_time_budget`. Test: a child that writes a length header plus 2 bytes then sleeps is cut at the deadline (3 s), not after its 120 s sleep.
- S-E ZIP methods: `images/ingest.py` entry loop refuses any `compress_type` other than stored/deflate (`images_zip_invalid`). Test with stored, deflate, bzip2, lzma.
- S-D reply size: `ensure_ascii=False` (UTF-8), cap raised to 64 MB (`MAX_REPLY_BYTES`). Test checks CJK names are smaller than the escaped form and round-trip. The oversize test now sends 65 MB.
- S-F slot files: a holder unlinks its lock file before closing it; `_take` re-opens when `st_nlink == 0` (race-safe); `sweep_slot_files()` at startup (`app.py`) removes unheld files. Tests: no files left after use, a sweep never removes a held lock.
- S-A rate floor: `images/upload.py` `RateFloor`: after 15 s grace, every 10 s window must bring at least `images_upload_min_bytes_per_s / 4` (default 256 KiB/s); otherwise 408 `images_upload_timeout` (slot released). Tests: unit (steady stream passes, one byte per 29 s fails) and a trickling fake upload through `read_upload`.
- S-H(1) sample JPEGs: `await run_in_threadpool(sample_zip_bytes)` (test asserts it does not run on the event loop).

## 4. Verification (VPS)
First full run on `8b19262d` (before test fixes): all green except the three items fixed in `9cde82b6` (two tests of mine, one gate test) and one harness artefact below. After the fix commit, re-run of the two files: see the totals in the final message and below.

| File | Result |
|---|---|
| test_images_hardening3 (new) | 53 tests |
| test_images_hardening2 | 18 passed |
| test_images_hardening | 24 passed |
| test_images_ingest | 31 passed |
| test_images_embedder | 8 passed, 1 skipped (real model absent) |
| test_images_api | 18 passed |
| test_images_predict | 16 passed |
| test_upload_gate | 22 (after fix) |
| test_error_codes | 7 passed |
| test_audit_body_streaming | 13 passed |
| test_careless_requests | 19 passed |
| test_security_audit_secrets | 28 passed, 1 failed: `compose.yml` is not in the `vpspy` archive (harness packaging, not related) |
| test_public_api | 768 passed |
| vpsci ALL (on `8b19262d`, web code identical in `9cde82b6`) | tsc 0, eslint 0, vitest 233 files / 2125 passed, 2 skipped |

Docker images were NOT built (no Docker locally); the controller must build `Dockerfile.api` to confirm `ADD --chmod`, the post-`USER` read check and the licence copy.

## 5. Known limits (documented, not fixed)
- Child isolation is containment, not a security boundary (module docstring says so): same uid, inherited environment (JWT secret, DB URL, S3 keys), can read `/proc/<ppid>/environ` and the artifact directory. What the child can no longer do is make the parent trust it (MUST 3). Next step if needed: `Popen([python, -I, -m, ...], env={...})` with a scrubbed environment, a separate uid or seccomp.
- S-G: the `api` service in `docker-compose.prod.yml` has no `mem_limit`/`cpus` (only `worker` does); ingest children, the predict pool and `/tmp` staging share the API container. Recommended: `mem_limit: 4g`, `cpus`, staging on a sized volume, `images_ingest_global=2` on the shared VPS. Not changed here (production compose is the owner's call).
- S-H(2): public predict-image decodes hostile images with Pillow inside the API process (pool threads); only ingest is sandboxed. S-H(3): predict multipart has no idle deadline in the app (nginx buffers it; an ingress that does not buffer would let slow anonymous clients hold the line, per-IP limit 60/min).
- S-I: the build depends on huggingface.co at a pinned commit; mirroring the file to own storage is advisable. Training-data provenance stays the owner's ADR decision.
- Slots are per host, not per cluster; Redis queue backend still untested; cancellation shielding has no automated test.
- The rate floor starts after the idle/total deadlines were already in place; a client at 256 KiB/s or faster is never cut (a very slow mobile link under that is refused by design).
