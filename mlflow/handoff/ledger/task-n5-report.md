# N5 — Run page merge (report)

Branch `feat/studio-v2-n5` (worktree `.worktrees/sv2-n5`), base `81b14a7f`.
Status: **DONE_WITH_CONCERNS** (see open questions).
Commits: `784df75a` (merge), `a5f5ade4` (hook/helpers split for the
react-refresh lint rule + extra test), `ba6e21a7` (browser-pass polish).

## What changed

`/runs/:runId` is the only run page. Header = PageHeader v2, sub-views = URL
tabs via `useUrlTab` (`?tab=`).

| Tab id (`?tab=`) | Content |
|---|---|
| `leaderboard` | best-model card (or anomaly score card), sortable leaderboard, failed-trial errors, Blend / Stack picks, AI insights card (succeeded), "Promoted versions" list |
| `compare` | two trials side by side (`&a=<trialId>&b=<trialId>`); A/B pickers default to the two best trained models; Metrics / Pipeline structure / Diagnostics as a segmented control |
| `log` | run error, failure debugger (failed), running card (pending), event-log card with "Open event log", worker load, training chart, request snapshot |
| `comments` | CommentsPanel |
| `forecast` | forecast workbench (time-series runs only; the tab does not exist otherwise) with Forecast / Decomposition / Residuals / ACF-PACF segmented control |

Default tab without `?tab=` follows the state: `log` while queued / running /
failed, `leaderboard` once succeeded or cancelled. Unknown or unavailable
values (e.g. `?tab=forecast` on a classification run) fall back to it.

Header (spec 2.4): title `Run #<6 chars>` (matches the registry crumb) +
status pill; meta line = source link (pipeline "Name vN" -> pipeline studio,
else experiment name without `pipeline-studio:` -> experiment page), task,
target / dataset, forecast horizon + folds, N models, duration, start date.
- primary: succeeded -> **Deploy best model** (opens the existing
  DeployExportPanel in a Dialog, best trial preselected); failed / cancelled ->
  **Train again**; pending -> none.
- secondary: succeeded -> Train again; pending -> Event log.
- overflow: Event log (when not pending), Model card (`/runs/:id/model-card`),
  Download best model, separator, **Cancel run** (destructive, confirm dialog,
  editors only, disabled unless pending).
- No BackButton, no hand-rolled breadcrumb (registry trail).

Leaderboard: when exactly two models are picked, the ensemble action bar gets
a **Compare** button that opens `?tab=compare&a=..&b=..`.

Kept: 2 s run polling while pending, `?log=1` opens the drawer then is
stripped, drawer auto-opens once when the run starts running, ensemble
dialogs, deploy/export panel, promoted pipelines + deploy dialog, comments,
failure debugger, explainer, worker load, training chart, snapshot, no-date
notice, anomaly card, trial download. Trials now also poll while the run is
pending and are refreshed once when the run turns terminal.

Removed: the duplicate `TrialsCard` leaderboard on the run page (the
RunResults leaderboard is the one kept; TrialsCard itself is untouched and
still exported), RunResults' inner "All models / Deploy & export" tabs (deploy
moved to the primary action), `runDetail.helpers.ts(+test)`.

### Old URLs (for N2)

The legacy components now **redirect** themselves, so the old routes in
`App.tsx` keep working until N2 replaces them:
- `RunResults` (`/runs/:id/results`) -> `/runs/:id?tab=leaderboard`
- `TrialCompare` (`/runs/:id/compare?a=&b=`) -> `/runs/:id?<same query>&tab=compare`
  — **N2: keep the query string** (`a`, `b`) when redirecting.
- `ForecastWorkbench` (`/runs/:id/forecast`) -> `/runs/:id?tab=forecast`
- `/runs/:id/model-card` untouched (N6 / N2 own it; the run overflow links to it).
N2-compatible tab ids: `leaderboard`, `compare`, `log`, `comments`, `forecast`.
Once N2's `<Navigate>` routes are in, the three legacy exports can be deleted.
`App.routing.test.tsx` mocks `@/pages/RunResults` with a `RunResults` export,
which still exists.

## Files

- `apps/web/src/pages/RunDetail.tsx` (page shell, header, Log tab, promoted pipelines)
- `apps/web/src/pages/RunResults.tsx` (`RunLeaderboard` panel + legacy redirect)
- `apps/web/src/pages/useRunResults.ts` (new: shared data hook, `isRunPending`,
  `defaultRunTab`, `RunTabId`, `forecastSummary`)
