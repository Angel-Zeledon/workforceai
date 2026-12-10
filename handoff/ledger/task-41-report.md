# Task 41 report: session lost on reload

## Root cause
`useAuthStore.refresh()` was not single-flight. Only the axios 401 interceptor had its own local `refreshing` promise, so it did not cover the AuthGate bootstrap. On reload, AuthGate's effect (run twice under React.StrictMode, and again alongside any 401-triggered refresh) called `refresh()` concurrently with the same refresh token. The server rotates tokens on use, so the first call got 200 and the second (now-revoked token) got 401, which called `clear()` and sent the user to /login. This matches the API log `POST /auth/refresh 200` then `401`.

## Fix (apps/web, commit 1ae590a5 on feat/studio-v2-t41)
- `src/state/auth.ts`: module-level `inFlightRefresh`; `refresh()` returns the shared promise to all callers and resets it in `.finally()`. Only a genuine failure calls `clear()`.
- `src/api/client.ts`: interceptor drops its private promise and relies on the store's single-flight.
- AuthGate unchanged: both StrictMode effects now share one refresh.

## Tests
- `src/api/client.test.ts` (new): fake server with rotating tokens. (1) two concurrent 401s -> 1 refresh, both succeed; (2) bootstrap refresh concurrent with a 401 -> 1 refresh; (3) real failure clears the session.
- `src/components/AuthGate.test.tsx`: StrictMode mount -> exactly one refresh and children render; failed refresh -> redirect to /login and tokens cleared.
- RED (before fix): "bootstrap refresh concurrent with a 401" failed (second refresh with revoked token -> unauthorized); StrictMode test failed with "expected 1 call, got 2".
- GREEN (after fix): all 7 pass.
- Full suite: typecheck and lint clean, build OK. `npm test` gave 211/212 in one run, with one timeout (5s) in PipelineStudio "Validate saves unsaved edits first" under machine load. It passes 15/15 when run alone and is unrelated to this change.

## Server note
No server change needed or made; rotation untouched. A short reuse grace would only help multi-tab reloads (two tabs refreshing at once with the same token). Not implemented, reported only.

## Release notes
FIXED: Reloading a page (or opening a URL directly) no longer logs the user out. Token refresh is now single-flight, so the bootstrap refresh, React StrictMode double effects, and concurrent 401 retries share one refresh request instead of racing against refresh-token rotation.

## Fix round 1
Changes (apps/web/src/state/auth.ts, src/api/client.ts):
1. Generation counter: setTokens()/clear() drop the in-flight promise. After the await, the result is applied only if generation and store refreshToken still match the token sent; otherwise refresh() returns false without touching state or calling clear(). A post-logout refresh never joins a stale flight.
2. Multi-tab: refresh() reads the token from localStorage right before sending; on a 401, if storage now holds a different token, it adopts it and retries once instead of clear().
3. Only 400/401/403 from /auth/refresh clear the session. Network errors, timeouts and 5xx keep the session and set `lastRefreshError`.
4. 401 interceptor: if the store's access token differs from the one the failing request sent, retry with it and skip a new refresh.
5. Tests added/updated: logout during flight; login as another user during flight; post-logout no stale join; multi-tab read and adopt-on-401; non-auth failures (0/500/503) keep session; auth rejections (400/401/403) clear; stale-access-token retry with no refresh; refresh after a failed one issues a fresh request. api.defaults.adapter is restored in afterEach; beforeEach calls clear() to drop leaked flights.

Commands:
- `npm test -- client AuthGate`: Test Files 2 passed, Tests 20 passed.
- `npm run typecheck`: clean.
- `npm run lint`: clean.
