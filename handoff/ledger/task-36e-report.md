# Task 36 phase B, group E report (automation, settings, admin, shared UI, `common`)

Worktree `.worktrees/sv2-t36e`, branch `feat/studio-v2-t36e`. Base 67306f45,
fast-forwarded to `feat/studio-v2` b768af7e (new `formatFixed` / `formatBytes` /
`formatDuration`) as the coordinator asked. Nothing pushed or merged.

## Commits

| SHA | Scope |
|---|---|
| 44c9c941 | Shared UI (`common`): CommandPalette, AIAdvisorWidget, BackButton, InfoIcon + `sharedUi.i18n.test.tsx` |
| a8d27dfa | Phase-A review must-fixes: LegalPage note `lang`, TOC label, shell tests (Setup waits, AuthGate unreachable, LegalPage) |
| 28930ea1 | `automation`: Schedules, ExperimentTemplates, Webhooks, Approvals, Lineage, GitRepositories + `automation.i18n.test.tsx` |
| 6f1286ae | `admin`: AdminIntegrations, AdminWorkspace, WorkspaceMembers, AdminUsers, AuditLogViewer, QueueAdmin, BackupRestoreCard, WorkerLoadCard + `admin.i18n.test.tsx` |
| 93e7bff4 | `settings`: Connections, ConnectionForm (+helpers), Secrets, LLMSettings, ApiKeysScreen, UsagePlan (+helpers), PlanLimitNotice + `settings.i18n.test.tsx` |

## `common.json` (additions only, no renames or removals)

New top-level objects: `infoIcon`, `commandPalette` (with `commands.*`), `aiAdvisor` (with
`types.*`). Existing keys are untouched. The command palette reuses `nav:items.*` for
destinations whose label matches the sidebar.

## Notes and decisions

- `ui/*` (EmptyState, InfoTooltip, Tabs, SegmentedControl, Button, ...) and `Markdown.tsx` have
  no built-in copy: every string arrives as a prop, so they needed no change.
- InfoIcon's decorative "i" glyph is marked `data-i18n-ignore` (it is an icon, not copy).
- `<Trans>` tag names: `<link>` is a void element for the parser and renders an empty anchor.
  The AI Advisor uses `<newExperiment>`. Worth adding to the guide.
- Legal page: the coordinator's note said `lang="en"` for the template note, but the note's text
  follows the UI language (review Important 5), so it now gets `lang={currentLanguage()}`. The TOC
  `<nav>` is now `aria-labelledby` its translated "Contents" heading instead of the hard-coded
  English "Table of contents".
- `usagePlan.helpers.formatBytes` is now a re-export of the shared `formatBytes`. English output
  changes slightly ("1.5 KB" -> "1.50 KB", "25 MB" -> "25.0 MB"); `UsagePlan.test.tsx` was updated.
- `WorkerLoadCard` duration delegates to the shared `formatDuration`; metrics use `formatFixed`.
- Plan prices (`plan.price_label`) render exactly as the server sends them.
- English copy changes, all from enum mapping or shared formatting: member role selects show
  "Owner", "Project admin", ... instead of raw ids (values unchanged); the queue page's "last lock"
  is a locale relative time ("5 seconds ago" instead of "5s ago").
- API identifiers stay untranslated: schedule kinds, webhook event types, lineage kinds and
  relations, audit actions, Git provider names, connection product names.
- `connectionForm.helpers`: `KIND_SCHEMAS[*].label` is now a typed key under
  `settings:connectionForm.fields`; `useKindLabel()` translates the generic kinds (HTTP JSON API,
  CSV file). The English `kindLabel()` is kept for callers outside group E.

## Glossary additions

superuser = superusuario; backup = copia de seguridad; payload = contenido; viewer (role) = Lector;
edges (lineage) = relaciones; manifest = manifiesto; DB login = inicio de sesión;
service account = cuenta de servicio; schema = esquema; self-hosted = autoalojado;
manage billing = gestionar facturación; AI Advisor = Asesor de IA.

## Shared files outside group E (not touched)

- `components/AddDataDialog.tsx` and `components/DataSourcesSection.tsx` (group A) call the English
  `kindLabel()`; they should switch to `useKindLabel()` from `connectionForm.helpers`.

## Verification

- `npm run typecheck`: clean.
- `npx eslint --max-warnings 0` on every changed file: clean.
- Vitest: `sharedUi.i18n` (8), `shell.i18n` + `i18n.test` (39), `automation.i18n` (8),
  `admin.i18n` + `WorkspaceMembers` + `AuditLogViewer` (15), `settings.i18n` + `UsagePlan` +
  `PlanLimitNotice` (18), `ApiKeysScreen` + `ConnectionsMaturity` + `connectionForm.helpers` (7).
  Every no-literal test waits for loaded content before asserting.
- Leftover grep (JSX text plus `title|header|subtitle|label|description|placeholder|aria-label|alt|tooltip`
  string props) over all group files: no hits besides a `<`/`>` comparison false positive.
- Full `npx vitest run`: 594/595 tests pass, 81/83 files. The two failures are outside group E and in files this branch does not touch: `RunResults.test.tsx` fails to load (plotly needs `URL.createObjectURL` in jsdom), and `BatchPredictPanel.test.tsx` timed out under full-suite load but passes on its own (14/14).
