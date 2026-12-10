# Task 41: Session lost on page reload (refresh-token race)

Observed in the running app (2026-11-11): reloading any authenticated page or
opening a URL directly sends the user back to /login. API log on reload:
`POST /auth/refresh 200` immediately followed by `POST /auth/refresh 401`.
`apps/web/src/state/auth.ts` keeps the refresh token in localStorage; refresh
tokens rotate on use (server side). Two refreshes fire concurrently with the
same token (likely React StrictMode double effects and/or several queries
hitting a 401 interceptor at once): the first rotates the token, the second
uses the now-revoked one, gets 401, and the client logs out.

## Do
1. Make refresh single-flight in the web client: one in-flight refresh
   promise shared by every caller (bootstrap on load + the 401 interceptor in
   `apps/web/src/api/client.ts`); queued requests retry with the new access
   token; only a genuine refresh failure logs out.
2. Make the bootstrap-on-load idempotent under StrictMode (no double refresh).
3. Tests: two concurrent 401s trigger exactly one refresh and both requests
   succeed after it; StrictMode mount triggers one refresh; a real refresh
   failure clears the session and redirects to /login.
4. Do NOT weaken server-side rotation. If you find the server also needs a
   short reuse grace (e.g. accepting the just-rotated token for a few seconds),
   do NOT implement it — report it instead.
5. Release-notes text (FIXED) in your report.
