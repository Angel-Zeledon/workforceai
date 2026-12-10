# Task 36 phase A — report

**Status:** DONE (phase A). Worktree `sv2-t36`, branch `feat/studio-v2-t36`,
base `5ca28928`. Nothing was pushed or merged.

## Commits

| SHA | Content |
|---|---|
| `51e5893f` | feat(web): i18n infrastructure. Deps, `src/i18n/` (init, resources, typed keys, format helpers, pseudo-locale harness, test setup), all 15 namespaces registered (en + es), catalogue parity tests. |
| `de17b962` | feat(web): translated the app shell, auth pages and /account. Also the language and theme pickers, the legal note, the cookie notice, not-found, and the Dialog / Pagination / Slider primitives. Adds no-literal tests. |
| `b5aeeb36` | docs(revamp): ADR at the top of DECISIONS.md and a release-notes line in the Studio v2 session. |

## What landed

- **Dependencies, pinned exactly and all at least two weeks old:**
  `i18next` 26.5.11, `react-i18next` 17.1.9,
  `i18next-browser-languagedetector` 8.2.3. npm had pulled
  `@babel/runtime` 7.29.14, published 2026-11-11. I edited the lockfile by
  hand to 7.29.10 (2026-10-07), which satisfies react-i18next's `^7.29.7`.
- **`apps/web/src/i18n/`:** synchronous init with bundled JSON. Detection
  order is localStorage `pycaret-lang`, then the browser language (region
  stripped), then English. `<html lang>` stays in sync. Typed `t()` keys
  come from the English catalogues. The server has no user preference
  field, so the choice is stored per browser.
- **`format.ts`:** date, relative-time and number helpers. They use the
  browser's region when it matches the active language, otherwise `en-US` /
  `es-419`. The 46 files with ad-hoc `toLocale*` / `Intl` calls are listed
  per phase-B group in the guide, marked ★. They are not replaced yet, so
  that phase-B agents do not hit merge conflicts.
- **`testing.tsx`:** `renderPseudo`, `expectNoRawLiterals`,
  `findRawLiterals` and `pseudo()`. The pseudo instance is kept off the
  global react-i18next slot. The harness checks text and the `aria-label`,
  `title`, `placeholder` and `alt` attributes. `allow` takes whole-segment
  matches, and `data-i18n-ignore` skips a subtree. The harness has its own
  positive and negative tests. It caught a real leftover in `Dialog`, which
  is now fixed.
- **Language picker:** in the user menu, under the theme picker, and as a
  "Language" card on /account. Language names are shown as endonyms
  ("English", "Español").
- **Legal pages:** the body stays English and is marked `lang="en"`. The
  page chrome is translated. Non-English readers get a translated note
  saying translations need legal review.
- **Extraction guide:** `task-36-extraction-guide.md` covers namespace
  ownership, key naming, conversion rules, the test recipe, the EN to ES
  glossary and the five groups with file lists.

## Tests run

All passed:

- `i18n.test.tsx` (23)
- `Layout.test.tsx` (16) and `Layout.i18n.test.tsx` (2)
- `shell.i18n.test.tsx` (12)
- `AuthPages`, `EmailPages`, `AccountSettings`, `Setup`, `AuthGate`
- `ui/layout`, `ui/ui`, `pagination`

Also clean:

- `npx tsc -p tsconfig.app.json` (apart from the pre-existing errors below)
- full `npm run lint`
- `npx vite build`

I did not run the whole web suite, as instructed.

## Concerns

1. **The typecheck already failed before this task.**
   `src/components/deploy/BatchPredictPanel.tsx` has 16 TS errors: the
   `useQuery` + `track()` inference resolves to `{}`. It fails the same way
   on the `studio-v2` HEAD (`faa4d239`), so `npm run typecheck` and
   `npm run build` (`tsc -b`) fail regardless of T36. Someone should fix it.
   It belongs to group D's file.
2. **T29 files** (`ForecastSettings`, `AnomalyScoreCard`) are on
   `studio-v2` but not in this base. They are assigned to groups B and C.
   T28 files go to group B once T28 merges.
3. **CommandPalette and AIAdvisorWidget** are rendered by the shell but are
   left to group E. The Layout test mocks them.
4. **Not translated:** server error text and emails. They stay English.

## Proposed phase-B split

- A — Workspaces, projects and data
- B — Pipeline Studio and experiment setup
- C — Runs and results
- D — Models, deployments and monitoring
- E — Automation, settings, admin and shared UI (owns `common.json`)
