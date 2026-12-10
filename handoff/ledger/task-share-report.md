# Task SHARE report: public read-only share links

Branch `feat/studio-v2-share`, worktree `.worktrees/sv2-share`, final commit `6bf9fccb`. Design: `design-share.md`.

## Built
- Backend: `run_shares` / `run_share_images` (migration `b3e7c1a9d5f2`, down_revision `a7d3c9e1b5f2`), `sharing/{snapshot,charts,page}.py`,
  `api/shares.py` (create/list/revoke, workspace list, share-settings, public JSON, `/s/<token>` page and chart images),
  settings in `config.py`, demo restriction in `demo.py`, router mounting in `app.py`.
- Web: `ShareButton` (results, editors), `PublicLinksCard` (Settings > Integrations), api/types, en+es strings
  (runs, settings, help, errors), nginx `location /s/`, Vite dev proxy.

## Tests (VPS, committed HEAD)
- pytest (on `b1f984be`, backend unchanged since): `test_run_shares.py` 19 passed, `test_error_codes.py` 7 passed, `test_demo.py` 36 passed.
- vpsci ALL on `6bf9fccb`: tsc 0, eslint 0, vitest 193 files / 1743 tests passed.
- Covered: token hashing, revocation, expiry (7/30/90/never), field allowlist (forbidden strings and keys absent, validator rejects extras),
  rate limits (view and miss), disabled workspace, viewer/wsviewer/outsider cannot create, revoke rules, cap, no results, demo route.

## Not done / not verified
- Real chart rendering (plotly + kaleido) is not exercised: tests stub the figure and PNG functions. First production use will show whether
  kaleido renders on the server image; a failure leaves the share with ranking only.
- Postgres run of the migration not done (written to be portable; SQLite via `create_all` in tests).
- No visual QA of the public page in a browser (light/dark, 375 px); CSS is written for it but unseen.
- Full pytest suite not re-run beyond the three files.

## Decisions for the owner
- Public page is API-rendered HTML at `/s/<token>` behind the web nginx (not a React route): crawler previews, script-free CSP.
- Token shown once (only hash stored); lost link = revoke and recreate.
- Revoked links may answer from caches up to 60 s (`share_cache_seconds`).
- Chart PNGs stored in the DB (12 MB cap per share); rendering is synchronous in the create request (90 s budget).
- Confusion-matrix charts show class labels; with column names off the target and importance chart are left out.
- nginx `/s/` location turns the access log off for that path (the token is in the URL); API access logs may still contain it.

---

# Fix round (security review CHANGES) - final commit see `git log` of `feat/studio-v2-share`

## Done
- M1 tokens in logs: `sharing/redact.py` filter on uvicorn access/error and the error logger, `redact_path` in `request_errors.py`;
  nginx `access_log off` also for `/api/v1/public/shares/` (regex location before `/api/`). Caddy logs are outside this repo: owner to check.
- M2 render DoS: create returns 201 at once (`status: rendering`); `share_render` job on the worker queue (in-process thread fallback only waits);
  render runs in a child process (`python -m pycaret_server.sharing.render_main`) killed with its process group at `share_render_timeout_seconds` (120 s);
  one render per workspace and 3 on the server (429 `share_render_busy`); no DB session is held while waiting; limits 5/hour/user and 20/day/workspace.
  Public page shows the ranking at once and the charts when ready (`rendering` / `failed` notes).
- M3 aggregate charts only: allowlist (confusion matrix, ROC, importance with column names, learning curve, cluster sizes, ranking bars); validator refuses any other kind;
  class labels hidden ("Class n") unless the new `show_class_labels` option is on; metric names are a fixed vocabulary; og:image uses the same allowlist.
- M4: copy fixed in en+es; the dialog has a review step (`POST /runs/{id}/shares/preview`) listing sections, models, charts, column names and class labels.
- S1 image count stored (no blob load), S2 fixed "Pipeline" fallback, S3 purge job (scheduler) + images deleted at revoke + per-workspace byte cap,
  S4 links die with their creator (checked on every view) and turning sharing off revokes for good, S5 bidi/zero-width/C1 stripped (build and page),
  S6 own limit for chart images and miss-blocking only for addresses that miss, S7 create/preview session-only (API keys refused),
  S8 no public base URL = no create (503) and public routes 404, S10 `Permissions-Policy` header.

## Not done
- S9 (workspace maximum expiry), S10 race on the active-link cap and the revoke 403/404 difference.
- Real kaleido rendering, Postgres migration run and visual QA are still unverified (charts stubbed in tests).
- The render child inherits the worker environment; there is no memory limit on it beyond the container's.
- Migration `b3e7c1a9d5f2` was edited in place (branch not shipped): new columns status, image_count, image_bytes, show_class_labels.

## Tests (lane 1, committed HEAD)
- pytest: `test_run_shares.py` 61 passed, `test_public_api.py` 597 passed, `test_error_codes.py` 7 passed, `test_demo.py` 36 passed.
- vpsci ALL: tsc 0, eslint 0, vitest 193 files / 1745 tests passed.

---

# Fix round 2 (re-review: 3 must-fix + should-fix)

## Done
- N1 class labels hidden structurally: every label is replaced (no 200 cap, any length) in trace names, legends ("HR (AUC = 0.93)"), axis ticks and
  annotations; heatmap axes (confusion matrix) rewritten whatever their type; a chart that still contains a label is dropped (`leaks_labels`);
  above 50 classes the confusion matrix and ROC/PR/calibration curves are refused when labels are hidden. Tests: "HR", "NY", 1-char, numeric, int ticks, 250 classes, 60-class run, broken-hider.
- N2 the review lists recipe names (en+es, vitest asserts it).
- N3 nginx: `error_log /dev/null emerg;` in both share locations (test reads the conf).
- Own queue `share` (setting `share_render_queue`) and a `worker-share` service in `docker-compose.prod.yml` (2 GB, 1 CPU, `--queues share`).
- Render child: `RLIMIT_AS` (setting `share_render_memory_mb`, default 3072, 0 = off), own TMPDIR removed afterwards, process group always killed in `finally`
  (test: a grandchild left behind is gone), rows capped at 200,000 for drawing.
- No DB session while drawing (read, close, draw, reopen to store; the worker handler commits before running the child); tested.
- Links whose creator left: revoked (images deleted) when a link is created and by the purge, so they stop counting toward the caps.
- Atomic admission: Postgres advisory lock held from the check to the commit (`jobs.lock_admission`; SQLite has one writer).

## Notes for the owner
- Default memory cap is 3 GB, not 1.5 GB: kaleido's browser needs several GB of address space under RLIMIT_AS; lower it only after seeing a real render succeed.
- The advisory lock is tested with a fake session only (no Postgres run). The memory and process-group tests are Linux-only.
- Still not verified: real kaleido render, Postgres migration run, visual QA of the page, Caddy logs (outside the repo).
- Still open: S9 (maximum expiry), separate domain and abuse address for the public page.

## Tests (committed HEAD)
- pytest: `test_run_shares.py` 73 passed, `test_public_api.py` 597 passed, `test_error_codes.py` 7 passed, `test_demo.py` 36 passed.
- vpsci ALL: tsc 0, eslint 0, vitest 193 files / 1745 tests passed.
