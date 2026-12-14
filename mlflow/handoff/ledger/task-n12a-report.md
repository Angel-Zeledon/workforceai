# N12 batch A report (data pages header sweep)

Branch feat/studio-v2-n12a (base 96127357).

Changed (apps/web/src/pages):
- AllDatasets.tsx: removed hand-rolled breadcrumb + workspace query; subtitle -> meta.
- Datasets.tsx: removed BackButton; Refresh is the single `primary`; subtitle -> meta.
- DataProfile.tsx: removed BackButton + trail + workspace query; PageHeader v2 (title, description as meta); the six EDA tabs are URL tabs (`useUrlTab`, `?tab=`), counts as badges; the dataset query key is now `['data-source', id]` so it shares cache with the nav entity fetch.
- Tests: DataProfile.test.tsx, data.i18n.test.tsx (radio -> tab roles; dataset name now also appears in the breadcrumb).
Registry entries (workspace.data / dataset / datasetProfile) were already correct; no changes.
Datasets.tsx has no tabs (version list), so none added. Unused i18n keys (breadcrumbWorkspaces, tabWithCount) left in place.
Tests run: data.i18n.test.tsx + DataProfile.test.tsx, 18/18 pass. tsc clean. Lint/build: see final message.
Outside file set: none. BackButton.tsx untouched.
