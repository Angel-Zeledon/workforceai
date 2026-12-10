# Design: decision optimizer (market research item 3)

What: turn a yes/no model into money. Extends the existing Impact tab and calculator (`GET /runs/{r}/trials/{t}/impact`, `impactMath.ts`); nothing duplicated.

Inputs (Impact tab, saved per user+pipeline in my-state as before): cases per period, currency (USD/EUR/GBP/MXN/COP/ARS/CLP/PEN/BRL), value of a catch (TP), cost of acting (FP, and TP), cost of a miss (FN), NEW value of a correct pass (TN), success rate, NEW capacity (most cases acted on per period; same period as "cases").
Formula (identical in `runs/decision.py` and `impactMath.ts`): net = N p tpr (sV-C) - N (1-p) fpr C - N p (1-tpr) M + N (1-p)(1-fpr) T.

Data: only the holdout (same split as the engine, sampled to 50k rows) scored by the saved model; never training rows. `/impact` now also returns `rank` (top 1%..100% steps with exact tp/fp at their threshold). Candidates = 0.01 grid + rank steps; best = max net among those with contacts <= capacity (tie: lower threshold); capacity too small for any candidate: "nobody" (threshold 1.01).

API (editor writes, viewer reads, rate limited 30/10 min, coded errors en+es):
- GET/PUT/DELETE `/runs/{r}/trials/{t}/decision` : PUT {currency, values{cases,value,act_cost,miss_cost,tn_value,success_pct,capacity}, threshold?}. The server rescoring the holdout computes the exact summary at the chosen threshold (omitted threshold = recommended) and stores it in `trial_decisions` (unique per trial). Non yes/no: 422 `decision_needs_yes_no_model`.
- PUT `/deployments/{id}/decision` {enabled}: opt-in per deployment; copies {trial_id, positive_class, threshold} to `deployments.decision_rule`. 409 `decision_not_saved_for_model` if the model has none. Rollback clears it; re-saving a model's decision moves opted-in deployments; deleting it turns them off.
- Predict (slug and alias routes): only when opted in, each row gets `decision` yes/no (probability of the positive class >= threshold) and the body `decision_rule`. Public (stranger) callers get `decision` but not the rule. Off = response byte-identical. Batch file predictions unchanged (not covered).
- PDF report: section "Which decision pays off" (es/en) from the stored summary only; absent when nothing saved.
Migration c5d9e2a7b4f1 (on b3e7c1a9d5f2): table trial_decisions + deployments.decision_rule JSON; reversible, batch ops for SQLite.

UI: Impact tab Decision card (expected profit, vs nothing / vs everyone, what-if slider over every priced rule, plain-words confusion, chart by cut-off or by top %, capacity line, "use this cut-off" save) ; deployment overview card with the switch. Multiclass, regression, forecast: "for yes/no models for now". HelpTips on every new term, es+en.

Limits / open: capacity shares the "per month" label of cases (user can enter weekly numbers; help says so); demo accounts may save (rate limited, no external effect); batch predictions have no decision.
