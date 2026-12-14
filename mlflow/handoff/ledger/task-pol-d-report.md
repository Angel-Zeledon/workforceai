# POL-D report (registry, approvals, lineage)

Branch feat/studio-v2-pold. Commits: 11b881c4 (api), then the web commit (see git log).

| Item | Status |
|---|---|
| D1 lineage cycle freeze | Fixed: level capped at nodes.size; unit tests for pure cycle, cycle off a source, self-loop |
| D2 lineage | Partly: kinds/relations localized (lineage.kinds.*, lineage.relations.*), error state + retry, nodes role=button/tabIndex/Enter+Space. Not done: server-side name resolution (still shows id prefix) |
| D3 action error UI | Fixed: role=alert line above versions (setStatus/rollback/requestPromotion/executeApproval) |
| D4 approvals badge stale | Fixed: invalidates ['approvals', wsId]; Approvals panel also invalidates registered-models |
| D5 rollback confirm | Fixed (OverflowMenu confirm) |
| D6 post-deploy | Fixed: navigates to /deployments/:id, invalidates ['deployments'] |
| D7 model/versions errors | Fixed: error + Retry for both |
| D8 registry list | Fixed: list error+Retry, create error shown, current version shows "v3" (server now returns additive current_version). promoted_by UUID removed from rows (no name lookup available) |
| D9 approvals | Fixed: onError alert, list error+Retry, confirm dialogs for Reject/Execute, localized action/target kind (fallback raw), signer UUID replaced by "Signer N". Fixed es mojibake in commentAria |
| D10 delete model | Fixed: overflow item (writers), typed-name dialog, blocked with reason when production version or deployments exist. Server: new 409 code registered_model_has_deployments (params: count), was an opaque 500 via RESTRICT FK |
| D11 | Auth-mode labels translated in es; terminology left to PKG-N |

New error code: registered_model_has_deployments (en+es in errors.json).
Tests: services/api/tests/test_registry_delete.py (3 pass, ruff ok); web Lineage.test.tsx, RegistryGovernance.test.tsx (8), automation.i18n/models.i18n/i18n pass; typecheck clean; eslint clean.
Not run/pre-existing: App.routing.test.tsx has 4 failures (brand "Mlflow" casing, admin redirect) unrelated to these files. No release-notes entry added (docs/revamp is append-only; left to controller).
