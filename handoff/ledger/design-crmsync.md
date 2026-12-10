# design-crmsync (WAVE8-CRMSYNC)

Problem. Write-back to HubSpot / Shopify / WooCommerce (`POST /workspaces/{ws}/connections/{id}/push`) takes
ready-made (id, value) pairs. It knows nothing of the deployment: no opt-out list, no yes/no rule, no control
group, no run in the monitoring. A CRM push is the most dangerous list there is (a rep sees the field and calls).

How real businesses do it. Suppression lists are applied before any export to a CRM/ESP; "do not contact"
flags are never overwritten by a score; holdout groups are marked in the CRM (a field or list) so nobody
works them; every sync is a logged job with created/updated/skipped/failed counts and a preview ("dry run").

What we build.
- `POST /deployments/{id}/crm-push`: scores a data source with the deployment through the SAME function as
  scheduled lists (`runner.score_and_shape`): opt-out first (audited as source "crm"), the action rule, the
  stable control group (`action_monitor.control_scope` + `in_control`, scope rules of int20b), then writes.
- Written fields (must start with `mymlflow_`, as before): `mymlflow_score` (rule score, else prediction; not
  written for control rows) and `mymlflow_decision` (`yes` / `no`; `control` for the control group; with no rule
  only control rows get it). All three destinations can hold a marker (HubSpot property, Shopify tag
  `mymlflow_decision:control`, Woo meta), so control people are written WITH the marker, and with no score.
- Opted-out people are never written and are counted; skipped (no id, duplicate id, nothing to write) counted.
- Preview by default (`dry_run=true`): returns counts + 10-row sample, writes nothing, no audit, no run. A real
  push needs `confirm_write` = the `to_write` count of the preview (else 400 `crm_push_confirm_required`; if
  data changed 409 `crm_push_counts_changed`).
- Every real push is a `crm_push_runs` row (counts written/skipped/opted_out/control/failed, errors) and goes
  through `action_monitor.record_run` (source "crm"): run log, drift check, scored ids, so
  `/deployments/{id}/outcomes` measures it by id like any list. Failed ids are not recorded as acted on.
- Warnings: no action rule; control group suggested (churn) but 0 chosen; control used before but 0 now.
- The raw pair push stays (advanced) but now drops opted-out ids and reports `opted_out`.
- `GET /deployments/{id}/crm-pushes`: history.
- Google Sheets/Excel: pull model (formulas ask the API); already covered by opt-out + rule (eupack, actmon).
  Nothing is written by the server there. Action destinations (Slack/webhook) only see the already-filtered table.

Not built. No UI screen (API + docs only). No background queue (synchronous, capped by
`store_connector_push_max_records`, default 200). Opted-out people already in the CRM are not cleared (only
never written again). Clearing stale score on people who later become control is not done.
