# INT15 report: merge whatif + sheets onto production main (a9f11d74)

Branch feat/studio-v2-int15.
- 694bceea Merge feat/studio-v2-whatif
- 94b014a8 Merge feat/studio-v2-sheets

## Migrations
Neither branch adds a migration. Single alembic head stays c5f1a8d3e7b2 (checked by script).

## Conflicts and resolutions
whatif: locale JSONs merged by key (8 files). DeploymentDetail.tsx: tabs whatif + schedule + challengers all kept. TrialDetail.tsx: FairnessPanel + WhatIfPanel imports both kept. app.py: decision.router + whatif.router.
sheets: locale JSONs by key (6), site nav.ts (both docs pages). DeploymentDetail.tsx tab order: overview, test, sheets, whatif, schedule, monitor, challengers, versions. app.py: challengers_api.router + integrations.router, whatif import + integrations import.
deployments.py predict: kept the challenger-served path; Sheets' dropped-columns are merged into `ignored` for both champion and challenger; response has column_mapping + `_answering_model` (champion/challenger role) + decision_rule.

## Middleware order (add_middleware: later = outer)
Audit < RequestHygiene < IngestBodyLimit < PredictBodyLimit < UploadGate < RateLimitHeaders < ContactCors < PredictCors < AcademyCors.
UploadGate stays directly after the ingest cap as on main (outside audit and routes, so credentials/Content-Length are checked before any body is read). PredictBodyLimit sits where its branch intended, inside the predict CORS layer so a 413 is readable by browsers. Their paths are disjoint (uploads vs predict), so their relative order does not change behaviour; UploadGate is outermost of the pair to keep its "early" role.

## Verification (VPS, committed HEAD 94b014a8)
pytest: whatif_engine 35, whatif_api 8, sheets_integration 39, deployment_endpoint 9, security_deploy_authz 25, upload_gate 20, challengers 18, fairness 16, public_api 704, error_codes 7, migration_text_revisions 4 = 885 passed, 0 failed.
vpsci ALL: tsc 0, eslint 0, vitest 220 files, 2041 passed, 2 skipped.
No integration fixes were needed beyond the conflict resolutions.
