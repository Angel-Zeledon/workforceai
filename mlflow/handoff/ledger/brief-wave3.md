# Brief: wave 3 + science tools (2026-12-14)

Rules: same as handoff/ledger/brief-wave1-personas.md (clean-room, permissive deps listed in report, en+es, "(?)" HelpTips everywhere, coded errors, OpenAPI tags, RBAC matrix, eval caps, LLM advisory, never docs/revamp, nothing about WorkforceAI, commit trailer for your model, no push/merge/force/--no-verify/hook tricks).
Base: `feat/studio-v2-int22` at e96d35a25 (INT22b: nav-personas shell, all wave-1 features, analyst/BI, agents). Branch `feat/w3-<pkg>`, worktree `.worktrees/w3-<pkg>`. At the end `git merge feat/studio-v2-int22` and resolve.
Alembic ids (down_revision = single head on your base, check): pwa-mobile fda9f44753ee · ui-review 8d61db906abd · collab-notebooks 0400a4b39118 · science-tools fcb25f86b2c5.
Plan context: handoff/ledger/plan-after-int22.md (PWA → UI review → responsive; science tools section), handoff/research/personas-gaps-2026-12-13/unity.md.
Tests (owner: "do the tests you can here; the rest stays for prod"): write tests; run ONE targeted Docker run of your own files via the main rig (`/Users/angel.z/Documents/angel/mlflow/handoff/testrig`), fix your failures once; if a run would wait >30 min, mark it "pending in prod". No full suites.
Done: report handoff/ledger/task-w3-<pkg>-report.md (+ committed copy) + release-notes section in handoff/ledger/release-notes-int21.md; reply ≤10 lines.
