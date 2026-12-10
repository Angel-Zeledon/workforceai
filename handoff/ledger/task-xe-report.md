# Task XE report: accessibility fixes, group E (settings, admin, shared UI)

Worktree `.worktrees/sv2-xe`, branch `feat/studio-v2-xe`, base `38ee22fa`. Not pushed or merged.

## Commits

| SHA | Scope |
|---|---|
| `fb48f77d` | Shared `Dialog.tsx` + `Dialog.test.tsx`, `index.css` (E1, E3, E6 classes, E13, E16) |
| `684ecb3a` | `Layout.tsx`, `CommandPalette.tsx` + tests, `common` keys (E2, E4 nav, E7, E8) |
| `bb1f5ff8` | Admin / automation pages: audit-log disclosure, table scroll, labels, headings, colour sweep (E5, E11, E12, E14, E15, E4) |
| `7d42b176` | Auth, account and usage pages, AI Advisor, InfoIcon / InfoTooltip (E6, E9, E10, E17, E4, plus B8 on E-owned files) |

## For groups A, B and D: the `Dialog` contract

The props API is backward compatible. `title` and `description` now accept `ReactNode` (strings still work), and there is one new optional prop, `initialFocusRef`. What the dialog now does:

- The panel is the `role="dialog" aria-modal="true"` element. It is named by the title through `aria-labelledby` and described by `description` through `aria-describedby`. The ids come from `useId`, so nested dialogs never share an id.
- On open, focus goes to the first match in this order: `initialFocusRef`, then `[autofocus]` / `[data-autofocus]`, then the first enabled input, textarea, select or non-close button, then the panel itself (`tabIndex=-1`).
- Tab and Shift+Tab cycle inside the panel. Focus that leaves the panel is pulled back. Portalled popovers (`role=tooltip|menu|listbox|dialog`) are exempt.
- On close, focus goes back to the element that had it when the dialog opened.
- A module stack tracks open dialogs. Only the topmost one handles Escape and Tab, so one Escape closes one dialog. Escape is ignored when a child has already called `preventDefault()` on it.
- Bug fix: the open effect no longer re-runs on every parent render. Before, an inline `onClose` gave the effect a new dependency on each render, so it refocused the first field while the user was typing in a later one.
- Close button classes are fixed (E16) and the panel border now has a dark variant.

Migration tip: delete the bespoke overlay, Escape and focus code, then render `<Dialog open onClose title={...} description={...} footer={...}>`. To keep a custom header icon, pass it inside `title`.

## Findings fixed

| ID | Fix |
|---|---|
| E1 | Shared Dialog, as described above. 9 keyboard tests in `components/Dialog.test.tsx`. |
| E2 | CommandPalette is now a named modal dialog using the combobox pattern: the input has `role=combobox`, `aria-label`, `aria-controls`, `aria-expanded` and `aria-activedescendant`; results are a `role=listbox` of `role=option` items with `aria-selected`. A `role=status` region announces the result count (plural keys). Tab stays on the input. Escape closes only the palette and returns focus to the opener. Inline light-only colours are replaced with theme classes. 4 tests in `CommandPalette.test.tsx`. |
| E3 | `.hint` and `.muted` use `dark:text-ink-400`. A `:where(html.dark) .text-ink-500` rule (single-class specificity, so explicit `dark:`, `hover:` and `group-hover:` variants still win) makes every undarkened `text-ink-500` read as ink-400 in dark mode. This covers the 628 usages app-wide without a sweep and without changing token values. I checked that no `text-ink-500` sits on a `dark:bg-white/ink-50..200` surface. |
| E4 | `.input` and `.input-bare` placeholders are ink-500 in light and ink-400 in dark, and a light-mode rule lifts any `placeholder-ink-400` to ink-500. Layout nav headings (5) and the Select chevron changed. `text-ink-400` text in E-owned files changed to `text-ink-500 dark:text-ink-400`. `text-ink-900/800/700` without a dark variant in E files (Webhooks, ExperimentTemplates, WorkspaceMembers, AIAdvisorWidget) gained one. |
| E5 | AuditLogViewer: the first cell holds a disclosure `<button aria-expanded aria-controls>` with a chevron and a translated `aria-label` (action + time). Row click still works for mouse users. Status tones use danger-700/warn-700 with -400 in dark. New keyboard test in `AuditLogViewer.test.tsx`. |
| E6 | `.error`: danger-700 / dark danger-400. Light pills: -700 text, dark -400. Every `text-red-600`, `text-danger-500/600`, `text-success-500/600` and `text-warn-500/600` text in E files (AccountSettings x7, UsagePlan x3, Signup x2, LLMSettings, Connections, Secrets, GitRepositories, Schedules, Webhooks, QueueAdmin, AdminUsers, ApiKeysScreen, BackupRestoreCard, WorkspaceMembers) became `-700 dark:-400`. |
| E7 | "Skip to content" link (`common:skipToContent`) is the first focus stop and moves focus to `<main id="main-content" tabIndex=-1>`. After an in-app navigation, focus goes to the page `h1` (or `<main>` while the page loads). This is skipped when focus is already inside `<main>` or a modal is open. Headings focused this way show no ring. |
| E8 | Workspace switcher: the trigger has `aria-haspopup`, `aria-expanded` and `aria-controls`. Escape returns focus to the trigger. The current workspace has `aria-current="true"` next to its existing check icon. The outside-click timer is now cleared on unmount. |
| E9 | Login, Signup, ForgotPassword and ResetPassword errors use `role="alert"`. On Signup, the password field has `aria-describedby` pointing at the rule and `aria-invalid` when the rule fails. The confirm field links to an announced mismatch message. On ResetPassword, both fields link to the problem text and carry `aria-invalid`. Links inside sentences are underlined and use accent-700 / dark accent-400. |
| E10 | AI Advisor panel is `w-full sm:w-[380px]`. The close control is a lucide `X` (`aria-hidden`). The quick-jump arrows are lucide icons, and the "→ " glyphs were removed from the `common` strings. Accent links use accent-700 / dark accent-400, and the inline link is underlined. |
| E11 | `overflow-x-auto` wrapper inside the `overflow-hidden` card for the tables in AdminUsers, ApiKeysScreen, AuditLogViewer, QueueAdmin (x2), Secrets, Webhooks, WorkspaceMembers and Schedules. ExperimentTemplates (audit B7) and Lineage (audit A6 "verify") are E-owned files and got the same wrapper. |
| E12 | WorkspaceMembers role select has `aria-label` "Change role for {member}". For the last admin, the disabled reason is shown as a visible hint and wired with `aria-describedby`; the disabled Remove button gets an sr-only reason. The Approvals comment textarea has `aria-label`. `ui/Select` props now require `aria-label`, `aria-labelledby` or `id` at the type level, and every existing caller already complies (typecheck passes). |
| E13 | Global `prefers-reduced-motion: reduce` block: animations and transitions are near-instant, `animate-ping/pulse/bounce` are off, and `animate-spin` keeps turning at 1.5 s because it signals busy state. |
| E14 | GitRepositories and Secrets empty-state headings changed from `h3` to `h2`. |
| E15 | The ApiKeysScreen `✓` glyph became a lucide `Check` (`aria-hidden`). |
| E16 | Done in Dialog. |
| E17 | UsagePlan meters have `aria-valuetext` ("8 of 10, near limit" / "at limit") and a visible `pill-warn` / `pill-danger` badge at 80% and 100%. |
| B8 (E-owned files) | InfoTooltip and InfoIcon hit areas are 24px through a `before:` inset, with the glyph unchanged. The InfoIcon tooltip is hoverable: hover is tracked on the wrapper and `pointer-events-none` is gone. A tap opens it. The border now has 3:1 contrast. |

