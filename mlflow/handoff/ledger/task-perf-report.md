# PERF report (branch feat/studio-v2-perf, commit 772b2a99)

## Before / after (initial JS, gzip)
| Page | Before | After |
|---|---|---|
| /login | 1,894 kB (one 6.4 MB index chunk) | ~228 kB (index 151 + vendor-react 54 + vendor-i18n 23) |
| App home (/) | 1,894 kB | ~234 kB (+ Workspaces 2 kB + small shared Dialog/PageHeader/Pagination) |

Largest chunks after (gzip): react-plotly 1,476 kB (lazy, loaded only when a chart renders), index 151, vendor-react 54, hyperparams 51 (already lazy), PipelineStudio 26, vendor-i18n 23, DeploymentDetail 15, TrialDetail 13. About 100 JS chunks in total.

## Changes
- App.tsx: React.lazy for every page except Setup, Login, Signup, ForgotPassword, ResetPassword, NotFound and the Layout shell (eager). Suspense with the existing FullPageLoader (APPUX) wraps the routes. A second Suspense sits around the Outlet in Layout, so the shell stays visible while a page chunk loads. AuthGate, GuestOnly, BootstrapGate and the redirects are untouched.
- LazyPlot.tsx: a drop-in for react-plotly.js `<Plot>` that loads it with React.lazy and shows a skeleton while loading. PlotlyFigure, TrainingChart, TrialsCard, DataProfile and TrialDetail now use it. The existing `vi.mock('react-plotly.js')` mocks still work.
- AppErrorBoundary: a failed chunk fetch is caught by the existing boundary. CrashScreen shows a "new version released, reload" message (new i18n key `app.crash.chunkBody`, en and es) next to the existing Reload button. New test AppErrorBoundary.chunk.test.tsx.
- vite.config.ts: manualChunks only for vendor-react and vendor-i18n.
- PlotlyFigure.a11y.test: one assertion became `findByTestId` because the plot is now async.

## Decisions
- plotly.js-basic-dist was not used: the app has `heatmap` and `image` traces, which basic-dist lacks. A custom partial bundle would be a follow-up, not a clear drop-in.
- The single remaining 500 kB warning is the lazy plotly chunk. The limit is left unchanged.
- i18n: nothing else heavy is eager (hyperparams es stays lazy).

## Verification
npm run typecheck is clean. eslint is clean on the changed files. vitest: App.routing, PlotlyFigure.a11y, AppErrorBoundary.chunk, TrialsCard, DataProfile, AuthGate, Layout and appStates.i18n all pass. `npx vite build` succeeds (about 5 min with sourcemaps).
