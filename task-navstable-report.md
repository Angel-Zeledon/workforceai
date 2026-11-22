# task-navstable report

Branch: feat/studio-v2-navstable. Goal: one stable sidebar on every screen.

## What changed (apps/web)
- `src/nav/routes.ts`: `PROJECT_NAV` / `WORKSPACE_NAV` replaced by one `MAIN_NAV`
  (Projects, Overview, Data, Pipelines, Runs, Models, Deployments) with a `scope`
  per item; `MOBILE_TAB_SECTIONS` (Overview, Data, Runs, Deployments);
  `navItemsFor()` returns `MAIN_NAV` for both levels (command palette keeps working).
- `src/nav/stableNav.ts` (new): `resolveNavTarget` decides each item's target:
  current project, else remembered project (nav memory), else picker for
  Overview/Pipelines/Runs, else the workspace page (Data/Models/Deployments, which keep
  the `?project=` filter). Projects always goes to the project list.
  `requestProjectPicker()` fires a window event.
- `src/components/Layout.tsx`: renders the fixed list (no skeleton, no per-level
  filtering); items without a project render as buttons that open the picker;
  active item always from the registry section; mobile tabs are fixed
  (Overview, Data, Runs, Deployments, More = Projects, Pipelines, Models, Settings, account).
- `src/components/ContextSwitcher.tsx`: listens for the picker event and opens its
  menu; with no project selected shows "Choose a project" under the workspace name.
- `src/components/MobileTabBar.tsx`: `TabItem.onSelect` (button instead of link).
- i18n: `nav.context.chooseProject` (en, es).
- Spec: appended "Revision 2026-11-22: stable sidebar" to
  `docs/superpowers/specs/2026-11-21-navigation-design.md`.

## Tests
- New `src/nav/stableNav.test.ts`; `src/nav/resolve.test.ts` and
  `src/components/Layout.test.tsx` rewritten from 4-vs-6 to the stable 7
  (workspace page without project, remembered project, mobile fixed tabs).

## Verification
See final status in the commit message / handoff.
