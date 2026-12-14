# WAVE8-ONBOARD report: Start with a question (GTM-4)

Branch `feat/studio-v2-onboard` (worktree `.worktrees/sv2-onboard`), base int20 `cf90b373`.
Design note: `design-onboard.md` (this folder).

## Status

- **Submitted `onboard-py2` and `onboard-ci2` (ALL); they supersede `onboard-py1` / `onboard-ci1`. Both are waiting for the controller.** I did no polling and have no test totals yet.
  - `onboard-py2` runs `test_onboard_start.py`, `test_use_case_templates.py`, `test_use_case_cases.py` (the new `caso_campana` dataset is parametrized in), `test_agency.py`, `test_error_codes.py` and `test_public_api.py`.
  - `onboard-ci2` runs ALL.
- Nothing was run locally (no pytest, tsc, vitest or npm). Only python was used to generate `datasets/caso_campana.csv` from its generator (with `future.infer_string` off, which reproduces the existing committed CSVs byte for byte).
- The `ast.parse` check passed on the 4 changed .py files.
- No CRLF or control characters in the changed files.
- en/es key parity checked by script (workspaces, nav, common, help/workspace).

## Commits

| Commit | What it adds |
|---|---|
| `9e7a0c65` feat(api) | Template `model_selection` in the list; `client_id` on `use` (404 `client_not_found`, 402 without agency mode); `test_onboard_start.py` (7 tests). |
| `13808dc7` feat(web) | Link prefill: My customers (`?source&tab&customer&date&amount&product`, analyses once), Why it changed (`?metric&date`), Who it helps (`?treatment`). AddDataDialog passes the created source for uploads and connections. Template type and client extended. Tests for each. |
| `5c7f8e5e` feat(web) | The flow itself (see "What was built"). |
| `3e14cb7a` docs | `getting-started/start-from-a-question` in en and es (stamped `sourceHash`), DOCS_NAV entry, release-notes entry. |
| `ae0d4bf5` feat(start) | Controller decisions (round 2), see below. |

## Round 2: controller decisions applied (`ae0d4bf5`)

1. **Sidebar: "Start with a question" is the FIRST item of the main list** (`MAIN_NAV`, section `start`, Lightbulb icon). The footer link and the extra More entry were removed (no duplicates); on phones it still appears in More because it is not a tab section. **The main list goes from 7 to 8 items; these tests were updated deliberately:** `nav/stableNav.test.ts` (order starts with `start`, resolves to `/workspaces/w1/start`), `nav/resolve.test.ts` ("same 8"), `components/Layout.test.tsx` (STABLE list starts with it; one link in the sidebar, `aria-current` on the start page, Projects not current, present in More), `components/CommandPalette.test.tsx` (`slice(0, 9)`). Nav label moved to `nav.json` `sections.start` (en/es); palette keywords added.
2. **Example past campaign.** New deterministic generator `caso_campana` (seed 1114) in `use_case_data.py`, committed `datasets/caso_campana.csv` (3,000 rows, 10 columns, ~113 KB) and its `index.csv` row. A made-up campaign: `recibio_oferta` given at random to ~70% (control ~30%: 915 rows, 196 buyers), outcome `compro`, heterogeneous effect (lapsing buyers and coupon users respond, loyal recent buyers and store customers do not) so Who it helps has persuadables and sleeping dogs. No new template (the template count of 13 is pinned by tests and the gallery); the discount question keeps the `lead-scoring` defaults and runs the normal own-data path on the sample: "Try it with example data" registers it via the existing `from-sample` route as "Example campaign (sample data)" / "Campaña de ejemplo (datos de ejemplo)" (reused if already added, numbered name on a clash), guesses `recibio_oferta` / `compro` / `id_cliente`, trains, and opens Who it helps with `&treatment=recibio_oferta`. Copy says plainly that it is made-up example data; the control-group explanation stays for own data.
   - Column guessing hardened on the way: the "who got it" column beats coupon counts (`cupones_usados_12m`), id columns are never a measure/date/outcome/treatment, the discount outcome must be a whole first word (`compro`, `bought`; not `dias_desde_ultima_compra`).
3. **Progress stays in localStorage** per user/workspace (no change).
4. **Agency check.** `use` with `client_id` now calls the shared `agency.core.require_agency` gate directly (then `get_client`), with no message of its own; it follows whatever decides agency mode at integration (the LICENSE branch). The test was renamed to `test_use_template_with_client_without_agency_mode_uses_the_shared_refusal`: it patches `core.agency_allowed` (not plan limits) and asserts the response has the same status and code the shared gate raises, and that nothing is created. No plan-based wording anywhere in this branch.
5. **Recommender progress.** While the recommender trains inside the request, the flow shows a status card with a spinner: "Building your recommendations… This takes about a minute. Stay on this page…" (en/es).

