# Review: ACADEMY2 (feat/studio-v2-academy2, 5e6ab18b + 40a39b95)

Checks run: full test_academy_exams.py = 34 passed (294 s); test_academy_auth.py + test_academy_catalog.py = 62 passed; apps/learn `npm run typecheck` clean. Merge-tree vs feat/studio-v2: no conflicts. Alembic: e7c3b9a1d4f6 chains after d1e5a7c93b24, which is the only head on feat/studio-v2 (checked every 20261122_* revision): single head. StockAI reference commits not re-read in full; compared by the brief's checklist.

### Spec Compliance
Compliant with the brief on: modules study-only; 6-digit code, HMAC-stored, name applied only after the right code (academy.py verify); limits per address / IP / global; server-side draw, key never sent (result carries only counts and review refs); start spends attempt, per hashed email in academy_exam_starts outside the cascade, atomic reserve (insert, else conditional update); server-clock expiry with 60 s grace, expired graded with saved answers; 80 %; one cert per learner+course, MLF-XXXX-XXXX with legacy 12-char resolving; PDF + mail on pass, failure logged only; no SMTP -> 503 email_unavailable (checked before the start row is reserved, so it does not spend the attempt); public pages, noindex, 404 vs could-not-check; DELETE /me; new session deletes old ones; control/bidi chars stripped.
Gaps: see Important 1-2 (code brute-force hardening) below.

### Security notes (adversarial)
- Brute force: 1e6 space, 5 wrong guesses per code, 3 codes/h per address = ~15 guesses/h/address serial (1.5e-5). BUT the attempts check is read-then-compare-then-increment (academy.py verify): parallel requests all see attempts<5, so the 5-guess cap is not enforced under concurrency. Only bound is verify 20/h per IP; a multi-IP attacker is not limited per address. Low probability, cheap fix (Important 1).
- Code-to-session binding: hash includes the email, learner is looked up by email, used_at claimed atomically, session issued for that learner only. Sound.
- Global mail ceiling (300/h): an attacker needs 30 IPs (10/h each) to exhaust it and block all sign-ins for the hour; also any single IP can lock 3 victim addresses out (per-address 3/h) and each request invalidates the victim's live code. Acceptable for this scale and the same trade-off as StockAI; noted, plus a shared-NAT effect (a classroom/bootcamp behind one IP gets only 10 codes/h). Rejected hits are not recorded by the limiter, so it recovers cleanly. XFF handling uses the trusted-hop entry from the right (not client-controlled); requires PYCARET_TRUST_FORWARDED_FOR and correct hops in prod, as the report says.
- Attempt reservation race: sound (unique PK insert, else update guarded by started_at < now-window, same transaction as the attempt row; losing racer returns the winner's open attempt).
- Answer-key timing: nothing correct-answer related is returned before closing; result after close shows only per-module/kind counts and missed-topic refs. OK. Residual (inherent): unlimited throwaway mailboxes can harvest the bank, bounded by the global ceiling.
- Certificate enumeration: 32^8 = 1.1e12 IDs, 60 lookups/min/IP: infeasible. 404 for unknown vs 429/5xx surfaced as "could not check" in VerifyClient. Public PDF by ID shows the email (owner's choice, noted); sent with no-store.
- nginx rewrite: regex-anchored, only two fixed prefixes, `[^/]+` ID, try_files to a fixed index.html, =404 otherwise; not an open path/traversal. It lives in the shared nginx.site.conf (also used by the mlflow.es site image) where those dirs do not exist so it 404s as before. No X-Robots-Tag header, noindex relies on page metadata (fine).
- Mail content: names are HTML-escaped by render_html; first name capped at 40 chars. Attacker can still put chosen text in a mail to a victim's address (limited by the per-address cap).

### Issues
#### Critical
None.
#### Important
1. services/api/pycaret_server/api/academy.py verify(): wrong-guess cap is not atomic. Increment the counter first with `UPDATE ... SET attempts=attempts+1 WHERE id=:id AND attempts<:max AND used_at IS NULL AND expires_at>now` (rowcount 1 = you may compare), and only then compare; and add a per-address verify limiter (enforce_limit "academy-verify-email", e.g. 20/h) so rotating IPs cannot grind one address. Add a test with the counter pre-set to max-1 and two sequential-looking requests, or at least a per-email verify limit test.
2. academy.py _close_stale()/submit: an expiry-grade on a GET runs the SMTP send inside the request (report admits it). With mail down or slow the status poll hangs up to the SMTP timeout while holding the DB transaction already committed (fine) but the response blocks; use BackgroundTasks for _mail_certificate in the exam_status/get_attempt/start paths like request_code does. Acceptable to defer if the owner accepts, but it is a user-visible hang on the exact path (expired exam, mail outage) the brief cares about.
#### Minor
3. apps/learn/app/sitemap.ts: leaves an empty `for (const l of LOCALES) {}` loop (unused variable, will fail lint); delete the loop.
4. VerifyClient.tsx header comment still says "The API never returns an email" (now false).
5. models.py docstring says "salted SHA-256"; it is an HMAC with the JWT secret. Note: rotating jwt_secret also invalidates every exam-start row (hash changes), resetting the 24 h wait; document in OPERATIONS.md.
6. A failed code mail (background task) is only logged by the mailer; user sees "check your inbox" with no way to know. Acceptable (same as StockAI), optional.
7. Bank is 40 questions drawn 20 (StockAI 63/30): known leftover from the report; harvesting risk is higher than the reference.
8. Email aliases (plus-addressing) bypass the per-email 24 h rule; normalize_email only lowercases. Same as StockAI presumably; owner call.
9. DELETE /me while certified lets the person retake after 24 h and obtain a second certificate (erasure is by design); note only.

### Assessment
**Task quality:** Needs fixes (small).
**Reasoning:** Mechanics, races and exposure are well built and all tests pass, but the verify guess cap is not enforced atomically and has no per-address ceiling, which is the one adversarial gap in the brief's focus list.

CHANGES
Must-fix:
1. Make the wrong-code counter atomic (increment-then-compare) and add a per-address verify rate limit (academy.py verify), with a test.
2. Send the certificate mail via BackgroundTasks (or otherwise off the request) on the expiry-grade paths (_close_stale callers: exam_status, get_attempt, start_attempt).
3. Remove the empty LOCALES loop in apps/learn/app/sitemap.ts (and fix the stale VerifyClient comment).
