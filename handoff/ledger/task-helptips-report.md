# Task report: help tips ("(?)") across the web app

Branch `feat/studio-v2-helptips` (base int21 a1a85d53b).

## Result
- 480 new tips (en + es, each <= 320 chars): 680 -> 1160 entries in `i18n/locales/{en,es}/help/`. New areas: `account`, `analysis`, `platform`; the rest went into the existing areas (deploy, data, studio, runs, training, workspace, automl).
- ~190 files edited in `apps/web/src` (pages + components): form fields, selects, toggles, sliders, number boxes, settings panels, table headers, section titles.
- All 28 pages that had no tip now have them, except NotFound and GoogleCallback (no input or concept). HpoCharts has no text of its own; tips are on the OptimizationStudy cards.
- Shared `components/ui/HelpLabel.tsx` replaces the two different HelpLabel copies (old paths re-export it). The tip is always a sibling of the `<label>` (wrapping form uses `display: contents`); ~50 tips that sat inside labels were moved out. Cards that were whole-card links (AdminIntegrations, AdminWorkspace) now use a stretched link so the tip is not nested in the link.
- HelpTip/InfoTooltip checked: hover, keyboard focus, tap toggle, Escape, `aria-label` ("About X") and `aria-describedby` while open. No change needed.
- New test `i18n/helpCoverage.test.ts`: every HelpTip id used in code has en + es title/body, every string <= 320, en/es keys match, no plural-suffix keys in es.
- Per-page/per-form coverage: `handoff/ledger/helptips-audit.md`.

## Verification
Docker run `tips-4` (HEAD at that time): `tsc --noEmit` clean, `eslint . --quiet` clean, vitest 356 files / 3037 tests passed (EXIT 0). Earlier runs found and I fixed: duplicate/unused imports, `{{customer}}` placeholder in one tip (now `{customer}`), a Tab-key test, a Costs row selector, and label lookups by regex (`getByLabelText(/dataset/i)`) that also matched the new "About ..." button; those lookups are now anchored (`/^dataset/i`).

## Left / risks
- Controls generated from data lists (check-type lists, per-row switches, per-event checkboxes) have no individual tip.
- New tests that look a field up by label text with an unanchored regex can also match its "About ..." button; anchor the regex (`/^Name/`).
