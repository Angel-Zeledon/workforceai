# Task ACADEMY2 report: StockAI-style certification on learning.mlflow.es

Worktree `.worktrees/sv2-academy2`, branch `feat/studio-v2-academy2` (base `d6e127a5`). Not pushed or merged.

## Commits
- `5e6ab18b` feat(api): academy certification flow (email code, one exam per 24 h, PDF by mail)
- `40a39b95` feat(learn): public certificate pages, email-code dialog, no module gate

## What changed
1. **No module gate.** The exam never required progress (API or site); now tested (zero progress can start) and the copy says modules and practice are optional preparation. Progress tracking is kept.
2. **Identity = 6-digit email code** (replaces the magic link; the `/courses/signin/` page only opens the dialog). `POST /auth/code {name,email,locale}` always answers 202; `POST /auth/verify {email,code}`. Code is HMAC-stored, 10 min, 5 wrong guesses kill it, single use. Limits: per address 3/h, per IP 10/h, global ceiling 300/h, verify 20/h per IP. The name is applied only once the code is right. A new session revokes older ones. Control/bidi/zero-width characters are stripped from names. Learner accounts and progress remain for studying.
3. **Exam mechanics.** Bank is server-only (separate from lesson quizzes; the existing test still checks no prompt is copied). Starting spends the attempt: one per 24 h per HASHED email and course in `academy_exam_starts` (outside the learner cascade, reserved atomically; erasing yourself does not reset it). Answers are saved on the server (`PUT /me/exams/attempts/{id}/answers`); an expired attempt (server clock + 60 s grace) is graded with what was saved and can pass. Pass mark 80%. No SMTP -> 503 `email_unavailable` at start. The site counts down on the server clock, saves answers as you go, retries the auto-submit.
4. **Certificate.** One per learner and course, ID `MLF-XXXX-XXXX` (32-char unambiguous alphabet, server-side, unique); the older 12-char `MLF-XXXX-XXXX-XXXX` still resolves (tested). Shows name and email.
5. **PDF + mail.** `academy/pdf.py` now prints the email; public `GET /certificates/{id}/pdf?locale=`. On pass the learner gets a mail (en/es) with the PDF attached and the verification link (`PYCARET_ACADEMY_SITE_URL`). A failed mail is logged and never revokes the certificate. `mailer.send_email` gained `attachments`.
6. **Public pages** `/training/certificate/<ID>` (en), `/capacitacion/certificado/<ID>` (es) in apps/learn: name, email, course, date, ID, "valid"/"revoked"/"not found"/"could not check" states, print + copy link; noindex; removed from the sitemap; lookups rate-limited 60/min per IP. One static page serves every ID via an nginx rewrite in `infra/docker/nginx.site.conf`; `/verify/?code=` still works.
7. **Erase**: `DELETE /me` removes account, progress, attempts, certificates, codes; only the hashed start row stays.

## Tests
- `test_academy_auth.py` + `test_academy_exams.py`: 44 passed in a first run (-x), then the full exam file and catalog file 55 passed with two failures that were fixed (a `server_now` field in a resume comparison, and the migration/catalog expectations for the new head and `max_attempts: 1`); the migration test and `test_academy_catalog.py` (23) were re-run and pass. I did not re-run the whole exam file in one go after the last two fixes (about 5 min per run on this machine).
- ruff check and format clean on touched Python (a stray `--fix` on `api/google_auth.py` was reverted).
- apps/learn: `npm run typecheck` passes; build with `next build --webpack` passes (the junctioned `node_modules` breaks Turbopack; a normal checkout builds as before). `npm run lint` is broken on this Next version (pre-existing).

## Deploy notes
- Alembic: `e7c3b9a1d4f6` (parent `d1e5a7c93b24`, single head) adds `academy_login_tokens.attempts`, `academy_exam_attempts.answers`, table `academy_exam_starts`.
- Env: `PYCARET_ACADEMY_LOGIN_TTL_MINUTES` is replaced by `PYCARET_ACADEMY_CODE_TTL_MINUTES` (10), `_CODE_MAX_ATTEMPTS` (5), `PYCARET_RATE_LIMIT_ACADEMY_MAIL_GLOBAL` (300). SMTP is mandatory; keep `PYCARET_TRUST_FORWARDED_FOR=true`.
- Rebuild the `learn` image (new pages and nginx rewrite). Run a live smoke test: code mail, exam, certificate mail with PDF, `/capacitacion/certificado/<ID>` on a fresh browser.

## Leftovers
- **Bank size:** 40 questions, 20 per exam (12 app + 8 concept, 40 min). StockAI uses 30 of 63. To match that proportion we need about 23 more questions (63 total) and then set `draw: {app: 18, concept: 12}`, `time_limit_minutes: 60` in `course.yaml` (configurable, no code change); keep the 55-65% app share.
- The certificate page shows the holder's email publicly, as the owner asked (StockAI does the same); flag if that should be masked.
- Not checked in a browser (low memory); the public PDF has no language switch on the page (defaults to the page language).
- The email-sent-on-expiry path runs inside the status request (synchronous SMTP); fine at this volume.
- Old unused i18n keys (magic-link copy) remain in `academy-i18n.ts`.
- Unverified learner rows are never purged (unchanged).

## Fix round 1

- verify: the wrong-guess counter is now spent in one conditional UPDATE (`attempts < max AND used_at IS NULL AND expires_at > now`) before the code is compared, so parallel guesses cannot exceed 5. Added a per-address verify limiter (`academy-verify-email`, setting `rate_limit_academy_verify_email`, default 20/h) beside the per-IP one. Tests: 20 parallel wrong guesses (threads) then right code refused; stale-read interleaving (counter at max-1); per-address limit.
- Certificate mail on the expiry-grade paths (`exam_status`, `get_attempt`, `start_attempt` via `_close_stale`) is now a BackgroundTasks job. Grading and issuance stay in the request; mail failure is logged and never revokes. Test (3 paths) with a failing mailer checks the mail is queued as a background task and the certificate exists. `save_answers` (raises 410) and `submit` keep the inline send, as a raised error would drop the background task.
- Cleanups: empty LOCALES loop removed from sitemap.ts; VerifyClient header comment fixed; models.py docstring now says HMAC-SHA256.
- Checks: test_academy_auth 42 passed, test_academy_exams 37 passed, test_academy_catalog 23 passed; ruff check and format clean; apps/learn typecheck clean.
