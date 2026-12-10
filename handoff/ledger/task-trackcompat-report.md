# Report: trackcompat (WAVE14)

Branch `feat/studio-v2-trackcompat`, worktree `.worktrees/sv2-trackcompat`. Migration `5dded72bcf6d` (down `n1b3d5f7a9c2`). New dependencies: none (PyYAML already present; the official client exists only in the throwaway test image, installed at build time). Env vars: none new; new settings listed in the release notes.

## Built
Conformance harness; multipart uploads; metric alerts; dashboards; table and audio previews with a query route; MLflow-format model import and package-from-run; UI (Dashboards page, alerts, table viewer, serve box), en+es i18n, help tips, error strings; SDK and MCP additions; guide en+es; tests (pytest: boards, mpu, tables/media, mlmodel import, package from run; SDK; MCP).

## Not done
- The conformance harness had not obtained a test slot when this was written, so it has NOT been run against the 2.x or 3.x client; deviations it would reveal are unfixed. Run `TESTRIG=<main>/handoff/testrig handoff/testrig/conformance/run.sh <worktree> <label> 3x|2x`.
- Trace and prompt compat routes (genaiops mapping) are not implemented: the wire shapes should be taken from a real client run first.
- Frontend vitest tests were not written; web type-check was not run.
- NaN/Inf metric values are rejected with 422 (the client may send them); decide whether to store or skip.
- The runs importer does not yet download model files, so imported registry versions are still not servable.

## Seams
Alerts reuse monitoring delivery; model packages reuse dltrain import/serve; dashboards reuse report readers. No overlap with scale, integrations, automlplus, repro, platform.

## Owner questions
Should NaN metrics be accepted? Should dashboards/alerts get MCP write tools (currently read-only)?

## Update (follow-up round, 2026-12-09)
Done: NaN/Infinity metrics accepted (NULL = NaN, text in the API, left out of charts with a note; migration `5dded72bcf6d` makes metric values nullable); the runs importer packages MLflow-format models whose files came along (best effort, `servable` count); vitest tests for the table viewer, alerts panel, dashboards page and serve box. MCP stays read-only.

NOT run: all Docker runs stayed queued for over an hour because every shared test slot was held by other agents. Queued and still pending (they take the committed HEAD when a slot frees; logs land in `handoff/testrig/logs/`): `trackcompat-py1` (new pytest files, error codes, SDK, MCP), `trackcompat-ci1` (tsc + vitest), `conf-c3a` (3.x client conformance, log in the worktree's `handoff/testrig/logs/`). Consequently NOT done: the 2.x conformance run, fixes for conformance deviations, and the traces and prompts compat routes (their wire shapes must come from the real 3.x run). Nothing in this branch has been executed beyond static checks; expect fixes after the first test run.
