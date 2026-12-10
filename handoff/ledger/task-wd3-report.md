# Task WD3 report (docs batch D3)

Branch `feat/studio-v2-wd3` (worktree `.worktrees/sv2-wd3`). All 11 pages written, `status: complete`, WRITER BRIEF and TODO removed. No build run (per brief); there is no content-check script in apps/site, so I self-checked frontmatter, internal `/docs/...` links (all resolve to existing en MDX files), MDX-unsafe characters and forbidden words.

## Pages (words approx.)
- guides/deployments/deploy-and-test (1550), guides/deployments/batch-predictions (1140)
- guides/settings/workspace-settings (980), guides/settings/integrations-and-automation (1140)
- guides/account (760)
- monitoring/drift-and-alerts (1440), monitoring/retraining (1110), monitoring/external-models (1140)
- security/overview (1230), resources/faq (960), resources/glossary (1100)

## Discrepancies and findings (code wins)
1. **Brand leakage that cannot be avoided in code samples**: the monitor SDK package is `pycaret_monitor`, env vars `PYCARET_MONITOR_URL/KEY`, ingestion header `X-PyCaret-Monitor-Key`. `monitoring/external-models` shows them verbatim (the app itself displays them) and says "monitor SDK" in prose. Needs a product decision/rename (W-FIX3 family). Webhook headers are also `X-PyCaret-*`; I did not name them (page links to D6 `api/webhooks`).
2. Registry deploy dialog still labels modes "api-key - (V2)" / "public - (V2)" (W-FIX2); documented with a Note. Server accepts all three. "api-key" mode behaves like workspace mode plus a key-workspace-binding check; "public" still requires a signed-in user (non-members are rate limited and not logged).
3. Deployment detail tabs are Overview, Test (single + Batch predict), Monitor, Versions (locale file still holds legacy tab keys batch/predictions/drift/retraining).
4. **Model library "Enabled" toggles are display only** (UI notice; engine ignores them). Documented as a Warning.
5. **Schedules form, kind "Retrain"** hardcodes spec `{plan: compare, sklearn_dataset: iris}` in `Schedules.tsx` (looks like a bug/placeholder). Docs describe it as "default comparison plan" and point to guarded retraining on the deployment Monitor tab. Suggest a W-FIX.
6. Drift: the reports list uses fixed severity bands (drifted >0.1, medium >=1 feature over 0.25, high >=3) while alerts use the configurable PSI threshold (default 0.2); both documented. Drift score labels none/mild/moderate/severe (0.1/0.25/0.4).
7. Guarded retraining promotes only on strict improvement (even with margin 0) and needs a Pipeline Studio recipe on the deployed model; documented. Retrain decisions fire the `retrain.decision` webhook for promoted/kept/failed.
8. Account notifications defaults: only "Run failed" is on by default (not stated in the page; drift email goes to the deployment creator only). Page states drift email is opt-in; "Run failed" default-on could be added.
9. Security page: no dedicated security contact exists in the repo. "Reporting a vulnerability" uses sales@mlflow.es with subject "Security report" as a placeholder; owner should supply a real address.
10. Plan limits: defaults in config are placeholders overridable by operators, so the page does not quote numbers.
11. Public sign-up default off confirmed; password min 10 / max 72 chars.
12. SDK usage in deploy page: `client.deployments.predict(slug, rows)` and `result.values`; batch via `client.deployments.batch_predict/wait_batch/download_batch`.

## Skipped
- Screenshots not captured (placeholders reference `/docs/img/...` names: deploy-and-test-dialog, batch-predictions-panel, drift-and-alerts-monitor, external-models-register).
- No Spanish touched; no nav/component edits.
