# Debug report: Pipeline Studio "freeze" with a linked dataset

**Status: NOT REPRODUCED. No render loop or heavy synchronous computation exists in the current code (HEAD 5ccd07a9). No production code was changed.** A regression guard test was added. Separately, I found a real auth race that logs the user out on a full page reload. It is the likely source of part of what the controller saw.

## What I checked

### 1. jsdom, page only (real API JSON)
I captured real responses from the running API (127.0.0.1:8021) for spec `fad2a493…`: the spec, `/data-sources/9f30…/profile?sample_rows=10` (50 KB, 19 columns, 1070 rows), experiment, step catalog, describe/models, describe/metrics, family versions and runs. I rendered `<PipelineStudio>` with them, with a React `<Profiler>` counting commits.
- The page settled. The commit count stayed the same across two 200 ms windows.
- I also tried a variant where `describe/models` never resolves, to copy the stated "models never requested" state. It also settled.

### 2. jsdom, full authenticated app
Rendered `<StrictMode><QueryClientProvider><MemoryRouter><App/>` (AuthGate + new Layout shell + CommandPalette + AIAdvisorWidget + PipelineStudio). I mocked only `@/api/client`'s `api` by URL, so the real `endpoints.ts` runs.
- Heading and "1,070 rows" rendered, the commit count settled (<100), and `/describe/models` was requested.
- This became the committed test: `apps/web/src/pages/PipelineStudio.linkedDataset.test.tsx`, with fixtures in `apps/web/src/pages/__fixtures__/pipeline-studio-juice/`.

### 3. Headless Chrome against the running dev stack (CDP script in scratchpad)
Steps: log in through the real form, then open the Studio URL, both by client-side navigation and by full reload. A `Runtime.evaluate` probe ran every second for 15–25 s, with `Debugger.pause` ready to run if the thread hung.
- Client-side navigation, 3 runs: responsive throughout. Page showed "Juice purchase" and "rows" with 637 DOM nodes.
- Full load: one run had one probe time out at about 4 s. That happened during the cold module load while navigating. It was not repeatable: two more full-load runs stayed responsive for the whole time.

### 4. The user's real Chrome (claude-in-chrome, own tab, since closed)
- Full load of the repro URL: `long-animation-frame` entries (buffered) showed only 2 long frames. The longest was 209 ms (`main.tsx` module evaluation) and the next was 57 ms.
- A 100 ms `setInterval` kept ticking.
- Clicking "Model selection" opened the Algorithms step: no long frame.
- Clicking the stepper's "Data" step: one frame of 85 ms.

### 5. Code review of the suspects
- **PipelineStudio.tsx:** the only effect (line 132) is guarded by `loadedForSpecId !== spec.data.id`. All `useMemo`s have stable deps.
- **PipelineStudioCanvas:** no effects. The dataset node only formats `rows`/`cols`.
- **Layout.tsx:** effects depend on `me.data`, `open` and `location.pathname` only.
- Across `src`, there are no `while`/`for(;;)` loops in render paths (only `Lineage.tsx` and `runResults.helpers.ts`, neither used here). There are no MutationObserver, ResizeObserver or `useLayoutEffect` hooks on this page.
- `DataQualityPanel` is not rendered by PipelineStudio. It is used only by `DataProfile.tsx`.

### 6. API log (dev-server task output `tasks/bjebtjdhd.output`)
This log contradicts the stated symptom.
- For the controller's first open of `fad2a493…` (log lines 37–46): spec, catalog, me, experiment, runs, versions, profile.
- Lines 47–48, right after: `GET /describe/models?task=classification 200` and `GET /describe/metrics 200`.
- So the page did continue past the profile load. `describe/models` was requested; it may just have been missing from the log when the controller looked. That fits a stall that later cleared (machine under memory pressure, or Vite cold transform or dependency re-optimisation right after the T4/T5/T15 merges at 12:16–12:29). It does not fit an infinite loop. I could not attribute the stall to app code.

## Real bug found along the way (not fixed: outside the brief's scope)
**AuthGate refreshes twice under StrictMode, and the second call logs the user out.**
- `main.tsx` renders in `<StrictMode>`, so `AuthGate`'s mount effect (`components/AuthGate.tsx:17-21`) runs twice on a full reload.
- Each run calls `useAuthStore.refresh()` with the same refresh token.
- The backend rotates refresh tokens: `services/api/pycaret_server/api/auth.py` around line 199–207 revokes the old session and returns 401 for a revoked session. So the losing call gets 401, and `state/auth.ts`'s `catch { get().clear(); }` wipes the tokens that the winning call just stored.
- Evidence in the API log, lines 70–71: `POST /auth/refresh 200` immediately followed by `POST /auth/refresh 401`. Earlier pairs (37–38, 58–59) were both 200 because the timing was different. When I started, the controller's tab was sitting on `/login`.
- During a session-loss redirect, a browser-automation tool could see an unresponsive or navigating tab. That is unproven.
- Suggested fix: make `refresh()` single-flight in the auth store (keep the in-flight promise and return it to concurrent callers, the way `api/client.ts` already does for 401 retries). Bug present before Studio v2; not part of these merges.

## Which merge introduced the freeze
None identified. Nothing failed, so there was nothing to bisect, and no debug worktree was created.

## Changes committed (feat/studio-v2)
- `apps/web/src/pages/PipelineStudio.linkedDataset.test.tsx`: full-app-shell guard test. It renders `App` in StrictMode with real captured API JSON. It asserts the page title, the dataset row count, that `/describe/models` is requested, and that React commits stop growing.
- `apps/web/src/pages/__fixtures__/pipeline-studio-juice/*.json`: captured responses (spec, profile, experiment, catalog, models, metrics, versions, me).
- This test passes before and after, because no fix was applied. It is a guard against future loops, not proof of a fix.

## Commands
- `npx vitest run src/pages/PipelineStudio.linkedDataset.test.tsx`: 1 passed (page-only and full-shell variants both passed).
- `npm run typecheck`: clean.
- `npm run lint`: clean (0 warnings).
- `npm test`: Test Files 35 passed (35), Tests 208 passed (208).
