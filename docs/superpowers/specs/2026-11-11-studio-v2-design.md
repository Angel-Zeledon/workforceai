# Studio v2 — algorithm configuration, training screen, results, accounts, visual refresh

*Written 2026-11-11. Branch `feat/studio-v2`. Approved visual reference:
`docs/superpowers/specs/assets/2026-11-11-studio-v2-mockup.html` (open it in a
browser — it is the binding look for every new screen).*

## Intent

The product owner wants PyCaret's control plane to feel like a complete,
modern visual ML product: connect a dataset, choose per-column transforms
(already built: Pipeline Studio), then **pick one or several algorithms,
configure every hyperparameter of each from menus, press Train, watch a calm
loading screen, and land on results**. Around that core it must have what any
public app has: sign-up, login, themes, terms of use, privacy and cookie
policies.

## What the owner decided (verbatim intent)

1. **Configure before training.** All parameters are chosen *before* Train,
   on a dedicated "Algorithms" step. Several algorithms can be selected and
   each configured independently.
2. **Every hyperparameter of every algorithm as a selection menu** — derived
   from the engine, never hand-listed (PORPUSE.md §7–§8).
3. **Per-algorithm Automatic / Manual toggle.** Automatic = estimator
   defaults. Manual = the parameter form.
4. **After Train: only a loading screen** with a purely aesthetic animation
   (unrelated to training internals) plus a short line saying which algorithm
   is running, *N of M*, and approximate time remaining, and a progress bar.
   No step-by-step breakdown.
5. **Layout of the approved mockup** (left: algorithm list with task tabs,
   search, family groups, checkboxes; right: one card per selected algorithm
   with toggle + parameters, primary params visible, "Advanced parameters (N)"
   collapsed; footer button "Train N algorithms").
6. **Visual language:** inspired by Azure ML Studio's clarity but *not* a
   copy (no Microsoft blue top bar, no breadcrumb/command-bar replica).
   **No emojis anywhere — line icons.** **Modern typography: Geist** (Geist
   Mono for parameter names / numbers). Light surfaces, zinc neutrals, blue
   `#2563eb` accent with a blue→cyan (`#2563eb`→`#06b6d4`) gradient for the
   brand mark, progress bars and the animation. Rounded (8–14px) corners.
7. **Full app:** login, sign-up, results, themes, terms, privacy, cookies.

## Calls made by the builder (owner may revise)

- **Public deployment assumed.** Open sign-up exists but is controlled by a
  server setting `allow_public_signup` (default **false** so existing
  self-hosted installs don't silently open registration; `.env.example` and
  the dev compose set it **true**). The login page only shows "Create account"
  when the server says sign-up is enabled.
- **Legal pages are templates**, clearly marked for legal review, with
  placeholders for the operator's name and contact. Sign-up requires ticking
  acceptance of Terms + Privacy; the acceptance timestamp and terms version
  are stored on the user.
- **Cookie banner:** the app stores only essential data (auth token, UI
  preferences in localStorage). The banner is informational with a link to
  the cookie policy and a dismiss button whose dismissal is remembered. No
  tracking is added.
- **No password-reset-by-email** (there is no mail infrastructure); the login
  page says to contact the workspace administrator.
- **UI language stays English** to match the rest of the app. Spanish copy in
  the mockup is illustrative. (i18n is a separate project.)
- **Themes:** the existing light / dark / system picker stays; light is the
  default and the reference. Every new screen must also work in dark.
- **Task tabs** (Classification / Regression / Clustering / Anomaly /
  Time series) are shown; a pipeline's task is fixed by its experiment, so the
  non-matching tabs are visible but disabled with a tooltip explaining why.
- **Algorithm families** for grouping are derived deterministically from the
  estimator's module, not hand-listed per model.
- **Icons:** `lucide-react`. **Fonts:** self-hosted via
  `@fontsource-variable/geist` and `@fontsource-variable/geist-mono` (no
  Google Fonts request — matters for the privacy policy). Both are new
  dependencies → ADR in `docs/revamp/DECISIONS.md`.
- **Global restyle by token remap:** the Tailwind `accent` palette becomes the
  blue scale and `ink` becomes the zinc scale, so every existing page picks up
  the new look without per-page rewrites; the shell (sidebar → icon rail) and
  the screens in scope are rebuilt explicitly.

## Goals

- Every model of the experiment's task is selectable, grouped, searchable.
- Every hyperparameter the catalogue reports is editable with the right
  control (int/float with range → slider + number box; enum → select; bool →
  switch; unknown → text box parsed as JSON literal, falling back to string).
- Manual params reach the estimator (`create_model(model_id, **params)`) for
  each trial independently; invalid params are rejected with 422 before any
  job is queued.
- Loading screen shows real numbers only (trials finished / total from the
  API; ETA from mean duration of finished trials; "Estimating…" before the
  first finishes). Honors `prefers-reduced-motion`.
- Results screen ranks the run's trials by the primary metric, highlights the
  best, shows training time and model size, links to trial detail.
- Sign-up / login / legal / cookie banner work end to end.

## Non-goals

- Step-by-step training breakdown, per-fold events (owner dropped it).
- Bayesian / Optuna tuning, i18n, email flows, OAuth/social login.
- Finishing the other abandoned branches (`profile-signals`, `export-bundle`,
  `deep-learning`, `reco-ui`) — untouched.

## Anti-goals

- Emojis or text glyphs (`×`, `▸`, `⌄`) as icons in the new screens/shell.
- Hand-maintained model or parameter lists.
- Fabricated progress or ETA numbers.
- Opening public registration on existing installs by default.
