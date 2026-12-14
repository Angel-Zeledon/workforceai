## Task 33: Text features done properly

**Do:** Rename the current "Embeddings" step to what it really computes
(gap analysis §6.4), and add a real sentence-embedding step behind an
optional `text` extra (ADR; small default model, CPU), with caching of the
model download and a clear error when the extra is missing. Tests skip
without the extra.


**Controller notes:** Worktree `.worktrees/sv2-t33`, branch `feat/studio-v2-t33`, base 1b550e48. The gap analysis is under docs/ (grep for "6.4" / "Embeddings"). The rename must keep backward compatibility for saved pipeline specs that reference the old step id (alias or migration of stored specs) and update the web step catalogue/labels and parameter help if they reference it. ADR text goes in the report.
