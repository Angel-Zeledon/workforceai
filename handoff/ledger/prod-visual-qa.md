# Prod visual QA - https://mlflow.es (2026-11-15)

Method: real Chrome via devtools, 1440x900 and 375x812, light/dark, es/en. Pages: login, ws home, project, experiment, Pipeline Studio (Algorithms step + "?" tooltip), run, run results, deployments, drift, usage & plan, account. Screenshots in `qa-shots/`.
Coverage gaps: trial detail (the only run failed; no successful trial exists), login in dark/mobile, deployments with data (none exist). Dark mode cannot survive a reload (see #2), so dark was tested in-session via the account theme picker. Sweeps covered every page in the 8 theme/lang/width combinations except dark+en at 1440 (reload resets dark).
No horizontal page scroll on any page at 375 or 1440. No JS console errors beyond the 404 below.

| # | Page | Mode/lang/width | Issue | Sev | Likely file |
|---|------|-----------------|-------|-----|-------------|
| 1 | Drift dashboard | all | Reports list calls `/deployments/{workspaceId}/drift-reports` (workspace id passed as deployment id) -> 404 x2, raw English "deployment not found" shown in red even in Spanish. Reports never load. (drift-light-1440-es.png) | High | `apps/web/src/pages/DriftDashboard.tsx:111` (`driftApi.list(wsId)`), `api/endpoints.ts:1656` |
| 2 | All (theme picker) | dark, any | Theme picker offers Oscuro/Sistema, but `main.tsx` forces `theme:'light'` on every load, so the choice is lost on reload (stored value is overwritten). Dark itself looks fine (home-dark-1440-es, project-dark-375-en). Either persist or hide the picker. | High | `apps/web/src/main.tsx:19-20`, `components/PreferencePickers.tsx` |
| 3 | Run detail | light/dark, es/en | Prod bundle shows "sparkles" emoji in the "Diagnostico con IA" heading (`<h2 class="text-sm font-medium">`). Source already uses the lucide Sparkles icon, so prod is stale for this component: redeploy. | Medium | `components/FailureDebuggerCard.tsx:34` (fixed in source) |
| 4 | Cookie notice (all pages, esp. Studio) | 1440, es | Fixed bottom-left card covers sidebar items ("Uso y plan") and, on login, the brand tagline. It stays until "Entendido". | Medium | `components/CookieNotice.tsx:27` |
| 5 | Pipeline Studio, Algorithms | es, 1440 | Catalog is not localised: category headers ("TREES & ENSEMBLES", "NEIGHBORS", "LINEAR MODELS", "NEURAL NETWORKS") and the Transformations step names/descriptions ("Date Extraction", "Derives year/month...") stay English in Spanish UI. (studio-light-1440-es, studio-algos-light-1440-es) | Medium | `components/AlgorithmList.tsx`, step catalog / `i18n/locales/es/*` |
| 6 | Pipeline Studio, Algorithms | 1440 | Task tab strip (Clasificacion/Regresion/Clustering...) is clipped ("Clusterin") and shows a native horizontal scrollbar plus a second vertical one; looks unpolished. | Medium | `components/AlgorithmList.tsx:34` |
| 7 | Studio "?" tooltips | es, 1440 | Work (click opens), but are one 320px wall of text (6-8 lines). "Bayesiana" option looks disabled with no explanation. (studio-tooltip-light-1440-es) | Low | `components/AlgorithmList.tsx` / tuning selector |
| 8 | Run results | dark, 375, es | Tab strip clips ("Desplegar y exportar" cut, hidden tabs) with a heavy native scrollbar; models table pushes metric columns off-screen so only name + time are visible. (results-dark-375-es) | Medium | `components/ui/Tabs.tsx`, `pages/RunResults.tsx` |
| 9 | Project detail | dark, 375 | Same ugly tab-strip scrollbar after "Members"; H1 truncated "Smoke test (automated, 2026..." and the experiment name truncated. (project-dark-375-en) | Low | `components/ui/Tabs.tsx`, `pages/ProjectDetail.tsx` |
| 10 | Experiment detail | 375, es/en | Runs table is 524-537px wide inside a 375px viewport (scrolls inside its wrapper, no page scroll, but columns hidden). | Low | `pages/ExperimentDetail.tsx` |
| 11 | Sidebar | 1440, es | "Usuarios de la plataforma" truncated with ellipsis at 232px width. | Low | `components/Layout.tsx`, `i18n/locales/es/nav.json:44` |
| 12 | Account settings | 1440 | Theme picker is icon-only (sun/moon/monitor, labels only in aria) while language is labelled; inconsistent with "labelled navigation" taste. (account-light-1440-es) | Low | `components/PreferencePickers.tsx:16` |
| 13 | Workspace home | all | Page is 1202px tall at 1440 (1543 at 375): "Primeros pasos" card is big for 3 of 4 done; against compact preference. | Low | `pages/WorkspaceHome.tsx` |
| 14 | Run detail WS | all | Browser console warn: WebSocket to `/runs/{id}/events/ws?token=<JWT>` closed before established; JWT in the URL query string (leaks to logs). | Low | `api/` run events hook |
| 15 | Run (smoke) | all | All 4 models in the Smoke test run failed ("Ningun modelo termino correctamente"); not visual, but the run page gives no inline error summary. Check backend. | Info | server side |

Checked OK: Geist font loads; line icons throughout; dark tokens resolve (no undefined CSS vars found; only tailwind internal `--tw-shadow-color`); dark text readable on home/project/account; language picker works and persists (es/en); Usage & plan, Deployments (empty), Account render cleanly at both widths; mobile nav uses a hamburger + workspace switcher; no overflow of long Spanish strings found apart from the truncations above.

Counts: High 2, Medium 5 (#3,4,5,6,8), Low 7, Info 1.
