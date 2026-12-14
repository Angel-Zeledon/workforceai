# Design: adverse-action reason codes (WAVE10-REASONCODES)

Branch feat/studio-v2-reasoncodes (from int20 1a8672bb). Migration a7c3e9b1d5f2 after f1a3c5e7b9d2.

## Problem
A bank or fintech that denies credit, or holds a payment, must tell the person the main reasons in plain words
(ECOA / Reg B style adverse-action notices; EU AI Act: logging, human oversight, explainability for credit scoring).
Today a deployment can add `decision` (yes/no at a cut-off, "action rule") to every output, but nothing says WHY.
Auditors also ask three things: where do the reason texts come from, can a protected feature ever be quoted, and are
the reasons informative and stable.

## How it is done in practice
Scorecards: "points below max" per characteristic, mapped by the lender to a short list of reason codes (the FICO
"reason code" lists, 4 per notice). ML models: SHAP-style contributions against a reference population, grouped by
feature to the same kind of code list. Features that are prohibited (age, sex, marital status, race, zip as a proxy)
must not appear, and the lender keeps the code table under change control.

## What we build
1. Reason code table per deployment (`deployment_reason_codes`, one row, JSON `entries`, `version` + 1 on each save).
   Entry = `{code, features[], text{en,es}, allowed, note?}`. A feature is in at most one entry. `allowed=false` means
   "not allowed as reason": its contribution is dropped, never moved to another code. Suggested defaults are generated
   deterministically from feature names (a keyword lexicon, en+es, tokenised names so "mortgage" is not "age"); features
   that look protected are suggested as not allowed; unknown names get a generic, flagged text. No LLM in this wave: the
   endpoint response carries `advisory: false`; a hook (`suggest_entries`) is the single place an LLM draft could be added later,
   and it would only fill the editor, never save.
2. Which answer is adverse: `adverse_decision` (`yes` or `no`) of the deployment's action rule (requires an active
   `decision_rule`; the cut-off is that rule's). Default `yes` = the rule's positive class (e.g. default / fraud) is the
   adverse outcome for the person. The UI makes the user confirm it.
3. Method (documented in the response and the notice appendix, `method` field):
   - `shapley` (default): sampled permutation Shapley values on the model's RAW inputs, interventional, against a
     reference population, in the scale of P(adverse). Deterministic (seeded; same row, same table, same answer whatever the
     batch). 8 permutations (antithetic pairs). Contributions sum to f(x) - mean f(reference) up to sampling noise.
   - `occlusion`: replace one feature by each of K reference values, contribution = f(x) - mean.
   - `points_below_max`: same but the best (lowest adverse score) reference value: "how much better could this
     feature have been", the scorecard reading.
   The reference population is the model's own holdout (never training rows), sampled (<= 200 rows, seeded);
   `baseline = approved` keeps only holdout rows the rule approves (default; falls back to all rows when < 30, and says so),
   `all` keeps everyone. No shap dependency is needed (model-agnostic, works on the whole pipeline).
4. Selection per adverse row: contributions summed per code over the code's features; only codes with net contribution
   > `min_contribution` (default 0.001 of probability) i.e. that pushed TOWARD the adverse outcome; ranked by contribution,
   ties by code; top N (default 4, max 6). Not-allowed and unmapped features never appear. Fewer than N is normal.
5. Outputs: REST predict (`predictions[i].reasons` for adverse rows, response `reason_codes` = rule used, or
   `reason_codes_error` with a coded error: a missing reason is never silent), batch files and scheduled lists
   (columns `reason_1_code`..`reason_N_code`, `reason_1_text`.., `reason_codes` joined), CRM push: the base has no CRM module, so
   the scheduled list columns are the hook (`reasoncodes.service.crm_fields`, documented). Public (anonymous) callers get no reasons
   (model-extraction oracle). Printable notice: `POST /deployments/{id}/reason-codes/notice` returns a self-contained HTML
   page (print stylesheet; "Save as PDF" in the browser), en or es; applicant name/reference/date are typed in by the user, sent per request,
   never stored and never written to the audit log.
6. Stability check on the holdout (`POST .../check`): share of denials where each code appears and is first, warn when a code
   covers > `dominant_share` (default 70%) of denials (uninformative); share of denials with no reason; near-identical twin rows
   (numeric inputs moved by <= 1% of their spread, seeded) compared: mean top-1 agreement / set overlap, warn < 80%;
   forbidden features the model uses; important unmapped features. Stored in `last_check`.
7. Performance: contributions are computed in batches (one model call per chunk of hybrid rows), only for adverse rows;
   cap `reasoncodes_max_evals` (3M model evaluations) and `reasoncodes_max_seconds` (45 s) -> coded 422 `reasoncodes_too_costly` /
   504 `reasoncodes_timeout`. Batch / scheduled runs that hit a cap fail with that code (a denial list without reasons would be wrong);
   online responses carry `reason_codes_error` and the predictions still return.

## API (tag `reason-codes`)
- GET `/deployments/{id}/reason-codes` (viewer): config or suggested defaults (`saved:false`), model inputs, warnings, last check.
- PUT same (workspace writer): save table + settings (`enabled` needs an active decision rule).
- DELETE same: forget it.
- POST `.../suggest`: deterministic suggested table.
- POST `.../preview`: up to 25 rows (sent, or holdout sample), unsaved `entries` allowed -> decision, reasons, top contributions with why dropped.
- POST `.../check`: stability on the holdout (rate limited, 6/min).
- POST `.../notice`: HTML notice.
- MCP read tool `get_reason_codes(deployment_id)`.

## UI
Deployment page, card "Reason codes" under the decision card: switch, adverse answer, top N, method, baseline, language,
table editor (code, inputs, en text, es text, allowed), "Suggest", warnings, preview on sample rows, check, print notice. HelpTips on
reason code, baseline, method, not allowed, stability. en+es.

## Not done
LLM-drafted texts; PDF binary (browser print); CRM push itself (no module on the base); regression / multiclass models (yes/no only,
like the decision optimizer); text/image deployments; challenger-answered requests (coded note).
