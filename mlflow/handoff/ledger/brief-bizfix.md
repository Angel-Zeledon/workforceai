# BIZ-FIX brief (owner: "corrige nuestra aplicación" after the business audit, 2026-12-07)

Read first: LEDGER/brief-common.md (all rules; NO local polling — submit runs and finish; commit trailer for
your model), then the audit files LEDGER/biz-audit-gtm.md, biz-audit-workflow.md, biz-audit-packs.md — only the
finding IDs assigned to you, but skim the rest so you stay coherent with neighbours.

OWNER DECISIONS (ground truth, override anything in the audits):
- No subscription plans. mymlflow is sold by a single LICENSE price. The hosted app gives evaluation accounts
  with ALL features and clear, visible usage limits. Ignore fiscal invoicing for now.
- Emails stay @mlflow.es; product name is mymlflow; domain mymlflow.com.

How to work:
- Implement the audit's proposed change for each assigned finding, adapted to the real code. Fix the LOGIC, not
  just copy. Keep it coherent with the rest of the product (same terms in UI, docs, MCP, API).
- Backwards compatible for stored data: migrations must be reversible; existing rows keep working; old API
  fields keep their meaning or get a deprecation path.
- No new features for their own sake. If a finding's proposal is larger than needed, implement the smallest
  change that removes the wrong premise. If something needs an owner decision, implement the safe default and
  list the question in your report.
- en+es UI copy and docs for anything user-visible; coded errors en+es; tests for each finding (deterministic
  synthetic data that demonstrates the corrected business behaviour, e.g. refunds netted, guest orders not merged).
- Commit in small steps (one finding per commit when possible). Then submit VPS runs with
  `bash LEDGER/vpspy-submit.sh <worktree> <label>-py1 "<test files>"` and, if web changed,
  `bash LEDGER/vpsci-submit.sh <worktree> <label>-ci1 ALL`. Write LEDGER/task-<label>-report.md:
  finding -> what changed -> commit -> tests, plus open questions. Then finish.
