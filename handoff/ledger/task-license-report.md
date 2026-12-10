# BIZFIX-LICENSE report

Status: submitted license-py1, license-ci1, awaiting controller. Nothing was run locally, so nothing is verified yet.
Worktree sv2-license, branch feat/studio-v2-license (base bb5097d5). Commits: 50c07532, 3ccc0925, b58ed3b7 (plus the last commit for the onvo test fixture, see git log).

| Finding | What changed | Commit | Tests |
|---|---|---|---|
| Plan model -> one evaluation account | `evaluation` limits (datasets, size, storage, runs, training minutes/month, deployments, predictions/month, agency clients), no GPU. `effective_plan` ignores the stored plan unless `PYCARET_LEGACY_PLANS=true`, so no data migration is needed and it is reversible. Self-hosted stays unlimited. New 402/429 codes with en+es strings. Checkout/portal return 404 when legacy is off. | 50c07532 | test_evaluation_limits (new), test_billing, test_account_limits, test_challengers, test_open_signup, test_billing_onvo, test_error_codes |
| Plan UI removal, limit notice | Usage & limits page with meters and a license card, PlanLimitNotice gets "Buy a license" (sales@mlflow.es), plan picker/checkout/OnvoPayDialog removed | 3ccc0925 | UsagePlan, PlanLimitNotice, settings.i18n, WorkspaceSettings, resolve tests |
| GTM-1 site/app copy | home-copy en+es, Hero, Pricing (adds evaluation and support cards), FAQ, apps/site/AGENTS.md rule corrected, docs en+es (workspaces, settings, errors, FAQ, sign-in, security, configuration), new page resources/evaluation-and-license | b58ed3b7 | site build in ci1 |
| GTM-7 demo behind shared IPs | `PYCARET_DEMO_MAX_PER_IP` (default 10) slots per IP, window 1 day, TTL 72 h; no new migration. Per-email verified signup already exists, now advertised. | 50c07532 | test_demo |
| GTM-10 support channel | sales@mlflow.es shown in the license card, notice, Pricing, FAQ, docs | b58ed3b7 | - |

## Owner notes and open questions
- In prod set `PYCARET_EVALUATION_MODE=true` explicitly if payment keys are removed, because `billing_enabled` otherwise follows provider keys.
- Not done: a dedicated /license page (links point to the site `/#pricing`); the webhook/billing code stays for `PYCARET_LEGACY_PLANS`.
- LLM spend still uses the existing `llm_ep_free_*` limits.
- Open: maintenance/support fee terms and wording "reply within one business day" need owner confirmation. License sales are gated on the clean-room rewrite (owner GO 2026-11-22).
- Not verified: everything (pytest, vitest, tsc, site build); see license-py1 and license-ci1 logs.

## Round 2 (controller feedback)
- license-py1: all files passed except test_account_limits::test_prediction_log_bytes_per_day. The test was already stale at base bb5097d5 (passed a workspace id string where `_log_sample` takes a Deployment). Fixed with a stub deployment.
- license-ci1: one web failure, Clients.test "Team upsell"; updated to the new unavailable notice text.
- Fix commit is the latest on the branch. Submitted license-py2 (test_account_limits) and license-ci2 (ALL), awaiting controller.

## Round 3 (controller: agency must be usable on evaluation)
- Backend: `agency_allowed` is always True and `require_agency` is a no-op (no plan check on agency routes, projects client assignment, public client links, white-label branding). Code `agency_requires_team` removed with its en+es strings. Only the `max_agency_clients` cap remains (409 `client_limit_reached`).
- Web: Clients page no longer has an unavailable/upsell branch; Add client always shows. The save error uses PlanLimitNotice, and `planLimitFromError` now also recognizes client/deployment/prediction/training-minute limit codes (409/429), so the cap shows the limit notice with Buy a license. Test rewritten accordingly.
- test_agency: removed the plan fixture and the plan-gating tests; new test_agency_is_not_plan_gated (free/pro/team stored plans all work).
- Wording grep: replaced remaining "your plan" texts (errors, deploy, llm, es) and the payments_open_soon message. No upgrade/upsell/Team/Pro gating text remains outside legacy backend code paths and help text.
- Submitted license-py3 and license-ci3 (ALL), awaiting controller. Commit 49252a72.

## Round 4
- license-ci3: tsc/eslint clean; one vitest failure, ImageSource.test still expected "your plan allows". Updated to "the evaluation allows"; grep of *.test.ts(x) finds no other plan-wording assertions. Submitted license-ci4 (ALL), awaiting controller.
