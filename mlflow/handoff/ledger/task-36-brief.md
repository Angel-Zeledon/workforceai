## Task 36: Interface languages (English + Spanish)

**Do:** `react-i18next` (ADR), extract every user-facing string in
`apps/web` into `en` and `es` catalogues, language picker in the user menu
and `/account`, browser-language default, dates/numbers formatted per locale.
Legal pages stay English-only with a note (translations need legal review).
A test that fails when a component renders a raw untranslated literal in the
covered screens.
**Depends on:** all other web tasks (runs last).

**Controller notes (phased for parallelism):**
- Phase A (this agent, worktree sv2-t36, base 5ca28928): i18n infrastructure only — deps (react-i18next + i18next + browser language detector; pin exact versions ≥2 weeks old), ADR at top of docs/revamp/DECISIONS.md, `apps/web/src/i18n/` setup with namespaced catalogues (one JSON per area: common, nav, auth, account, data, studio, runs, deploy, monitoring, settings, billing...), typed `t` keys if cheap, locale-aware date/number helpers replacing ad-hoc toLocaleString/Intl calls in a shared util, language picker in the user menu and /account (persisted per user if the API has a prefs field, else localStorage), browser default, legal pages note, and the "no raw literal" test harness (a helper that renders a component under a pseudo-locale and fails if visible text isn't from the catalogue). Convert ONLY the app shell (layout, nav, user menu, account page, auth pages) as the reference pattern. Write `docs`-free extraction guide at `.superpowers/sdd/2026-11-11-studio-v2/task-36-extraction-guide.md` (conventions, key naming, how to add the no-literal test per page) so Phase B agents can fan out per page group.
- Phase B (later, several parallel agents): extract strings per page group; T28/T29 pages after they merge.
- Spanish copy: natural Latin-American Spanish, concise, consistent terminology (e.g. "experimento", "ejecución"→ prefer "run" kept as "ejecución", "modelo", "despliegue"); ML terms that are standard in English stay English where Spanish users expect them (AUC, F1, pipeline, dataset is fine as "conjunto de datos" — be consistent; record the glossary in the guide).
