# APPUX report: make the web app behave like an app

Branch `feat/studio-v2-appux`, worktree `.worktrees/sv2-appux`, base `ba42f86d`. Not pushed or merged.

## Commits

- `582bfe33` feat(web): app-grade auth routing, session lifecycle, 404 and error boundary
- `92862189` feat(web): app name, favicon, metadata and noscript message in index.html
- `84908267` docs: release note for APPUX (one appended bullet, "Web foundation and site")

## Audit: gaps found before the fix

1. `AuthGate` sent signed-out users to `/login` with the pathname only, so the query and hash were lost.
2. Nothing redirected signed-in users away from `/login`, `/signup`, `/setup` or `/forgot-password`.
3. First-run routing happened only inside `Login` (an effect after render). Other routes did not go to `/setup`.
4. **Real bug:** sign-out posted `/auth/logout` with no body, but the server requires `{refresh_token}`. It answered 422, so the refresh token was never revoked.
5. Sign-out did not clear the react-query cache or per-user localStorage, and other tabs were not affected.
6. A 401 from `/auth/login` triggered a refresh. With an old token in storage, a failed sign-in could restore the previous session.
7. An expired session sent the user to `/login` with no explanation.
8. The 404 page was a bare line of text. There was no error boundary, so a render error left a blank page.
9. `document.title` was always "PyCaret". There was no scroll reset on navigation and no `<noscript>`.
10. `/signup` showed the form while the auth config was still loading.

## What changed

- **Config.** `src/config.ts` is the only reader of `import.meta.env`. It holds `APP_NAME` (`VITE_APP_NAME`, default `mlflow.es Studio`), `SITE_URL` (`VITE_SITE_URL`, default `https://mlflow.es`), `SITE_HOST` and `documentTitle()`. `src/vite-env.d.ts` types the env.
- **Gates** (wired in `App.tsx`; the outermost is first):
  - `AppErrorBoundary`: shows the crash screen with Reload and Home. It resets when the pathname changes.
  - `BootstrapGate`: calls `GET /setup/status` once. Until the server is bootstrapped every route goes to `/setup`; afterwards `/setup` goes to `/login`. `/legal/*` always passes. It shows a full-page loader while loading, and an "unreachable" screen with Retry on error.
  - `GuestOnly`: wraps the four guest pages. A signed-in user goes to `state.from` or `/`. A stored refresh token is tried first.
  - `AuthGate`: session status comes from the store (`authed`, `resolving`, `unreachable`, `anon`). It shows a full-page loader while resolving, and a retry or sign-out screen on network or 5xx errors. When there is no session it sends the user to `/login` with `from` = path + query + hash. After an explicit sign-out, `from` is dropped.
  - All redirects use `replace`, so the Back button never returns to `/login` and never loops. A test covers this.
