# Task SECM report: security minor items

Worktree `sv2-secm`, branch `feat/studio-v2-secm`, base 7aa6e145. Tests: `services/api/tests/test_security_minor.py` and `test_security_minor_llm.py` (written red first: 10 of 14 failed before the fixes). `pyarrow` is not installed in this environment, so the Parquet upload row-cap case is skipped here (the code path is the same helper as CSV; run it where pyarrow exists).

## Low findings in security-audit.md (16)

All 16 were fixed by earlier packages and checked against current code; nothing left open. DC-6, DC-7, DC-8 (sdc), AU-5 to AU-10 (sau, incl. fix round), LL-3, LL-4, LL-5 (sll, incl. fix round), FL-3, FL-4, FL-5, FL-6 (sfl). Two follow-ups from them are done below (DC-6 header ruling, FL-6 orphan sweep).

## Items

| Source | Item | Status |
|---|---|---|
| sfl minor 1 | zip entry-count cap | Done. `upload_max_zip_entries` (10,000), 413 |
| sfl minor 2 / review | upload-route row cap | Done for CSV and Parquet (`upload_max_rows`, 10M, 413). Excel skipped: the upload route reads only 5 rows and never counts rows; a count means reading the workbook (read path, sdc2 area) |
| sfl minor 3 | `refs/pr/*` sha accepted | Skipped: documented in the module docstring; empty revision uses the pinned sha. A per-model allowlist is a product call |
| sfl minor 4 | orphan sweep for plot cache | Done. `sweep_orphan_plot_caches`, run at startup, 24 h grace |
| sfl minor 5 | artifact file count in restore | Already done in fix round (`restore_max_members`) |
| sfl Important 1, 2, saved specs | restore caps, rollback honesty, migration | Already done in fix round (7c2b5b0e, d8bf86e3) |
| sdc ruling / minor 2 | header masking only for non-editors | Done. Editors (superuser and `SQL_RUN_ROLES`) see header values; others masked. Only `headers` is revealed; `password`, `params` keys stay masked for all. Existing DC-6 test updated |
| sdc minor 1 | redact `url`, `dsn`, nested dicts | Done. Userinfo and credential-like query params masked for everyone; nested mappings recursed. `next_page_token` cosmetic case left as is |
| sdc minor 3 | `upload_is_shared` O(N) | Skipped: `datasources/uploads.py` (sdc2 area) |
| sdc minor 4 | `load_csv` echoes path | Skipped: `runs/plans.py` data-source read path (sdc2 area) |
| sdc minor 5 | secret/connection delete scoping | Skipped: confirmation only, in saz/sdc2 territory |
| sdc minor 6, Important 1 | role gating on create; workspace-prefixed upload keys | Skipped: AZ-1 (saz) and the upload key layout (sdc2) |
| snet minor 1, 2 | allowlist doc; redirects off | Already done in fix round |
| snet minor 3 | Teredo | Verified already blocked (not a global address); pin test added |
| snet minor 4 | header denylist | Skipped: accepted by the reviewer (GET-only plus egress block) |
| sll minor 1 | ZWJ/ZWNJ stripped | Done. Kept between non-ASCII letters, marks or symbols; still dropped between ASCII or at the edges |
| sll minor 2 | 120-char name collisions | Done. Later duplicates get `#<index>` |
| sll minor 3 | `risk_flags`, `suggested_config_json`, links | Done for both fields, `mailto:`, reference-style links and one nested paren level. Bare domains skipped: too many false positives (`pandas.DataFrame`) |
| sll minor 4 | limiter before validation | Skipped: `api/llm.py` gate lines overlap saz (AZ-1/AZ-5) |
| sll minor 5 | route test for postprocess wiring | Done (`test_security_minor_llm.py`) |
| sll minor 6 | rate-limit test settings cache | Skipped: already safe (every fixture clears the cache) |
| sau minor 1 | per-row migration UPDATE | Skipped: fine at current volumes; editing an applied migration is not worth the risk |
| sau minors 2 to 6 | `_value`, dummy hash, 403, token_version, test rename | Already done in fix round |
| sau open 1 | API-key workspace binding | Skipped: saz files (`workspaces.py`, `project_access.py`) |

## Settings added

`PYCARET_UPLOAD_MAX_ZIP_ENTRIES`, `PYCARET_UPLOAD_MAX_ROWS`.
