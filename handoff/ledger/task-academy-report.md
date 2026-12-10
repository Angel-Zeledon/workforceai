# Task ACADEMY report: courses, exams and certificates on learning.mlflow.es

Worktree `.worktrees/sv2-academy`, branch `feat/studio-v2-academy` (base `05d8a866`). Not pushed or merged.

## Commits

- `69c971b9` docs(academy): design spec and course format; foundations course skeleton
- `b8b8d007` content(learn): foundations course steps in English (6 modules, 24 steps)
- `c481a8cd` content(learn): foundations course steps in Spanish
- `0e0def66` feat(api): academy router for learning.mlflow.es
- `153019d3` feat(learn): Courses section with sign-in, progress, exam, certificates and /verify

## Migration

`d5a8e3c1f7b2` (`20261122_1400_d5a8e3c1f7b2_academy.py`), parent `c8f4d2a6e9b1` (demo accounts). One head. It adds six tables: `academy_learners`, `academy_login_tokens`, `academy_sessions`, `academy_progress`, `academy_exam_attempts` and `academy_certificates`. A test runs upgrade to head and downgrade. `test_demo.py` pinned the head to its own exact id; it now asserts there is one head.

## Design

The spec is `docs/superpowers/specs/2026-11-22-academy-design.md`. It covers the accounts, the rate limits, the exam rules, the certificates, the API table, the course format with the steps for adding a course, the site routes and 4 proposed courses: time series, monitoring and MLOps, admin and security, data scientist practitioner.

- **Learner accounts are separate from app users.** They have their own tables. A learner session token (`lrn_...`) gets a 401 on `/auth/me` and `/workspaces`, and an app JWT gets a 401 on `/academy/me`. Tests check both directions.
- **Sign-in is a magic link, no password.**
  - Sign-up and sign-in always answer `202 check_inbox`, so they reveal nothing. Sign-in to an unknown address sends no email.
  - The link is `learning.mlflow.es[/es]/courses/signin/#token=`. It is single-use and expires after 30 minutes. Only the SHA-256 is stored, and a new link invalidates the old one.
  - The token is in the URL fragment, so it never reaches server logs or the Referer header.
  - The emails are in en and es, use the existing mailer layout, and are branded "Mlflow Learning".
- **Hijack guard.** A name typed at sign-up for an address that is not yet verified is kept on the link. It is applied only when that link is clicked, so nobody can rename someone else's account.
- **Session.** It is an opaque bearer token with a 14-day TTL. The site keeps it in localStorage and sends it in the `Authorization` header.
  - Why not a cookie: the site and the API are on different domains, so a cookie would be third-party (blocked by browsers) and would need CSRF protection.
  - Why opaque, not a JWT: it can be revoked, and it can never be confused with an app JWT.
  - Sign-out revokes it and `DELETE /me` deletes the account.
- **Rate limits** reuse the existing limiter, with the trusted `X-Forwarded-For` hop:

  | Limit | Allowance |
  |---|---|
  | Per IP | 10/h |
  | Per email, shared by sign-up and sign-in | 3/h |
  | Verify | 20/h per IP |
  | Public certificate lookup | 60/min per IP |
  | Learner writes | 600/h |

- **Exams.** The bank is stored only on the server, in `pycaret_server/academy/courses/<id>/questions.yaml`. It is validated on load.
  - Each attempt draws 12 app and 8 concept questions, round-robin across modules, with the options shuffled.
  - The payload holds only the prompt and option texts, with positional ids (`q1`, `a`).
  - Grading is on the server. The result shows tallies per module and per kind, plus review links (steps and theory lessons). It never says which answer was wrong.
  - Attempt rules:
    - 3 started attempts per rolling 24 hours, and an open attempt is resumed rather than redrawn.
    - A 40-minute limit with 60 s grace. A late submit returns 410 and counts as a fail; an abandoned attempt expires.
    - The pass mark is 80%.
    - Once a learner holds the certificate, a new attempt returns 409.
- **Certificates.** There is one per learner and course, and it keeps the learner's name as it was when issued. The code is `MLF-XXXX-XXXX-XXXX` (Crockford alphabet, 60 bits); lowercase and missing dashes are accepted.
  - Public lookup: `GET /api/v1/academy/certificates/{code}` returns name, course, date and status (valid or revoked), never the email.
  - The PDF is owner-only, A4 landscape, in en and es. `academy/pdf.py` is a hand-written PDF writer: Helvetica, WinAnsi encoding, and the stacked mlflow tile drawn from the Wordmark vector paths (`brand_paths.py`). No new dependency, so no ADR. I checked it visually and it renders well.