New tests in round 2: pytest `test_campaign_sample_is_a_fair_experiment`, `test_discount_question_runs_end_to_end_on_the_campaign_sample` (sample source → yes/no model with lead-scoring defaults → `GET`/`POST /runs/{id}/uplift`, balance ok/review); vitest `StartFlow.test.tsx` +3 (discount example end to end, reuse of an earlier campaign copy, recommender progress), `questions.test.ts` +1 (campaign matching, id never a yes/no). Docs en/es (sidebar first, example campaign, recommender minute; es `sourceHash` re-stamped `52bd9305d796`) and the release-notes entry updated.

## What was built

**Route and entry points**
- `/workspaces/:wsId/start?q=<question>` (`pages/StartFlow.tsx`), registered in ROUTES as `workspace.start` with en/es crumb and title.
- Entry points:
  - "Start with a question" in the sidebar footer, outside the Main `<ul>`, so MAIN_NAV is unchanged;
  - the mobile More sheet;
  - question cards on an empty workspace (`StartHome`; the existing "No projects yet" and "Create your first project" stay);
  - a "Continue where you left off" card while a started question is unfinished.

**Step 1: the question.** Eight cards (`components/start/questions.ts`), each mapped to an existing feature:

| Question | Feature that answers it |
|---|---|
| leave | My customers, overdue list |
| sales | `store-daily-forecast` plus a country holiday calendar |
| discount | Uplift on a yes/no model with the `lead-scoring` defaults |
| recommend | Recommender |
| why | Why it changed |
| invoices | `invoice-late-payment` |
| leads | `lead-scoring` |
| restock | `restock-units` |

**Step 2: the data** (`DataStep`)
- A plain checklist of needs, marked Needed or Helps.
- "Download an example file": the template's own data-template, or a small orders or campaign CSV.
- Ways to bring data:
  - "Try it with example data": the template's sample, or the customer pack's Example orders;
  - Upload or Connect (AddDataDialog);
  - pick an existing table.
- Column guessing works on en/es names (template column names first). Each guess can be changed, or set to "Not in my file".
- Missing needs are stated in business words.
- The data doctor runs on questions that train a model, with "Apply the suggested fixes" (only fixes that edit the pipeline).
- A country holiday select for the sales forecast.

**Step 3: the run**
- Uses the matching template's `model_selection` on the user's own columns:
  - supervised questions use the server's recommended steps, never touch the target, and drop the id column;
  - forecasting renames the template steps and sets date, series and calendar.
- Training is polled until it ends, and failures are explained.

**Step 4: the answer** (opens existing screens)
- The best model's Impact tab; Who it helps for the discount question, with `?treatment=` prefilled.
- A forecast link for the sales question.
- Customers, Why it changed and the recommender hand off directly to their pages with the columns prefilled.

**Agency hint.** Shown only when `agencyApi.overview().enabled`. A client select sends `client_id` to the project or template. Admins also get an "Add a client" link.

**Read-only members** see every step with the buttons disabled and a message. The agency call is not made for them.

**Progress**
- Ids only, kept in localStorage under `mlflow.flow.start.<user>.<ws>`, which sign-out already wipes.
- No migration, no new server-side tracking.

**Evaluation accounts** get the full flow. Nothing is gated, and there is no plan or upgrade wording.

## Tests added (vitest, not run locally)

- `components/start/questions.test.ts`: catalogue, matching en/es, missing and duplicate needs, pipeline building (forecast and yes/no), answer links.
- `components/start/startProgress.test.ts`
- `components/start/startActions.test.ts`
- `components/start/StartHome.test.tsx`
- `pages/StartFlow.test.tsx`: 7 tests, covering:
  - picking a question;
  - training on your own table and opening Impact;
  - missing needs in words;
  - handing off to customers;
  - example data with a client;
  - read-only;
  - the pseudo-locale check.
- Additions to existing tests:
  - `Layout.test.tsx` (the start link: footer, not in Main, in More);
  - `Customers.test.tsx` (link prefill, and a source that is not in the list);
  - `drivers.helpers.test.ts` (prefer);
  - `UpliftPanel.test.tsx` (preferTreatment).

## Not done / not verified

- No test or typecheck results until the controller reads `onboard-py2` and `onboard-ci2`.
  - The end-to-end campaign pytest trains 3 models on 3,000 rows in-process (timeout `scaled(300)`); if the box is slow it is the likeliest to time out.
  - The riskiest spots for tsc are typed i18n keys built from template literals (`start.questions.${id}.…`, `start.roles.${role}`, the `applyFixes` plural).
  - The new tests are unproven.
- Not checked visually at 375 px or in dark mode in a browser. Only standard tokens and grids are used.
- The recommender is still built inside the request (about a minute); the flow now shows a progress card, but closing the tab during that minute loses the hand-off (the recommender itself is still created server-side).
- Progress is per device, because it lives in localStorage.

## Decisions for the owner

All three round-1 questions were decided by the controller (sidebar first item: yes; example campaign: yes; server-side progress: no) and are applied above. Nothing open.
