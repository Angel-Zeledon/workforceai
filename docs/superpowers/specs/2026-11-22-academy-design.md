> **Revision 2 (2026-11-22, owner change, supersedes the sections on magic links,
> exam gating, attempts and certificate ids below).** Modules and practice are
> only for studying: the certification exam needs no progress. Identity is a
> name + email proved with a 6-digit code (`POST /auth/code`, `POST /auth/verify
> {email, code}`; 10 min, 5 wrong guesses, HMAC-stored; limits per address, per IP
> and a global ceiling; the name is applied only once the code is right; a new
> session revokes the older ones). One exam per 24 h per HASHED email and course
> (`academy_exam_starts`, outside the learner delete cascade, reserved atomically).
> Answers are saved as the candidate goes (`PUT /me/exams/attempts/{id}/answers`);
> an expired attempt is graded with what was saved. Pass mark 80 %. One certificate
> per learner and course, id `MLF-XXXX-XXXX` (older 12-character ids still
> resolve), name and email shown. The PDF is public by id
> (`GET /certificates/{id}/pdf?locale=`) and is emailed with the verification
> link on pass (a failed mail is logged, never revokes). Public pages:
> `/training/certificate/<ID>` (en), `/capacitacion/certificado/<ID>` (es), noindex.
>
> **Revision 3 (2026-11-23).** The exam has its own page, `/training/exam/` (en) and
> `/capacitacion/examen/` (es), reached from a "Certification" entry in the header of
> every page, the home, the catalog, the course page and the step sidebar (the old
> `/courses/<id>/exam/` still works). The name + email form and the code are on that
> page, not in a dialog. It is the "Mlflow user certification exam"; certificate, PDF
> and mail say the holder passed it, never that a course was completed. One question
> at a time with a navigator; a code mail that fails answers 502 `email_failed`;
> 3 code mails per address per 15 minutes.

# Academy: training courses, exams and certificates on learning.mymlflow.com

Date: 2026-11-22. Branch `feat/studio-v2-academy`.

## 1. Goal

Anyone can create a free **learner** account on learning.mymlflow.com with a
name and an email. The email is verified with a magic link (no password).
Learners take **training courses** that teach the mlflow app first and the
data-science ideas around it second. Each course ends with an **exam** that
mixes app-usage questions (about 60 %) with pure data-science questions
(about 40 %). Passing gives one **certificate** per course with the learner's
name, the course, the date and a verification code anyone can check at
`/verify`. The theory lessons stay as support material (no certificate).

Non-goals: paid courses, proctoring, certificates for theory lessons, any
access to the app for learners.

## 2. Accounts and sessions

- Learners live in their own tables (`academy_learners`, ...). They are not
  `users`: no workspace, no API key, no app session. A learner token is
  rejected by every app route, and an app token is rejected by every academy
  route (tests check both directions).
- **Sign-up** `POST /api/v1/academy/auth/signup {name, email, locale}` and
  **sign-in** `POST /api/v1/academy/auth/signin {email, locale}` both answer
  `202 {"status": "check_inbox"}` whatever the address, so they reveal
  nothing about which emails have accounts. Sign-up on an existing address
  sends a sign-in link; sign-in on an unknown address sends nothing.
- The **magic link** is `https://learning.mymlflow.com[/es]/courses/signin/#token=...`.
  The token sits in the URL fragment, so it never reaches a server log or a
  `Referer` header. It is single-use, expires after 30 minutes
  (`PYCARET_ACADEMY_LOGIN_TTL_MINUTES`) and a newer link invalidates older
  ones. Only its SHA-256 is stored.
- `POST /api/v1/academy/auth/verify {token}` claims the link with one
  conditional UPDATE, marks the email verified, and returns a **session
  token** (`lrn_...`, 14 days, `PYCARET_ACADEMY_SESSION_TTL_DAYS`).
