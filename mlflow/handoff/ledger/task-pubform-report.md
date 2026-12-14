# Task PUBFORM report: public prediction form

Branch `feat/studio-v2-pubform`, worktree `.worktrees/sv2-pubform`. Design: `design-pubform.md`.

## Built
- Backend: `public_forms` / `public_form_usage` (migration `c5f1a8d3e7b9` on the single head `b3e7c1a9d5f2`, reversible), `pubform/{schema,explain,page}.py`,
  `api/public_forms.py` (editor routes under `/deployments/{id}/form`, public `/f/<token>` page + logo, JSON `/api/v1/public/forms/<token>[/predict]`),
  plan cap `max_form_predictions_per_month` (free 300, pro 10 000, team 100 000, self-hosted unlimited), settings, demo block, session-only create/rotate,
  audit skip for `/f/` and `/api/v1/public/forms`, log redaction for the new paths, nginx `/f/` and regex location, Vite proxy, OpenAPI tag, en+es error strings.
- Web: `PublicFormCard` on the deployment Overview (create, link shown once with Copy, on/off, new link, delete, usage, editor dialog with title, description,
  logo, rename/help/hide + fixed value per question, yes/no decision), en+es strings and a HelpTip.

## Tests (VPS, committed HEAD)
- pytest: `test_public_forms.py` 58 passed, `test_error_codes.py` 7 passed (run on the backend commit; later commits touched only web files).
- vpsci ALL on the first run: tsc 0, eslint 0, vitest 205/206 files, 1851/1852 tests (one test of mine expected the link after a mocked reload; fixed).
  Final vpsci ALL result: see the final message / `pubformci2`.
- Covered: token hash only stored, link shown once, malformed/unknown/disabled identical 404, rotate, disable/enable, delete, sharing-off closes forms for good,
  roles (viewer/outsider/no auth), API-key refusal (scope table), strict script-free CSP and no CORS, en/es page, result page and per-field errors,
  validation matrix (type, range, integer, list, date, required, unknown/hidden keys), hidden fields (fixed value, not overridable), renaming with cleaning and escaping,
  logo type/size/magic-byte checks, per-IP, per-form, view and guess limits, invalid answers count, monthly cap (and not reset by delete+recreate), paused deployment,
  generic error on model failure (no internals, no count), no audit/token in logs, deployment logs untouched, explanation (leading feature, directions, regression, hidden never explained), decision threshold, single migration head.

## Not done / not verified
- Not run in a real browser (no visual QA at 375 px, light/dark); the page CSS is written for it but unseen. The Postgres migration was not run (SQLite via `create_all` in tests).
- `test_demo.py` and the full pytest suite were not re-run (only my file and the error-code test); the demo route table lists the new routes.
- Class labels are shown raw (no renaming of the model's answers); the decision is only for models with exactly two classes.
- Caddy logs in front of nginx (outside the repo) must not print paths; owner to confirm, as with share links.

## Decisions for the owner
- Page is server-rendered HTML with a plain form post (no JavaScript at all): strict CSP, works on any phone, crawlers/no-JS fine. Results re-render the same URL (POST).
- One form per deployment; link shown once (hash only); rotate replaces it, delete removes it. A form is bound to the token, not to the deployment's auth mode.
- The model has no stored decision threshold in this codebase, so the editor sets the limit, class and wording on the form.
- Explanation is a per-feature what-if (replace one answer with the typical value, one batch call), top 5; no SHAP.
- Visible questions start empty (nothing from the training data is prefilled); choices are the training categories (up to 50, else free text); numeric bounds are the observed range widened tenfold.
- Public sharing switch of the workspace governs forms too; turning it off disables them permanently.
- Form predictions are not written to PredictionLog nor the deployment counters; the form keeps its own count. The monthly cap is per workspace and overshoots by at most the in-flight requests.
- Forms survive their creator leaving the workspace (they belong to the deployment), unlike share links.

---

# Fix round (security review CHANGES)

## Done (each with tests in `test_public_forms.py`, now 97)
- M1: nginx `client_max_body_size 64k` on `/api/v1/public/(shares|forms)/`; the JSON predict route no longer has a Pydantic body: it runs the per-IP guard and the token lookup first,
  then reads the body with `_read_capped` (32 KB, also without Content-Length), then parses it by hand (bad JSON, NaN, deep nesting, 5000-digit ints: coded 400). `RequestHygiene` skips this path
  so it cannot buffer the body first. The page POST (`/f/`) works the same way.
- S1: categories seen fewer than 5 times are not offered (`PYCARET_FORM_MIN_CATEGORY_COUNT`), columns with more than half distinct values or more than 50 values become free text
  (`PYCARET_FORM_MAX_CATEGORY_RATIO`), options sorted alphabetically; a new form is created DISABLED and the editor presses "Publish" (UI shows the choices people will see).
- S2: per-IP limit across all forms (30/min) and per day (150), plus per form per IP and per form; per-form daily cap 200 (`PYCARET_FORM_DAILY_CAP`).
  Prod (read from `infra/docker/docker-compose.prod.yml`, names only): `PYCARET_RUNS_BACKEND=redis` with `PYCARET_REDIS_URL`, `PYCARET_TRUST_FORWARDED_FOR=true`, `PYCARET_FORWARDED_FOR_HOPS=2`: counters are in Redis, not the in-memory store.
- S3: `coerce` can only return a value or a `FieldError` (overflow, huge ints, odd types, lists, NUL); fuzz tests over every kind and over the wire.
- S4: monthly cap is one conditional `UPDATE ... WHERE count < cap` (slot taken before predicting, given back if the prediction fails); per-form daily cap added.
- S5: PATCH, DELETE, logo PUT/DELETE, create and rotate are session-only; publishing and rotating are rate limited and check the workspace switch.
- S6: "Report this form" / "Denunciar este formulario" mailto `contacto@mymlflow.com` with the form id (never the token); operator kill switch `PYCARET_FORM_DISABLED_IDS` (comma-separated form ids).
- S7: logos are decoded with Pillow (added `pillow>=10` to the API dependencies; already in the lock), refused above 1 MP before decoding (`PYCARET_FORM_LOGO_MAX_PIXELS`), redrawn as a PNG up to 400 px with no metadata.
- S8: `logo` column is deferred (page views never read it); `logo_etag` column (migration edited in place, branch not shipped); logo served at `/f/<token>/logo?v=<etag>` with ETag, 304 and `immutable` caching.
- S9: default title "Prediction form" (not the model name); labels start humanized (editor note says to review them); numeric bounds are now 1000x the observed span so a visitor cannot probe the training min/max; range errors name no limit.
- S10: keys escaped in ids; logo body read after authentication; other workspaces' deployments answer the same 404 as missing ones; forms die when their owner leaves (like shares), publishing or rotating makes the actor the owner; deleting a deployment deletes its form explicitly.

## Notes
- Migration `c5f1a8d3e7b9` edited in place (new `logo_etag` column); any dev database that ran the first version must be recreated.
- Default labels are humanized column names, shown only after the editor publishes; there is no per-label confirmation step.