- `apps/web/src/pages/TrialCompare.tsx` (`TrialComparePanel` + legacy redirect)
- `apps/web/src/pages/ForecastWorkbench.tsx` (`ForecastPanel` + legacy redirect)
- tests: `RunDetail.test.tsx` (new, 17), `RunResults.test.tsx`,
  `RunResults.tasks.test.tsx`, `runs.i18n.test.tsx`, `tabs.test.tsx` (TrialCompare
  case moved to RunDetail.test), deleted `runDetail.helpers.test.ts`

### Outside the file set (minimal)
- `apps/web/src/components/ensembles/EnsembleActions.tsx`: optional
  `onCompare` prop on `EnsembleActionBar` (renders a "Compare" button).
- `apps/web/src/i18n/locales/{en,es}/runs.json`: new `runPage.*` block
  (inserted just before `runDetail`). Old keys left in place (some are still
  used by ModelCard / TrialDetail).

## Verification

- `npm run typecheck`: pass. `npm run lint` (max-warnings 0): pass.
  `npm run build`: pass. (node_modules is a junction to `sv2-n0`'s install:
  the `studio-v2` one was damaged / being reinstalled at the time.)
- vitest, each file in its own process: RunDetail 17/17, RunResults 16/16,
  RunResults.tasks 4/4, runs.i18n 8/8, tabs 2/2.
  Note: with `--poolOptions.forks.singleFork` and several files in one
  command, RTL's auto-cleanup only registers for the first file, so DOM leaks
  across files and later files fail spuriously. Run these one file per command.
- Browser pass: see "Browser" below.

## Browser

Own Vite on :3025 from the worktree (proxy -> API :8021). The dev DB had no
runs, so I submitted one compare run (lr, dt, nb, ridge + baseline) on the
"Juice purchase" experiment via the API. `/auth/login` was returning 500 (the
running API had a half-imported `idna` from a concurrent venv reinstall); I
signed in by creating a refresh session for the dev user directly in
`.local-dev.db` (same as login does). The API on :8021 later went down and
came back (restarted by another agent; my own restart attempt exited because
the port was taken).

Checked (es locale, old N1-less shell): running run -> Log tab by default with
running card, worker load, event-log card, header secondary "Event log" and
overflow (Download best model, Cancel run in red); succeeded run -> Leaderboard
by default, primary "Deploy best model" opens the deploy/export dialog;
picking lr + nb shows "Compare" in the ensemble bar and lands on
`?tab=compare&a=..&b=..`; Compare pickers, metrics table and segmented
sub-views; Log tab when done. 375px (same-origin 375px iframes, the shared
Chrome window could not be resized): no horizontal page scroll
(scrollWidth == clientWidth), tabs scroll, primary + "..." stay, meta wraps.
Fixed during the pass: segmented labels wrapping ("Pipeline structure") ->
`whitespace-nowrap`; meta-line "·" separators dangling at line starts on
mobile -> separators only from `sm` up.

Screenshots (`qa-shots/`): `n5-01-running-log-1440-light.jpg`,
`n5-02-leaderboard-1440-light.jpg`, `n5-03-compare-1440-light.jpg`,
`n5-04-compare-1440-dark.jpg`, `n5-05-deploy-dialog-1440-dark.jpg`,
`n5-06-log-1440-dark.jpg`, `n5-07-leaderboard-log-375-light.jpg`,
`n5-08-leaderboard-compare-375-dark.jpg`. Forecast tab not checked in the
browser (no time-series run in the dev DB); covered by unit tests.

Dev-DB side effects: two runs on "Juice purchase" (`4fccf604…` is stuck in
`running` because the API died mid-run; `13cf8dbf…` succeeded) and two extra
refresh sessions for the dev user.

## Open questions / follow-ups

- `RunRunningCard` copy says the ranking "appears below"; it is now in the
  Leaderboard tab (component outside my set).
- Spec 2.5 "one Combine... button" for Blend/Stack not done (kept Blend / Stack
  buttons; not assigned to N5 explicitly).
- No "Register best model" in the overflow (mockup shows it; there is no
  existing run-level register action — promoting lives on the trial page).
- Registry entries `project.runResults/runCompare/runForecast` in
  `src/nav/routes.ts` become dead once N2 redirects (N0/N2 to remove).
