# WAVE 14 (2026-12-09, Mac) — DS/MLE parity, batch 4
Read first: handoff/ledger/brief-int21b-session.md (ALL rules: licensing clean-room, permissive deps only, en+es,
HelpTips <= 320, no _many, OpenAPI tags with descriptions, coded errors en+es, evaluation caps not plan gating,
never docs/revamp, never push, Docker-only for every runtime), brief-wave11.md, and
handoff/ledger/parity-gaps-after-wave13.md (your branch's rows + scope). Also decisions-2026-12-09.md.
Base: feat/studio-v2-int21 @ 8e3bde602 (INT21b: waves 1-12 + wave13 notebooks/dltrain/tracksrv merged; seams in
pycaret_server/seams.py; Alembic head n1b3d5f7a9c2). Not yet in your base (integrating in parallel, don't duplicate,
define thin interfaces + note seams): scale (ExecutionBackend in scale/backends.py), integrations, automlplus,
repro/costs, platform (RBAC/2FA/SAML incl. SLO/signed AuthnRequest, SCIM, Helm, Terraform AWS/GCP/Azure).
FIRST check what exists and EXTEND it. Design note handoff/ledger/design-<name>.md first.
Migrations: down_revision = n1b3d5f7a9c2, NEW unique 12-hex id (check uniqueness with git grep across refs/heads/feat/studio-v2-*).
Deliver: backend + REST + UI en+es + docs en+es + SDK + MCP read tools + tests (pytest + vitest).
Tests: you MAY run your own new test files in Docker via handoff/testrig/run-py.sh / run-node.sh (committed HEAD,
unique labels <name>-pyN/-ciN, max 3 concurrent slots shared by everyone — be frugal: run at the end, fix, rerun failures only).
Report handoff/ledger/task-<name>-report.md (main checkout path) + committed copy: built, not done, deps+licenses,
env vars, migration ids, seams, owner questions. Commit trailer: Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