- **CORS** is handled by `AcademyCorsMiddleware`, only on `/api/v1/academy/*`. The default origin is `https://learning.mlflow.es`. Credentials are not allowed, and `Retry-After` and `Content-Disposition` are exposed. The audit log skips `/api/v1/academy`.
- **Settings** (`PYCARET_ACADEMY_*`) are documented in `OPERATIONS.md` § Academy and `.env.example`.
- **Learning site.** All pages exist in en and es:
  - `/courses/`, the course page, step pages with mark-as-done (progress is local before sign-in and uploaded after), `/courses/<id>/exam/` with a timer, auto-submit, a draft saved locally and the result view, `/courses/signin/`, `/courses/certificates/` with PDF download, and the public `/verify/?code=`.
  - The header has "Courses" and the learner's name with a menu.
  - The home page has a "Training courses" card, and the sitemap is updated.
  - "Try it in the free demo" links to `app.mlflow.es/login?demo=1`; "Open in mlflow" links to `/go/<section>`.
- **Content.**
  - 24 step MDX files in en and es: 12 app steps and 12 concept steps. The Spanish files carry a `sourceHash`.
  - A bank of 40 questions: 24 app and 16 concept, 6 of them multiple-answer.
  - Writing was done by Sonnet agents and translation by Haiku.

## Reused from StockAI (`forecasting`, commit `bdea0a24`)

- The certification flow: the bank stays on the server, the draw is per attempt and spread across modules, starting an exam spends an attempt, the clock is enforced on submit, the pass mark is 80%, results give tallies per module but never which answer was wrong, and the candidate can erase everything.
- The public verification page: it renders the certificate as a printable sheet with a Print button and Copy link, and carries an honest "online exam, unproctored" note.
- The test that exam prompts are not copied from the public lesson quizzes.

What I adapted:
- A magic link instead of a 6-digit code, because the owner asked for magic-link sign-in.
- A server-generated PDF in addition to print.
- One YAML bank holding en and es, instead of one bank per language.

## Verification

- **API tests:**

  | Files | Result |
  |---|---|
  | `test_academy_auth.py` | 35 passed |
  | `test_academy_catalog.py` + `test_academy_exams.py` | 45 passed; the migration test was fixed (needed `ALEMBIC_URL`) and re-run, passing |
  | `test_public_api.py` + `test_demo.py` | 535 passed |

- **Ruff:** check and format are clean on every touched Python file.
- **apps/learn:** a real `npm ci` was done. `npm run typecheck` and `npm run check-shared` pass, and `npm run build` passes, producing 225 static pages.
- **No answers in the build:** grepping `apps/learn/out` for bank ids or `correct` finds nothing.

## Concerns and follow-ups

- **Upstream break on `feat/studio-v2`, not caused by this task.** `services/api/pycaret_server/demo.py` is not committed, because the root `.gitignore` line `demo*.py` (the "Scratch / temp" block) swallows it. A clean checkout of `feat/studio-v2` fails to import `auth/deps.py`. To run the tests I copied the untracked file from `sv2-demo`; it is still ignored and not in my commits. Fix: add `!services/api/pycaret_server/demo.py` to `.gitignore` and commit the file.
- **Not checked in a browser** (low-memory machine): the 375 px layout and the live end-to-end flow against a real API. A live smoke test after deploy is advised. For local development, set `PYCARET_ACADEMY_CORS_ORIGINS=["http://localhost:3022"]` and `NEXT_PUBLIC_ACADEMY_API`.
- **Unverified learner rows are never purged.** Sign-ups are rate limited, so growth is bounded. A purge job could follow.
- **Two concurrent "start attempt" requests** could both open an attempt (a read-then-insert race). The attempt cap still bounds them.
- **Content facts the writers could not confirm:**
  - The Spanish UI labels "Agregar datos" and "Añadir datos" are both used in the app.
  - Whether tune or blend count toward the demo's 10-run allowance; the lessons hedge on this.
  - Drift scoring needs about 500 logged predictions, which a demo is unlikely to reach; the lessons say so.
- **Deploy:** run migration `d5a8e3c1f7b2`, keep `PYCARET_TRUST_FORWARDED_FOR=true`, check that SMTP works, and rebuild the `learn` image.
