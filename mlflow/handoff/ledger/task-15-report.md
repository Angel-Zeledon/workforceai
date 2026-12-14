# Task 15 report
Status: DONE_WITH_CONCERNS. Branch feat/studio-v2-t15 (t11 merged first).
Changes: typed profile quality/leakage/class_balance/suggested_task in endpoints.ts (+ optional target_column arg on profile());
new components/DataQualityPanel.tsx (+ dataQuality.helpers.ts): score + weighted component breakdown, leakage findings with strength/measure, strongest associations, sampling/capping notice, duplicate columns, class balance, suggested task with reason (task null => "No task suggested" + reason), notice when no target;
DataProfile.tsx: Quality KPI tile, Quality tab uses panel, card border tokens; NewExperiment.tsx: profile fetched for selected dataset, suggested TASK pre-selected until user picks one, reason always shown, target untouched;
DataProfile.test.tsx (3 tests).
Verification: typecheck, lint, build OK; vitest 176/176 (one unrelated flaky failure in first full run under load, passed on rerun).
Concerns: upload/connect flow (WorkspaceDetail) and Datasets.tsx not restyled (time-box); NewExperiment's autoDetectTarget left as-is; with no recorded target the suggestion is clustering and gets pre-selected (per server rule); "new pipeline" flow (PipelineStudioList) not touched (off-limits).
Release notes (ADDED): Data profile page shows deterministic quality score with breakdown, leakage/duplicate-column/class-balance findings with the triggering statistic, and a suggested task (pre-selected, overridable, in New Experiment).

## Fix round 1
Changes:
1. NewExperiment: task pre-selected only when suggestion.target is non-null; otherwise reason shown ("Not pre-selected (no target known)"). Profile re-requested with target_column when the user explicitly picks a target (auto-detected guess is never sent). touched/picked/applied state is keyed by dataset id so it resets on dataset change; explicit task choice never overwritten. Wizard now shares DataProfile's query key/params (sample 25) when no target picked. Removed glyph check mark; TaskPill has aria-pressed.
2. Restyle: DataSourcesSection (the upload/connect flow; lives here, not WorkspaceDetail) rewritten with Button/Card, lucide icons, themed empty state, wrapping rows; Datasets.tsx with Card/Button/lucide/empty boxes; DataProfile tabs now SegmentedControl, Card loading/error/empty states.
3. Tests: new NewExperiment.test.tsx (5 tests: pre-select with target; none with null target; none with null task; late profile does not override explicit choice; target pick re-requests with target_column, mock honours it). DataProfile test updated for radio tabs.
Minors: penalty/weight line wraps (flex-wrap); #ececef/#f1f1f3 left as literals (Card in Task 3 uses the same literals, no token exists); query key reused.
Command: cd apps/web && npm run typecheck && npm run lint && npm test && npm run build
Output: typecheck/lint clean; Test Files 32 passed, Tests 181 passed; build succeeded.
