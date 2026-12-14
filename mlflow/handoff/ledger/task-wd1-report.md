# Task WD1 report (docs batch D1)

Branch feat/studio-v2-wd1, commit 51df1fff. 11 pages written, status complete, no builds run.
Pages: index, getting-started/{what-is-mlflow,sign-in,tour}, concepts/{workspaces-and-projects,data,pipelines,runs-and-model-candidates,models-and-registry,deployments-and-monitoring,roles-and-permissions}.
Checks: all /docs/ links resolve to existing en files; all lesson slugs and learning.mlflow.es lesson URLs exist; no TODO/BRIEF comments; no PyCaret/GitHub/open source. apps/learn `npm run catalogs` NOT run.

## Code-vs-spec discrepancies
1. Members API (`api/members.py`) types Invite/PatchRole role as Literal["admin","member"], so the other 6 roles (owner, project_admin, ml_engineer, data_scientist, viewer, service_account) get 422 even though the UI selector offers all 8 and VALID_ROLES has them. Documented with a Note on roles page. Needs a fix (new W-FIX).
2. ml_engineer, data_scientist, member have identical permissions in code (documented as such).
3. Spec outline says pipeline steps are "fitted inside each fold". Code (core/experiment.py) fits custom preprocessing on the train split once, then CV runs on the transformed train rows. Documented as "fitted on training rows only, never on test rows".
4. Dataset "versions" store schema, row count, size and 20 sample rows, not a data copy (snapshot_uri not materialised). Documented that way.
5. Deployment detail tabs are Overview, Test (single + batch), Monitor (drift, alerts, retraining), Versions; locale has extra unused tab labels.
6. App has no UI to delete a workspace or project (API only); docs say so.
7. Signup min password is 10 chars (UI also 72 bytes max); first-run setup says min 8. Docs mention 10/72 only.
8. Registry deploy dialog "(V2)" labels noted in a Note (W-FIX2). Pipeline dialog CSV-only noted (W-FIX1).
9. `WorkspaceDetail` etc: project-level Models page filters by project ("Show all projects"); Data and Deployments not verified as project-filtered, so docs only claim it for Models.

## Not verified / softened
- Project delete/permissions screens and exact plan limit numbers (none stated).
- "Hosted" vs self-hosted wording kept generic.
- Screenshots: placeholders tour-overview.png, data-profile-quality.png need D-SHOTS.
