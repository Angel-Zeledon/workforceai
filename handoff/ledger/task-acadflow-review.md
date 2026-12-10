# Review: feat/studio-v2-acadflow (read-only, quick pass)

Verdict: APPROVE (no must-fix). Nits below.

## Checked, ok
- Code request (api/academy.py ~317-357): per-IP, per-email (now 3/15 min via new window setting), global limits enforced before any work. Same 202 + expires_in_minutes for new and existing addresses; both get a mail. No enumeration. The new 502 on a failed send depends on the transport/address, not on whether an account exists.
- Code verify (~359-448): per-IP and per-email limits, uniform 400 invalid_code, guess spent by conditional UPDATE before comparing, hmac.compare_digest, used_at burn is atomic, expiry and max attempts in the query, older codes revoked by _issue_code. Unchanged and sound.
- Erase (DELETE /me, ~481): authorised by the learner bearer session. Deletes certificates, attempts, progress, sessions, tokens, learner. AcademyExamStart is keyed by HMAC(jwt_secret, email) and is NOT deleted, so erase + re-register cannot reset the 24 h rule (also covered by the e2e "erase does not buy an attempt"). CORS allows DELETE only for academy_cors_origins; bearer, no cookies, so no CSRF.
- Public certificate endpoints (~1127-1190): per-IP public rate limit applies to both the JSON and the PDF route; 404 for unknown IDs; public data is name, email (owner-approved), course, date, score, status. PDF is Cache-Control no-store.
- Expired exam that passed: start_attempt now runs _close_stale before the already-certified check and returns the 409 through _error_with_mail so the queued cert mail still goes out; no second attempt row, no double grade. submit/save on late keep the same path.
- Answers: grading is server side (exams.grade); the attempt payload returns only questions and the learner's own saved answers; "correct" appears only in the result. Autosave/resume via PUT answers + GET attempt.
- 24 h / attempt rule still via _email_hash start row.
- CORS middleware and settings unchanged apart from comment text.
- Routes: /capacitacion/examen, /training/exam, /capacitacion/, /training/ exist as static pages (directory index, so the old 403 on the two roots is gone). Old /courses/.../exam pages kept. In nginx.site.conf `location /` try_files $uri/ covers all of them; only certificate IDs need the rewrite and that rule exists. NO nginx change needed.
- html lang regex in layout.tsx fixed (was invalid).
- i18n parity enforced by test_academy_site.py (en/es keys), per the report.

## Nits (not blocking)
1. request_code sends the mail synchronously in a sync route; a slow SMTP holds a worker thread. Bounded by the global 300/h limit, acceptable.
2. Public verify shows the holder email to anyone with the ID (owner approved, IDs are unguessable); keep the per-IP public limit. Classroom behind one NAT can hit 20/h verify; documented in the report.
3. Did not run tests or the browser walk; relied on the report (44 + 79 passing). Accessibility only skimmed from the file list (no a11y diff inspected line by line).