`lang`: the audit verified that `i18n/index.ts` already sets `documentElement.lang` on `languageChanged`, so nothing was needed.

## i18n

New keys in en and es, all in E-owned namespaces:
- `common`: `skipToContent`, `commandPalette.{label,inputAria,resultsLabel,resultCount_one/_other}`; the `aiAdvisor.jump*` values lost their "→ " prefix.
- `admin`: `auditLog.detailsAria`, `workspaceMembers.roleAria`.
- `automation`: `approvals.commentAria`.
- `settings`: `usagePlan.{nearLimit,atLimit,meterValue,meterValueNear,meterValueAt}`.

I added no keys to `auth`, `account` or `nav`; those are phase-A namespaces and stay frozen. The parity test passes.

## Tests

- New: `components/Dialog.test.tsx` (9), `components/CommandPalette.test.tsx` (4), `components/Layout.a11y.test.tsx` (3), plus one keyboard case in `pages/AuditLogViewer.test.tsx`.
- Adjusted:
  - `components/sharedUi.i18n.test.tsx`: the palette input is queried by the `combobox` role.
  - `pages/AuthPages.test.tsx` ("blocks passwords over 72 bytes"): paste instead of typing 146 characters. The test took about 4.2 s alone against the 5 s timeout, and in a full-file run it timed out and leaked keystrokes into the next test.
- Green, in batches of 2-3 files: Dialog, CommandPalette, Layout (3 files), sharedUi, AccountSettings, ApiKeysScreen, AuditLogViewer, AuthPages, ConnectionsMaturity, UsagePlan, WorkspaceMembers, admin/automation/settings/shell i18n, ui/ui, ui/layout, i18n parity.
- `npm run typecheck` is clean. ESLint is clean on the changed files.

## Files outside group E

None edited. The auth pages (Login, Signup, ForgotPassword, ResetPassword), AccountSettings and UsagePlan are phase-A shell screens that the audit assigns to group E. I changed only classes and ARIA there, plus new `settings` keys for UsagePlan.

## Notes for other groups and the merge

- Group A owns `AIAdvisorWidget.tsx:200` per A7. The file is E-owned and that line is already fixed here, so group A can drop it.
- The `:where(html.dark) .text-ink-500` safety net in `index.css` means groups A to D do not need to add `dark:text-ink-400` next to a bare `text-ink-500`. They still need to fix `dark:text-ink-500` / `dark:text-ink-600`, which are explicit and win over the rule, and every `text-ink-400` in light mode.
- `DriftAnalysisModal.test.tsx:114` asserts `text-success-500` (group D). It is unaffected by this branch, but D will probably change it under D5.
- Still open: Layout's mobile drawer, user menu and theme picker keep their own focus logic. The audit marks them OK, so I did not touch them.