- **Why a bearer token in `localStorage`, not a cookie.** The site is a
  static export on `learning.mymlflow.com` and the API is on `app.mymlflow.com`. A
  cookie set by the API would be a third-party cookie for the site (blocked
  by Safari and by Chrome's third-party cookie phase-out) and would need
  `SameSite=None` plus CSRF defences. A bearer token sent in the
  `Authorization` header needs neither, and CORS for `/academy` can stay
  credential-less. The token is **opaque** rather than a JWT so it can be
  revoked (sign-out, account deletion) and can never be mistaken for an app
  JWT signed with the same secret. Only its hash is stored. The XSS risk of
  `localStorage` is bounded: the site renders no user-supplied HTML, and the
  token unlocks only the learner's own progress, exams and certificates.
- Pre-registration hijack: a name typed at sign-up for an address that is
  not verified yet is stored on the link, not on the account, and applied
  only when that link is used. Someone who signs up with another person's
  address cannot fix the name on that person's certificates.

## 3. Rate limits

All use the existing limiter (`ratelimit.py`, trusted `X-Forwarded-For`
through `client_ip`) and answer 429 with `Retry-After`.

| Bucket | Default | Applies to |
|---|---|---|
| `academy-auth` per IP | 10 / hour | sign-up, sign-in |
| `academy-mail` per email | 3 / hour | sign-up and sign-in share it |
| `academy-verify` per IP | 20 / hour | verify |
| `academy-public` per IP | 60 / minute | certificate lookup |
| `academy-write` per learner | 600 / hour | progress writes, exam start / submit |

## 4. Exams

- Question banks live **only on the server**:
  `services/api/pycaret_server/academy/courses/<course>/questions.yaml`.
- `POST /me/exams/{course}/attempts` draws the questions for one attempt:
  `exam.draw.app` app questions plus `exam.draw.concept` concept questions,
  spread across modules (round-robin over shuffled modules), in random order,
  with options shuffled. The draw and the option order are stored on the
  attempt. If an attempt is still open, the same attempt is returned, so a
  reload does not burn an attempt or reshuffle.
- The payload has prompts and option texts only. Question ids are
  positional (`q1`...), option ids are letters (`a`...). Correct flags,
  bank ids, modules, kinds and review links are never sent before or after
  grading.
- Grading is server-side: a single-answer question is right when the one
  chosen option is the correct one; a multiple-answer question is right when
  the chosen set equals the correct set. Score = right / total.
- The result shows the score, pass / fail, right / total **per module** and
  **per kind** (app, concept), and a de-duplicated list of steps and theory
  lessons to review, built from the `review` refs of the missed questions.
  It never says which question was wrong or what the right answer was.
- Limits: `max_attempts` (3) started attempts per `attempt_window_hours`
  (24, rolling); `time_limit_minutes` (40) per attempt plus 60 s grace; a
  late submit answers 410 and the attempt counts as failed. A learner who
  already holds the course's certificate cannot start another attempt
  (409 `already_certified`).
- Pass mark `pass_score` (0.8). A pass issues the certificate in the same
  transaction.

## 5. Certificates

- One per learner and course (unique constraint). Snapshot of the learner's
  name, the course version and the score at issue time.
- Code `MLF-XXXX-XXXX-XXXX`: 12 Crockford base32 characters from `secrets`
  (60 bits). Lookups accept lower case and missing dashes.
- Public `GET /api/v1/academy/certificates/{code}` answers
  `{code, name, course_id, course_title: {en, es}, issued_at, status}` with
  `status` `valid` or `revoked`; never the email. 404 for an unknown code.
- `GET /api/v1/academy/me/certificates/{code}/pdf?locale=en|es` (owner only)
  returns an A4 landscape PDF built by `academy/pdf.py`, a small pure-Python
  writer (standard Helvetica fonts, WinAnsi encoding, the stacked mlflow tile
  drawn from its vector paths). No new dependency. Characters outside
  Windows-1252 print as `?`.
- `DELETE /api/v1/academy/me` deletes the learner with progress, attempts and
  certificates. Their codes stop verifying.

## 6. API summary (`/api/v1/academy`)

| Method + path | Auth | Purpose |
|---|---|---|
| `POST /auth/signup` | none | name, email, locale; 202 |
| `POST /auth/signin` | none | email, locale; 202 |
| `POST /auth/verify` | none | magic-link token -> `{token, expires_at, learner}` |
| `POST /auth/signout` | learner | revoke this session; 204 |
| `GET /me`, `PATCH /me`, `DELETE /me` | learner | profile (name, locale) |
| `GET /courses` | none | course ids, titles, module / step ids, exam rules |
| `GET /me/progress?course=` | learner | `{courses: {id: [module/step, ...]}}` |
| `PUT /me/progress/{course}/{module}/{step}` | learner | mark done (idempotent) |
| `DELETE /me/progress/{course}/{module}/{step}` | learner | unmark |
| `GET /me/exams/{course}` | learner | rules, attempts left, next attempt time, open attempt, last result, certificate |
| `POST /me/exams/{course}/attempts` | learner | start (or resume) an attempt |
| `GET /me/exams/attempts/{id}` | learner | open attempt questions, or the result |
| `POST /me/exams/attempts/{id}/submit` | learner | `{answers: {q1: ["b"], ...}}` -> result |
| `GET /me/certificates` | learner | the learner's certificates |
| `GET /me/certificates/{code}/pdf` | learner | PDF download |
| `GET /certificates/{code}` | none | public verification |

CORS: `AcademyCorsMiddleware` answers only `/api/v1/academy/*`, for
`PYCARET_ACADEMY_CORS_ORIGINS` (default `https://learning.mymlflow.com`),
without credentials, allowing the `authorization` and `content-type` headers
and exposing `Retry-After` and `Content-Disposition`. The audit middleware
skips `/api/v1/academy` (answers in bodies, no app user).

Settings: `PYCARET_ACADEMY_ENABLED` (true; off = 404), `PYCARET_ACADEMY_SITE_URL`
(`https://learning.mymlflow.com`, base of magic links and of the verify link
printed on certificates), `PYCARET_ACADEMY_CORS_ORIGINS`,
`PYCARET_ACADEMY_LOGIN_TTL_MINUTES` (30), `PYCARET_ACADEMY_SESSION_TTL_DAYS`
(14), and the `PYCARET_RATE_LIMIT_ACADEMY_*` limits of section 3. Sign-up and
sign-in answer 503 while SMTP is not configured.

## 7. Course format (how to add a course)

A course has two halves that must list the same modules and steps; the API
test `test_academy_catalog.py` fails when they drift.

### 7.1 Server half (structure + exam)

```
services/api/pycaret_server/academy/courses/<course>/course.yaml
services/api/pycaret_server/academy/courses/<course>/questions.yaml
```

`course.yaml`:

```yaml
id: foundations              # url slug, [a-z0-9-]
version: 1                   # bump when the exam changes meaningfully
title:
  en: "Mlflow Foundations: from data to a deployed model"
  es: "Fundamentos de Mlflow: de los datos a un modelo desplegado"
modules:                     # order = course order
  - id: navigation
    steps: [open-the-demo, tour-the-app, workspaces-and-projects, frame-the-problem]
exam:
  draw: {app: 12, concept: 8}   # questions per attempt, by kind
  pass_score: 0.8
  time_limit_minutes: 40
  max_attempts: 3
  attempt_window_hours: 24
```

`questions.yaml` (a list):

```yaml
- id: nav-01                 # unique in the course; never shown to learners
  module: navigation         # a module id from course.yaml
  kind: app                  # app (how to use mlflow) | concept (data science)
  type: single               # single (exactly 1 correct) | multiple (2+ correct)
  prompt:
    en: "Where do you open the profile of a dataset?"
    es: "¿Dónde abres el perfil de un conjunto de datos?"
  options:                   # 3 to 5; order does not matter (shuffled per attempt)
    - correct: true
      en: "Data, then the dataset, then Explore"
      es: "Datos, luego el conjunto, luego Explorar"
    - en: "Runs, then Compare"
      es: "Ejecuciones, luego Comparar"
    - en: "Deployments, then Health"
      es: "Despliegues, luego Salud"
  review:                    # optional; shown when missed, never as a hint
    steps: [data/profile-a-dataset]      # <module>/<step> in this course
    lessons: [data/exploratory-data-analysis]   # theory lesson slugs
```

Rules the loader enforces (startup and tests): unique ids, a known module,
`kind` and `type` values, 3 to 5 options, one correct option for `single` and
at least two for `multiple`, both locales on every prompt and option, review
steps that exist, and enough questions of each kind for the draw. Write
options of similar length and style so the right one does not stand out;
avoid "all of the above".

### 7.2 Site half (lessons)

```
apps/learn/content/courses/index.json                 ["foundations", ...] (catalog order)
apps/learn/content/courses/<course>/course.json       metadata, modules, steps
apps/learn/content/courses/<course>/<locale>/<module>/<step>.mdx
```

`course.json`:

```json
{
  "id": "foundations",
  "level": "beginner",
  "hours": 3,
  "title": { "en": "...", "es": "..." },
  "summary": { "en": "...", "es": "..." },
  "outcomes": { "en": ["..."], "es": ["..."] },
  "modules": [
    {
      "id": "navigation",
      "title": { "en": "...", "es": "..." },
      "description": { "en": "...", "es": "..." },
      "steps": ["open-the-demo", "tour-the-app", "workspaces-and-projects", "frame-the-problem"]
    }
  ]
}
```

Step frontmatter (both locales, same keys; Spanish files add `sourceHash`
like the theory lessons):

```yaml
title: "Open the free demo"
description: "One line shown in the course outline."
kind: app                    # app (hands-on in mlflow) | concept (idea behind it)
minutes: 6
app:                         # app steps: where the "Open in mlflow" button goes
  section: overview          # a /go/<section> id or alias (see lib/urls.ts)
  demo: true                 # also show "Try it in the free demo"
theory: [craft/ml-workflow]  # theory lesson slugs to read next
docs: [getting-started/tour] # product docs slugs on mymlflow.com
checkpoint: "You should see ..."   # optional: how the learner knows it worked
```

Body: plain MDX with the shared kit (`<Steps>`, `<Tip>`, `<Note>`,
`<Warning>`, tables). App steps are short numbered instructions with the
exact screen and button names of the app (English UI labels in the English
file, Spanish UI labels in the Spanish file), then one or two paragraphs of
why. Concept steps explain the idea in 300 to 600 words and link to the
theory lessons for depth. No screenshots, no emojis, no invented numbers.

### 7.3 Adding a course, mechanically

1. Pick an id; add it to `content/courses/index.json`.
2. Write `course.json` and the `course.yaml` twin (same module and step ids).
3. Write one MDX per step in `en`, then translate to `es`.
4. Write `questions.yaml`: at least `1.5 x draw` questions per kind, about
   60 % app and 40 % concept, every module covered.
5. Run `uv run --package pycaret-server pytest services/api/tests/test_academy_catalog.py -q`
   and `cd apps/learn && npm run typecheck && npm run build`.

## 8. Site routes

| Route (en; es under `/es`) | What |
|---|---|
| `/courses/` | course catalog |
| `/courses/<course>/` | outline, progress, exam card, certificate card |
| `/courses/<course>/<module>/<step>/` | one step; "Mark step as done" |
| `/courses/<course>/exam/` | exam (client side, signed in) |
| `/courses/signin/` | magic-link landing (`#token=`) |
| `/courses/certificates/` | the learner's certificates, PDF download |
| `/verify/` | public verification (`?code=`) |

Progress is kept on the server when signed in; before sign-in it is kept in
`localStorage` and uploaded after the first sign-in. The header gains
"Courses" and, when signed in, the learner's first name with a menu (My
certificates, Sign out).

## 9. First course

"Mlflow Foundations: from data to a deployed model" (`foundations`), six
modules of four steps each (navigation and projects, data and profiling,
pipelines and preprocessing, training and comparing runs, deploying and
testing, monitoring and drift), and a bank of 40 questions (24 app, 16
concept), 20 drawn per attempt (12 + 8).

## 10. Proposed next courses

1. **Time series forecasting in mlflow** (`time-series`): forecasting
   projects, the forecast workbench, horizons and backtesting windows,
   seasonality and stationarity, comparing forecasters, monitoring a
   forecast.
2. **Model monitoring and MLOps** (`mlops`): deployment health, drift
   reports and thresholds, alert rules and webhooks, scheduled and guarded
   retraining, registry stages and approvals, external models, reproducibility.
3. **Administration and security for workspace admins** (`admin`): members
   and roles, project access, API keys and their scopes, audit log, secrets
   and connections, plans and usage, SSO-free sign-in policy, backups.
4. **Data scientist practitioner** (`practitioner`): an advanced exam-led
   course over the whole curriculum: problem framing, leakage, validation
   design, metric choice under imbalance and cost, tuning without
   overfitting, ensembles, interpretability and fairness checks, with
   case-study questions that use the app as the lab.