- **Store** (`state/auth.ts`): `sessionEnd` is `signedOut`, `expired` or `remote`. A rejected refresh calls `clear('expired')`. `handleAuthStorageEvent` and `installAuthStorageSync` follow other tabs: removing the token signs this tab out as `remote`, and a new token while signed out restores the session.
- **`state/session.ts`.** `signOut()` revokes the refresh token, with a 5 s timeout and best effort, then clears the session. `clearUserStorage()` removes app-owned `pycaret.*` and `pycaret-*` keys, except the device prefs: theme and UI prefs, language, and the cookie notice. It also clears `sessionStorage`.
- **`SessionSync`.** It installs the cross-tab listener. When a session ends for any reason, it wipes per-user storage and clears the query cache on the next tick. It keeps the setup status and auth config, so `/login` does not flash.
- **Client.** `/auth/login`, `/signup`, `/logout`, `/forgot-password`, `/reset-password`, `/refresh` and `/setup/bootstrap` never trigger a refresh. `authApi.logout(refresh_token)` now sends the body the server expects.
- **Pages:**
  - Login shows a translated notice for an expired session or for a sign-out in another tab, and returns to the safe `from` (`returnPath` rejects `//`, absolute URLs, `\`, and guest pages). The redundant setup redirect is removed.
  - AuthShell links the brand and a "Back to mlflow.es" link to `SITE_URL`.
  - Signup shows a loader until the config is known, then the closed message or the form.
  - Setup seeds the setup-status cache after bootstrap.
  - The user menu gains "Visit mlflow.es". The sidebar, mobile header, drawer and legal header use `APP_NAME`.
- **Polish:**
  - `NotFound` page: translated, Studio v2 card, Back and Home.
  - `DocumentTitle` sets "Page · mlflow.es Studio" from a route table (`src/routeTitles.ts`), in en and es.
  - `ScrollToTop` scrolls to the top on push and replace, but not on Back or Forward.
  - `index.html`: title, application-name, theme-color, `robots: noindex`, a bilingual `<noscript>` and a new brand-gradient favicon.
- **i18n.** New keys in `common` (`app.*`, a restructured `notFound.*`) and `auth` (`login.expired`, `login.signedOutElsewhere`, `shell.backToSite`), with en and es kept in parity. `login.runSetup` is removed. `UNTRANSLATABLE` now includes `APP_NAME`.

## Tests

New tests:

- `src/App.routing.test.tsx`: 34 tests on the real `<App>` route tree, with the shell and two pages stubbed:
  - Return URL with query and hash after sign-in.
  - Loader with no shell and no page effect while the session restores.
  - First run: every route goes to `/setup`, legal pages stay readable, and `/setup` goes to `/login` once bootstrapped.
  - Guest pages forward a signed-in user, to `from` when present.
  - Expired session: notice, then return after sign-in.
  - Refresh failing with 0, 500 or 503 keeps the session.
  - Sign-out: cache, storage, and device prefs kept.
  - Offline sign-out.
  - Cross-tab sign-out and sign-in.
  - Sign-up disabled.
  - 404 page and its title.
  - Crash screen.
  - Back button after sign-in.
- `src/state/auth.test.ts`: 8 new tests on session-end reasons and storage-event sync.
- `src/state/sessionRouting.test.ts`: return-path safety.
- `src/api/client.test.ts`: credential endpoints never refresh; logout sends the refresh token. The existing single-flight tests still pass.
- `src/components/RouteEffects.test.tsx`: config defaults, title table, title in en and es, scroll behaviour.
- `src/pages/appStates.i18n.test.tsx`: no raw literals on the 404, crash, loader and server-unreachable screens (Retry works), plus a Spanish 404.

Updated tests: `shell.i18n.test.tsx` (the "Run setup" link is gone, a test for the expired notice was added, signup waits for config, and a gate fixture was fixed) and `Layout.test.tsx` (brand comes from `APP_NAME`).

`vitest.setup.ts` stubs `scrollTo`, which jsdom does not implement.

Checks, all green:

- `npm run typecheck`
- ESLint `--max-warnings 0` on every touched file
- Vitest, run 2 or 3 files at a time:
  - App.routing, RouteEffects, auth, client, sessionRouting
  - appStates.i18n, i18n parity, AuthGate, AuthPages, Setup
  - Layout, Layout.i18n, Layout.a11y, shell.i18n, admin.i18n, EmailPages
  - AccountSettings, pageHeaders, GetStartedChecklist, CommandPalette, uiPrefs

I did not run the full suite in one go, because the machine is low on memory.

## Browser check (real stack)

- **Setup.** API from this worktree's code (`PYTHONPATH=services/api`, using the studio-v2 venv's Python because this worktree has no `.venv`) on 127.0.0.1:8021, with a temp SQLite DB in the scratchpad and public sign-up off. Vite on :3020. Chrome DevTools in an isolated context, in new pages that are now closed.
- Deep link `/runs/abc/results?tab=trials` before the API was up: "can't reach the server" screen in Spanish. Retry led to `/setup`.
- Bootstrap: landed on the workspaces home. Title "Espacios de trabajo · mlflow.es Studio".
- Signed in, reloading `/setup`: went to `/`.
- `/this/does/not/exist`: 404 card, screenshot checked.
- Invalid stored refresh token on `/account/api-keys?tab=active#keys`: went to `/login` with "Tu sesión ha caducado…". The per-user key was wiped and the signup link hidden. Sign-in returned to the exact URL with the hash. Back went to the page before (not `/login`), and Forward went back to it.
- Two tabs: Sign out in tab A (`POST /auth/logout` returned **204**; before this change it returned 422). Tab B went to `/login` with "Has cerrado sesión en otra pestaña." and `from=/account`.
- `/signup`: "El registro está cerrado", no form. `<noscript>` and favicon present.
- Request order on load: setup/status, then refresh, then the protected calls. No protected call ran before auth was known.
- Both servers are stopped.

## WebSocket token in the URL (coordinator's extra item)

The client puts the access token in the URL in three places: `EventStream.tsx`, `EventLogDrawer.tsx` and `TrainingChart.tsx` (`.../events/ws?token=<access>`). The server (`services/api/pycaret_server/api/runs.py`, `ws_events`) reads **only** `websocket.query_params["token"]`. It supports neither `Sec-WebSocket-Protocol` nor a ticket, so I left the client unchanged.

Server change needed (small):

1. Add `POST /api/v1/runs/{run_id}/events/ws-ticket`, authenticated with the normal bearer token and checking viewer access. It returns a random single-use ticket with a TTL of about 30 s, stored in Redis or in memory and bound to the user id and run id.
2. `ws_events` accepts `?ticket=` and deletes it on use. Keep `?token=` for one release behind a deprecation flag.
3. Alternatively, accept the token through `Sec-WebSocket-Protocol`. The client sends `new WebSocket(url, ['bearer', token])`, and the server must echo `subprotocol='bearer'` in `websocket.accept()`.

Either way, the three client call sites then change to get a ticket, or pass the protocol, before connecting.

## Notes and follow-ups

- The visible brand is now `APP_NAME` ("mlflow.es Studio"). Some catalogue copy still says PyCaret: the setup heading "Welcome to PyCaret" and the `nav.home` aria label "PyCaret home". These were left as they are; making the brand interpolated in those strings is a later step.
- `index.html` hard-codes the brand for the pre-JS title and metadata. A comment points to `src/config.ts`, and the runtime title comes from the constant.
- Signing in in another tab while this tab is on `/login` restores this tab automatically, as Gmail does. This is deliberate and tested.
