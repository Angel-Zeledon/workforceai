# Task UIL - UI leftovers (branch feat/studio-v2-uil, base 7aa6e145)

## Out-of-group a11y items (xa-xe)
| Item | Status |
|---|---|
| A6 Connections table scroll wrapper | already fixed / n.a.: no table in Connections.tsx |
| A6 Lineage table wrapper | already fixed (xe E11) |
| A8 Lineage + Connections empty-state h3 after h1 | done (h2) |
| A7 AIAdvisorWidget text-ink-400; xc lines 146/188 ink-900 dark variant | already fixed (dark:text-ink-50 present) |
| A7 ModelLibrarySection ink-400 | already fixed |
| B7 ExperimentTemplates / ModelLibrarySection table wrapper | already fixed |
| B5 ModelLibrarySection task select aria-label | done (new key models:modelLibrary.taskAria, en+es) |
| B8 InfoTooltip / InfoIcon hit area, hoverable | already fixed (xe) |
| Monitoring chart ariaLabel | done |
| Analyses showDataTable={false} (table already below chart) | done |
| DataProfile raw Plots | already fixed (role=img + aria-label on both) |
| AnomalyScoreCard | already fixed (ariaLabel, ink-500/dark:ink-400) |
| Dialog.tsx dependency (A1/E1) | already fixed |

## Remaining Low items (vqa / prod-visual-qa)
| # | Status |
|---|---|
| 7 tooltip wall of text | skipped: copy-length is a content decision; the Bayesian reason is already visible text (xb) |
| 10 runs table 524px at 375 | skipped: by design, scrolls inside its own overflow-x-auto wrapper, no page scroll |
| 11 sidebar truncation | done: title attribute on truncated nav labels (Layout.tsx, nav.json frozen) |
| 12 icon-only theme picker | done: ThemePicker showLabels on /account (compact icon-only kept in user menu) |
| 13 home height | done (partial): completed checklist steps hide their hint, tighter rows |
| 14 WS token in URL | skipped: lives in api/client.ts / run events hook, needs backend ticket auth; APPUX territory |
| 15 smoke run failed | skipped: backend/info |

## Needs files owned by APPUX
- #14: move the run-events WebSocket JWT out of the query string (api/client.ts plus server support).
