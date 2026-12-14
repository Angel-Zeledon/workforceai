## Task 9: Web — login, sign-up, legal pages, cookie notice

**Do:**
1. Redesign `src/pages/Login.tsx` in the new style: split layout (left: brand
   panel with the brand gradient, the canvas network animation component from
   Task 6 reused in a contained form, product name "PyCaret" and one line
   "Build, compare and ship ML models visually."; right: form). Hide the left
   panel below 900px. Below the form: "No account? Create one" (only when
   `GET /auth/config` says signup is enabled) and "Forgot your password? Ask
   your workspace administrator to reset it."
2. New `src/pages/Signup.tsx` at `/signup` (public route): name, email,
   password (min 10, show/hide with lucide `Eye`/`EyeOff`), confirm password,
   checkbox "I agree to the Terms of Use and Privacy Policy" (links open the
   legal pages), primary "Create account". Calls `/auth/signup`, stores tokens
   the same way login does, navigates to the new workspace. If signup is
   disabled, show a short notice and a link to login.
3. Legal pages as public routes: `/legal/terms`, `/legal/privacy`,
   `/legal/cookies` — one `LegalPage` layout (readable 720px column, title,
   "Last updated 2026-11-11", table of contents, footer links). Content as
   TSX/MD in `src/legal/`. Each page starts with a visible callout:
   "Template — have this reviewed by legal counsel before publishing." and uses
   placeholders `[Operator name]`, `[Contact email]`, `[Jurisdiction]`.
   Terms: acceptance, accounts, acceptable use, user data & models ownership,
   availability, termination, liability limits, changes, contact. Privacy:
   data collected (account data, uploaded datasets, trained models, logs),
   purposes, legal bases, retention, sharing (none for advertising; optional
   LLM providers only when a workspace configures them), security, user
   rights (access/rectify/delete/export), international transfers, children,
   contact. Cookies: the app uses no cookies for tracking; it uses
   localStorage for the auth token(s) and UI preferences (theme, sidebar,
   cookie-notice dismissal) — list each key actually used (grep the code), its
   purpose and lifetime; how to clear it.
4. `CookieNotice` component mounted once at the app root: bottom-left card
   "We only use essential storage to keep you signed in and remember your
   preferences." + "Cookie policy" link + "Got it" button; dismissal stored in
   localStorage key `pycaret.cookieNotice.dismissed`; not shown on the legal
   pages themselves.
5. Footer links (Terms · Privacy · Cookies) on Login, Signup and legal pages.
6. Tests: login hides/shows the signup link per config; signup validation
   (password mismatch, terms unchecked) and successful submit; legal routes
   render with the template callout; cookie notice dismiss persists.
7. Release-notes entry.

**Depends on:** Tasks 3, 6 (animation component), 8.

---

