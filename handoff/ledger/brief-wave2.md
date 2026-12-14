# Brief: persona wave 2 (2026-12-14)

Same rules as handoff/ledger/brief-wave1-personas.md (read it all: rules, target "every PARTIAL/ABSENT matrix row → REAL", tests in Docker, report format) with these differences:
- Base: `feat/studio-v2-int22` at the commit your worktree was created from (INT22b is in progress there; at the end `git merge feat/studio-v2-int22` again to pick up newer integration commits, resolve, re-run your tests). Branch `feat/w2-<package>`, worktree `.worktrees/w2-<package>`.
- Spec: handoff/research/personas-gaps-2026-12-13/waves.md (your package section) + matrix.md rows it names + follow-up lines in handoff/ledger/progress.md that mention your package.
- Alembic ids (down_revision = the single head on your base; check): catalog 7141635a6d88 · rag-connectors c56ac0cde771 · genai-compat 6e7e7e2b9ea5 · ops-fleet 033c7586aaf7 · perm-coherence 2cdeb324ffd5 · bi-depth 08e28c20ab25 · onboarding-personas 86b86dbb1d6b · api-ui-rest cb99a24d08f8.
- The rig now has 4 slots and 2 node slots; still one run of yours at a time. Commit before each run.
- genai-compat only: the official `mlflow` client may be installed ONLY inside a throwaway Docker test image for conformance tests (decisions-2026-12-13.md #1); never in pyproject/uv.lock/product images.
