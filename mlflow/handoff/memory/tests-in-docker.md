---
name: tests-in-docker
description: "Owner wants every language runtime, DB and test run in Docker containers, not installed on the Mac"
metadata:
  node_type: memory
  type: feedback
  originSessionId: b75675fa-25b5-4012-83a4-6e659de9346c
  modified: 2026-12-10T00:39:56.221Z
---

Owner (2026-12-09): "usa docker para todos los lenguajes, db, etc". Don't install Python/Node deps or databases on the host; run pytest, vitest/tsc/eslint/build, Postgres and Redis in containers.

**Why:** keep the Mac clean; the host Python is 3.15 (no wheels for some deps) and the project targets 3.13.
**How to apply:** use the rig in `handoff/testrig/` (build-py.sh → image mymlflow-pytest:<lockhash>, run-py.sh / run-node.sh stream `git archive HEAD` into the container, services.sh starts pg+redis on network mymlflow-test; logs in handoff/testrig/logs). See [[studio-v2-effort]].


Update, 2026-12-14 (owner): "sin pruebas, pruebas en prod". Stop the full test campaigns and per-branch test runs, and finish the code. The owner tests in production. Keep only a minimal safety net before handing off: Alembic chain on Postgres, the web build, and an API import/boot smoke, in one short Docker run. Never run destructive migrations without the prod backup step in the deploy recipe.
Clarified the same day: "haz las pruebas que puedas aquí y las otras si no las dejas en prod". Each branch runs its own targeted tests once, and if the rig would block for long, skips them and marks them pending-in-prod. No full campaigns. A final safety run is still required.
