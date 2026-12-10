# Task DECISION report (branch feat/studio-v2-decision, final commit ff1e99af)

Built (design: design-decision.md): decision optimizer on top of the existing Impact calculator.
- Impact tab: new inputs (value of a correct pass, capacity), Decision card (expected profit vs do-nothing / act-on-everyone, what-if slider over every priced rule, plain-words confusion, chart by cut-off or by top %, capacity line, "use this cut-off" save). Multiclass/regression/forecast: "for yes/no models for now".
- API: GET/PUT/DELETE /runs/{r}/trials/{t}/decision (holdout only, server recomputed, rate limited), PUT /deployments/{id}/decision opt-in; predict adds `decision` yes/no per row + `decision_rule` only when opted in (slug and alias routes). /impact adds `rank` (top-% steps).
- Migration c5d9e2a7b4f1 (trial_decisions, deployments.decision_rule) on head b3e7c1a9d5f2.
- PDF section "Which decision pays off" es/en from stored summary only.
- Deployment overview card with the switch; HelpTips; en+es.

Tests (final commit, VPS): pytest test_decision_math 9, test_decision_api 8, test_impact_api 1, test_model_report 19, test_error_codes 7 = 44 passed. vpsci ALL: tsc 0, eslint 0, vitest 206 files / 1858 tests passed.

Not done / notes: batch file predictions do not add `decision`; capacity uses the same period as "cases" (UI label says per month); demo accounts can save a decision (no external effect, rate limited); no browser visual QA done.
Owner decisions: act cost applies to every contacted case (true and false alarms); deployment opt-in copies the threshold and follows later re-saves, cleared on rollback/delete.
