# Task 9 report: login, sign-up, legal pages, cookie notice

Branch feat/studio-v2-t9 (worktree sv2-t9).

## Delivered
- `src/pages/Login.tsx`: split layout (gradient brand panel with NetworkAnimation, hidden below 900px), exports `AuthShell` reused by Signup. Signup link only when `GET /auth/config` says `allow_public_signup`; forgot-password hint; legal footer.
- `src/pages/Signup.tsx` at `/signup`: name, email, password (min 10, Eye/EyeOff), confirm, terms checkbox, `authApi.signup`, `setTokens`, navigate to `/`. Disabled-signup notice with login link.
- `src/legal/` (LegalPage, LegalFooter, Terms, Privacy, Cookies); routes `/legal/terms|privacy|cookies`; template callout and placeholders on each.
- `src/components/CookieNotice.tsx` mounted in App.tsx (hidden on /legal/*), key `pycaret.cookieNotice.dismissed`.
- `src/components/NetworkAnimation.tsx`: did not exist; built (70 points, links < 120px, alpha (1-d/120)*0.28, blue to cyan points, rAF cancelled on unmount, static frame under reduced motion, ResizeObserver + resize aware). Fills its relatively positioned parent.
- API: `authApi.config`, `authApi.signup`, types `AuthConfig`, `SignupRequest`.
- Tests: `src/pages/AuthPages.test.tsx` (10 tests).

## Storage-key inventory (localStorage only; no cookies, no sessionStorage)
| Key | Purpose | Lifetime |
|---|---|---|
| pycaret.refresh_token | session refresh token | until sign out / expiry / clear |
| pycaret-ui-prefs | theme + sidebar collapse (zustand persist) | persistent |
| pycaret-nav-closed-groups | collapsed sidebar groups | persistent |
| pycaret.getStarted.dismissed.<wsId> | onboarding checklist dismissal | persistent |
| pycaret.cookieNotice.dismissed | notice dismissal | persistent |

## Release-notes text (for the Studio v2 block)
ADDED: redesigned split-layout Login; public Sign-up page (gated by /auth/config); Terms of Use, Privacy Policy and Cookie Policy template pages with storage-key inventory; essential-storage cookie notice; reusable NetworkAnimation canvas component.

## Notes
- Legal text is a template; counsel review required (callout shown).
- Password max (72 UTF-8 bytes) is enforced by the server only; the UI surfaces its 422 message.
- Signup navigates to `/` (workspace list / auto-routing), not a specific workspace id, since the signup response is a token pair only.

## Fix round 1
- errorMessage (api/client.ts) now always returns a string: string detail, Pydantic array (joined "field: msg"), object (message/msg/detail), else axios/Error message. Unit tests added in api/client.test.ts.
- Signup: client-side 72-byte check with inline message, help text states the limit.
- Tests added: 409, 403, 422 array detail, short password disables submit, >72 bytes blocked, blank display_name omitted, terms toggle via label text.
- NetworkAnimation: no seed/draw while 0x0 (seeds on first non-zero size); rAF loop pauses when 0x0 or document.hidden and resumes on resize/visibilitychange.
- Terms checkbox wrapped in <label> (no duplicate aria-label); App.tsx fragment re-indented; LegalFooter uses divide-x instead of "|".
- Privacy: audit middleware (pycaret_server/audit.py) stores ip_address and user_agent; policy now says so exactly.
- Verified: typecheck, lint, AuthPages (16) and client (20) tests pass.
