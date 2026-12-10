## Task 32: Neural networks (deep learning estimators)

**Do:** Land branch `feat/deep-learning-estimators` (uncommitted WIP in
`.worktrees/deep-learning`: `packages/engine/pycaret/deep/`, container and
supervised changes, an optional dependency). Commit the WIP there, merge,
finish behind an optional extra (ADR), make the models appear in the
catalogue (family "Neural networks") only when the extra is installed, tests
skip without it.
**Depends on:** Task 1.


**Controller notes:** Worktree `.worktrees/sv2-t32`, branch `feat/studio-v2-t32`, base 1b550e48. The WIP lives uncommitted in `.worktrees/deep-learning` (branch `feat/deep-learning-estimators`, based on an older main): commit it there first so it is not lost, then bring it onto sv2-t32 (merge or port — the old branch base predates studio-v2; port by hand if a merge drags in unrelated history). The uv.lock / pyproject changes must be regenerated against the current tree, not copied. Catalogue (Task 1) must show family "Neural networks" only when the extra is importable. ADR text goes in the report (implementers don't edit docs/revamp/*).
