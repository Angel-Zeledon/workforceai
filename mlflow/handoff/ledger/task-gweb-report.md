# task-gweb report (branch feat/studio-v2-gweb)

1. ApiKeys dark variants: ALREADY FIXED. apps/web/src/pages/ApiKeysScreen.tsx has dark: on thead, row border/hover, headings, status colours.
2. LLMSettings/AccountSettings card layout: ALREADY FIXED. AccountSettings.tsx:304-312 API-keys card uses shared `<Card header>` like the others; LLMSettings.tsx:267 form is a normal `card`. Only residual: mis-indented table block in ApiKeysScreen.tsx, re-indented (commit e5e2da79).
3. Lineage / ACF hex colours: ALREADY FIXED. Lineage.tsx uses ink-* fill/stroke classes with dark: variants (lines 223-277); no hex literals in Lineage.tsx or ForecastWorkbench.tsx; ACF figure is API-supplied and re-themed via plotlyLayout.ts themeFigureLayout + usePlotlyTheme.
4. ETA numerator counts baseline: ALREADY FIXED. hooks/useRunProgress.ts computeProgress uses user (non-baseline) trials only for remaining/durations/ETA; tests in useRunProgress.test.ts (lines 40-54).
5. Trials polling: ALREADY FIXED. useRunProgress.ts trialsRefetchInterval polls while run pending, stops when terminal, plus one final refetch on terminal transition (useEffect); tests lines 65-71. TrialsCard.tsx polls a constant 4s (never stale; left as is).
6. backgroundRunId on route change: ALREADY OK. It is component-local useState in PipelineStudio.tsx:145, so it unmounts with the route; it is also cleared when opening a different pipeline family (lines 154-160). No test added (would require mounting the whole PipelineStudio for no new behaviour).
7. Input limits: SKIPPED. MAX_UPLOAD_BYTES (components/addData.helpers.ts:19) mirrors server `_MAX_UPLOAD_BYTES`; no existing API/config exposes it (tuning limits are already sourced from the API). Not adding endpoints.

Commit: e5e2da79 (cosmetic re-indent only).
Tests: vitest ApiKeysScreen + useRunProgress 10/10 pass. `npm run typecheck` clean, `npm run lint` clean, `npm run build` OK.
