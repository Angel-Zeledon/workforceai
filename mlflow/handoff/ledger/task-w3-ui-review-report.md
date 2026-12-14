# W3 ui-review: UI review and usability fixes

Branch `feat/w3-ui-review` (worktree `.worktrees/w3-ui-review`), base int22 `e96d35a25`; merge of `feat/studio-v2-int22` is a no-op (already up to date). Web only, no migration. Nothing pushed.

Findings (123 pages, per-page appendix): `ui-review-findings.md`. Glossary en+es: `ui-glossary.md` and `apps/web/src/i18n/glossary.ts`. Release notes: section "ui-review" in `release-notes-int21.md`.

## Done
- Shared: `ErrorBanner` (with "how to fix" lines, en+es), `FormSection`, `useConfirmAction`; `RetryErrorCard` delegates to ErrorBanner.
- About 200 error lines through ErrorBanner (105 files); 15 `window.confirm` and 34 one-click destructive buttons now use the in-app dialog.
- Terminology en+es to the glossary (Recipes, Endpoints, Models, Statistical tests, Workflows, Retry), empty states with next step (6 pages), NotebookServers advanced options, help tips for Recipe and Run, SSO card P1 fix, run-chart leave guard.
- Existing tests updated for renamed strings; new `components/ui/uiReview.test.tsx`, `i18n/glossary.test.ts`.

## Checks
Pending: integrated web build. Per owner instruction no node Docker run was executed (tsc, eslint, vitest all unrun). Risk to check first: duplicate or unused imports from the codemods, `{dialog}` placement in the 42 files using `useConfirmAction`, tests asserting old strings not found by grep, tests that now see an extra `role="alert"` from ErrorBanner.

## Open
See "Open" in `ui-review-findings.md` (machine to Worker copy, Experiment/Training job to Run, AdvancedSection on the other long forms, auth wording, a few unconfirmed actions).
