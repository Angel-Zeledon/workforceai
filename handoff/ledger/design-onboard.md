# Design: start from a business question (ONBOARD, wave 8, 2026-12-08)

Branch `feat/studio-v2-onboard` (worktree `sv2-onboard`, base int20 cf90b373). Audit GTM-4 (product assumes a data person).

## Problem
A new account lands on an empty workspace whose first actions are "New project", "Start from a use case" (ML
vocabulary: task, target, algorithm) and a checklist "add a dataset, build a pipeline, train". The SME owner, the
sales/ops manager or the agency doing it for them starts from a question ("who will stop buying?", "how much will I
sell?"). Every answer already exists in the product (use-case templates, customer pack, forecasting with holiday
calendars, uplift, recommender, "why it changed", store connectors, data doctor, decision/impact), but it is five
screens away and named after the technique.

## How businesses do it (what we copy)
Tools sold to SMEs (Pecan, Graphite Note, Akkio) open on the business case, ask for "the data this question needs"
with a checklist and an example file, pick the technique and settings for you, and land on a list to act on with its
money value. The technique stays reachable for the analyst. Agencies set it up for a client.

## What we build (web, reuse only; no new engine)
1. **`/workspaces/:wsId/start` "Start with a question"** (new page `pages/StartFlow.tsx`), four steps in one page,
   step in the URL (`?q=<question>`), progress remembered per user + workspace in localStorage
   (`mlflow.flow.start.<user>.<ws>`, wiped at sign-out like other app keys; ids only, no data):
   1. **Question**: 8 cards in plain words. Catalogue = pure data `components/start/questions.ts`:

      | question | engine (existing) | data asked for | example data | result screen |
      |---|---|---|---|---|
      | leave: which customers are about to stop buying | customer pack | orders: customer, date, amount | `customers/example` | Customers `?source=&tab=watch` (watch list, value) |
      | sales: how much will I sell in the coming weeks | template `store-daily-forecast` (+ holiday calendar of a country) | date, sales; optional store/product | template sample | trial `?tab=impact` + run `?tab=forecast` |
      | discount: who should get the discount | uplift on a classification model | past offer: got it (yes/no, random), bought (yes/no) | none (explains how to start a test with the customer pack's control group) | trial `?tab=uplift` |
      | recommend: what to recommend to each customer | recommender | order lines: customer, product; optional qty, date | `customers/example` | Deployments `?tab=recommender` |
      | why: why did my sales change | drivers | rows with date, amount and details | `customers/example` | dataset `profile?tab=why&metric=&date=` |
      | invoices: which invoices will be paid late | template `invoice-late-payment` | invoices with "paid late yes/no" | template sample | trial `?tab=impact` (decision) |
      | leads: which leads will buy | template `lead-scoring` | leads with "became a customer yes/no" | template sample | trial `?tab=impact` (decision) |
      | restock: how much should I reorder | template `restock-units` | products/weeks with units to reorder | template sample | trial `?tab=impact` |
   2. **Data**: plain checklist of what each row must hold, required vs optional, "download an example file"
      (template data-template endpoint, or a small static orders CSV). Three ways in: use the example, upload a file
      (existing `AddDataDialog`), connect the shop (existing connections settings + `AddDataDialog` database tab), or
      pick a table already in the workspace. Then the columns are matched to the checklist (name hints en/es, user can
      change each with a select) and anything missing is said in business words. For model questions the existing
      **Data doctor** runs on the chosen table with the mapped outcome, and "Apply the suggested fixes" applies its
      drop/imputation/class-weight fixes (existing `applyFix`/`isFixApplied`) to the pipeline we are about to create.
      Forecast: a country select for public holidays (existing `forecast.calendar`).
   3. **Run** with the defaults of the existing template/pack: example data = existing `use-case-templates/{id}/use`
      then `pipeline-specs/{id}/execute`; own data = `projects` create (with the agency client when chosen) +
      `pipeline-specs` create (template task, target = mapped outcome, template steps whose columns exist after
      renaming the mapped roles, mapped id column dropped, doctor fixes, template `model_selection` with the mapped
      date/series column and calendar) + execute. Pack/recommender/drivers questions hand off to their page with the
      table (and columns) preselected; the recommender is built directly with `recommenders` create (sync, defaults).
   4. **Result**: while training, a progress line (run status from the API, polled); when it succeeds, the best
      candidate (`/runs/{id}/trials`, `is_best`) and one button "See what to do and what it is worth" to the existing
      Impact/decision tab (uplift tab for the discount question, forecast chart link for sales). Failed: plain message
      + link to the run.
2. **Entry points**: empty workspace home shows the 8 question cards in place of the empty "no projects" state (with
   "I know what I'm doing: new project" kept); an unfinished flow shows "Continue: <question>" on the home; the
   sidebar gets a "Start with a question" link above the main nav (outside the stable 7-item list) and the mobile More
   sheet gets it too. Existing expert paths (new project, use-case gallery, checklist, studio) are untouched.
3. **Agency hint**: when `GET /workspaces/{ws}/clients` says agency mode is on, step 1 shows "Setting this up for a
   client?" with a client select (projects created by the flow get `client_id`) and a link to add a client.
4. Small reuse changes: Customers page accepts `?source=&tab=` (preselect + analyse once); Drivers panel accepts a
   preferred metric/date from `?metric=&date=`; `AddDataDialog` passes the created data source to `onAdded` for file
   and database uploads too (it already did for url/samples/synthetic).

## API (minimal, additive)
- `GET /use-case-templates`: new field `model_selection` (the template's defaults, `UseCaseTemplate.model_selection()`),
  so the web does not duplicate them for own data.
- `POST /workspaces/{ws}/use-case-templates/{id}/use`: optional `client_id` in the body (same check as project create:
  agency mode on and a client of this workspace, else the existing coded 402/404).
- No new table, no migration, nothing measured server-side.

## What we do not build
No persona column / signup question (the question cards are the routing; experts click past them); no LLM; no new
sample for uplift (needs randomised data we do not have: the flow says how to start one); no server-stored progress;
no changes to plans/limits (evaluation accounts get everything; writes follow the existing roles, viewers see the
cards read-only). Landing site copy (GTM-4 bullet 3) is out of scope.

## Tests
vitest: question catalogue (matching, step adaptation, model selection mapping), StartFlow (question -> data -> run
with mocked APIs, agency hint, read-only), WorkspaceDetail empty state shows the questions, Customers `?source`,
Drivers prefill, AddDataDialog created callback. pytest: template `model_selection` field, `use` with `client_id`
(ok, other workspace's client 404, agency off 402).
