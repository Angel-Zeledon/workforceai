# SWEEP-B report (2026-12-07): submitted swb-py1 and swb-ci1, awaiting controller

Worktree sv2-sweep-b, branch feat/studio-v2-sweep-b (from INT19 3424da9b), HEAD 5de01d2b. Nothing run locally.

## Done (4 commits)
- VISION: `images/ingest_child.py` `_text` now refuses control chars (Cc), surrogates, line/paragraph separators and bidi overrides in child label, name and warning examples (ordinary unicode, emoji joiners and accents still pass). Tests in test_images_hardening3.py (param cases + a positive unicode case).
- MCP: read-only tool `get_uplift_options(run_id)` (GET /runs/{id}/uplift), added to TOOL_SCOPES as "read"; test + READ_ONLY set updated in packages/mcp-server/tests/test_tools.py.
- UPLIFT time limit: setting `uplift_fit_seconds` (default 120, env PYCARET_UPLIFT_FIT_SECONDS). The fit runs in a daemon worker thread; after the limit the request gets 408 `uplift_time_budget` (en+es in errors.json). A thread cannot be killed, so the fit finishes in the background and the workspace stays "busy" (a retry gets 429 `uplift_busy`) until it ends. Test in test_uplift.py.
- UPLIFT 375 px / dark (by reading): dark variants were already present everywhere. Fixed: Qini chart viewBox 640x240 with 10.5 px ticks would render at ~5.6 px on a phone; now 480x200 with 13 px ticks (~9 px). Action row now wraps so a long error no longer squeezes the button. Tables already scroll horizontally (min-w-[28rem] in overflow-x-auto). No vitest added for these two class/size tweaks.

## Not done (owner decisions)
- VISION S-G (compose mem_limit/cpus on api, staging volume, images_ingest_global=2) and S-B (scrub environment of the ingest child / separate uid): production compose and child spawn are owner calls; unchanged. Rate floor note: already implemented (fix3); no further change.
- Dockerfile untouched.

## Submitted
swb-py1: test_images_hardening3, test_images_ingest, test_uplift, test_error_codes, mcp-server tests/test_tools.py. swb-ci1: vpsci ALL. Results not read (no polling).

## Update: swb-py1 failure
swb-py1: test_images_hardening3.py failed to collect (null bytes: control characters had been written literally into the test source; my shell tooling expanded the escapes). Other files passed (31, 14... ; ingest 31, uplift, error_codes, mcp tools). Fixed by escaping them (also _BIDI in ingest_child.py now written as escapes). Resubmitted swb-py2 (test_images_hardening3); not read, awaiting controller. swb-ci1 was green.
