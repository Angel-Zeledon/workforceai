# Task ACADFLOW report: the certification exam, as on StockAI

Worktree `.worktrees/sv2-acadflow`, branch `feat/studio-v2-acadflow` (feat/studio-v2 6d451d31 merged in, head c91c7cb4). Not pushed.

## Why the owner had to ask three times
The API never gated the exam, but the site hid it: no "Certificación" anywhere in the header, home or catalog; the only link was a small card under the progress card of the course page, it was called "Examen final" of a course, every module showed "0 de N hechas", sign-in was "Verifica tu correo para guardar tu progreso y hacer el examen" in a dialog, and the certificate said "ha completado con éxito el curso". It read like a course gate even though it was not one.

## Comparison, step by step (StockAI = C:\Users\Jahir\Documents\forecasting, live learning.stockai.es)
| Step | StockAI | Ours before | Now |
|---|---|---|---|
| Header | Lecciones, Certificación, Verificar un certificado | Cursos, Temario, Docs, mlflow.es | Cursos, Certificación, Temario, Verificar un certificado (+ Docs, mlflow.es from 1280px); scrollable row on phones |
| Home | "Rendir el examen" in hero + certification section | one courses card | "Hacer el examen" in hero + certification section (same on the catalog) |
| Course / lesson | no tie | small card at the end | button in hero, first card in the aside, top of the step sidebar |
| Exam address | /capacitacion/examen | /es/courses/foundations/exam/ (noindex) | /capacitacion/examen/, /training/exam/ (indexed, in sitemap); old one works; /capacitacion/ and /training/ no longer 403 |
| Name + email | form on the page | button that opens a dialog | form on the page (dialog only for saving progress) |
| Code | expiry shown, failed mail said | always "check your inbox"; pasted "1  2  3" was cut to "12"; 3 per hour | expiry from the API, 502 said, spaced paste works, 3 per 15 min, resend with countdown, wait in minutes |
| Rules | sentences, attempt spent on start | chips + small note | sentences, same content; name/email/sign out shown |
| Exam | one question at a time, navigator, low-time notice, offline note | one long page | same as StockAI |
| Save | server + browser | server + browser, save errors silent | + offline note with retry; 409/410 land on the result |
| Submit | confirms when blanks | same | confirms always (blank count, or "answered everything") |
| Result | score, by topic, next attempt, certificate | below the rules card; "counts as not passed" on expiry (false) | result first; x/30, by topic, next date, review links, certificate ID, PDF |
| Session lost mid exam | clear notice | silent | notice, resume with the same email |
| Erase my data | on the page | API only | on the page, with confirmation |
| Certificate page | only the certificate, score, PDF, link | lookup form above, Print, no PDF, no score | only the certificate, score, PDF, copy link, verify another, retry |
| Certificate / PDF / mail text | "passed the user certification exam" | "completed the course", "final exam" | "aprobó el examen de certificación de usuario de Mlflow"; PDF line is a link, "no supervisado"; mail with score and "Ver mi certificado" |
| Retake | 24 h per hashed email | same | same |

Also found: the layout script that sets `<html lang="es">` was an invalid regex and threw on every page (fixed); starting an exam after an expired one that turns out to be the pass opened a second exam and dropped the mail (now graded first, 409).

## Commits
84afc49d API copy, code mail, limits · a521acae html lang · 41546262 PDF spacing · e25b529c site · 931671ad tests · f85b57ad docs · 6e1efa2c merge · c1028e37 no exam offer under its own result · c91c7cb4 merge.

## Tests
- On the merged head: `test_academy_auth.py` 44 passed; `test_academy_exams.py` + `test_academy_site.py` + `test_academy_catalog.py` 79 passed. Includes `test_a_brand_new_learner_certifies_without_opening_one_lesson`. Ruff clean on touched Python (run before the last merge).
- New `test_academy_site.py` (15): no gate wording in site sources or course steps, exam page reads no progress, every entry point links to the exam, announced facts = course.yaml, en/es string parity.
- New `apps/learn/e2e/certification.mjs` (Playwright, with `services/api/tests/e2e_academy_server.py`, in-memory mails, nothing sent): see "Verified" below.

## Verified
`next build --webpack` (with its TypeScript check) passes on the merged head, and the browser walk passes end to end against that build: entry points on 7 pages, 375px without overflow on 4 pages, code (wrong, spaced paste), start with zero progress, resume after reload, offline and back, submit confirmation, 29/30, PDF download and mail, View my certificate, public page in es and en, unknown ID, lookup by ID, failed + next date, erase (does not buy an attempt), expired exam graded with saved answers; no page errors. Screens reviewed by eye (es: exam, result, certificate, PDF, home, course, phone; en: result). `out/` was deleted afterwards: it pointed at localhost. `apps/learn/node_modules` is a junction: remove the link with `rmdir` (no /s) before removing the worktree.

## Deploy
Rebuild `learn` and the API. No migration, no new mandatory env (`PYCARET_RATE_LIMIT_ACADEMY_MAIL_EMAIL_WINDOW_SECONDS` optional, 900). Existing certificates show the new wording (PDF is rendered on request).

## Left
- mlflow.es (apps/site): its header only says "Aprende". StockAI's landing has a training section with "Rendir el examen"; not in this task's files.
- Verify limit 20/h and code limit 10/h per IP (same as StockAI): a classroom behind one IP hits them.
- No Portuguese (StockAI has it). Score is shown as a percentage on the certificate (the table stores the fraction), not "29 de 30".
- "Team" view of StockAI does not apply (no company accounts here).

## Not verified
- Real mail delivery and the live site after deploy (production was only read).
- Countdown reaching zero in the browser (expiry was forced on the server).
