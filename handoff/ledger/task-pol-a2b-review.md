# Review: POL-A2b (feat/studio-v2-pola2b, items A2-8..A2-19)

Diff read in full (1311 lines). merge-tree vs feat/studio-v2: clean (no conflicts).

### Spec Compliance
- Spec compliant for A2-8, A2-9, A2-10, A2-12..A2-19 as far as the diff shows. A2-11 skipped (already merged, per report).
- Cannot verify from the diff: A2-13 stacking at 375px (visual); that the Spanish "Ya esta en tu espacio" copy renders (test accepts either language).

### Strengths
- Refresh gated by canWrite and invalidates all derived caches; the test checks invalidation on the real keys (['datasets',id,'profile'], ['data-source',id,'profile-explore'] matches DatasetExploreModal:153).
- Abort wiring is clean (signal added as trailing optional arg, no call-site breakage); sample dedupe uses config.sample_name, which the API writes (sample_data.py:206).
- CTA is hidden for read-only, handles 0/1/many projects. All strings en+es, no glyph icons.

### Issues
#### Critical
none
#### Important
1. Test isolation regression risk: running AddDataDialog.test.tsx + DataProfile.test.tsx together in one single-fork worker gave 3 failures in DataProfile.test.tsx ("No task suggested" got stale "Classification"; "multiple elements with role tab" x2). DataProfile.test.tsx alone passes 4/4 on the branch (and on integration), so it is cross-file state leakage or load flakiness, but the branch is what changed the DataProfile render (CreateExperimentCta in header; mock in DataProfile.test.tsx has no projectsApi, so the CTA's query rejects on a missing mock export). Fix: add `projectsApi: { list: () => Promise.resolve([]) }` (and any hook deps) to the DataProfile.test.tsx and DatasetExploreModal.test.tsx endpoint mocks, then re-run the two files together to confirm green.
#### Minor
2. connectionForm.helpers.ts:~149-155: new JSDoc for REQUIRED_KEYS was inserted between the existing "Turn the string form values into the typed config" comment and buildConnectionConfig, leaving the old comment orphaned on REQUIRED_KEYS. Move it back.
3. REQUIRED_KEYS is a client-side guess (e.g. postgres host+database; a DSN/url-only config would be blocked). Acceptable as reported; confirm KIND_SCHEMAS has no alternate-locator fields for those kinds.
4. DataSourcesSection added-banner never dismisses/clears on next add; minor.
5. Datasets.test.tsx mocks omit i18n assertions in es only through regex alternation; fine.
6. CreateExperimentCta defaults to the first project, no memory of the last used; acceptable.

### Verification run
- vitest AddDataDialog + DataProfile (together): 24 pass, 3 fail (see issue 1); DataProfile alone on branch: 4/4 pass; on integration f442aa04: 4/4 pass.
- vitest DataSourcesSection: 6/6 pass.
- typecheck: only Analyses.helpers.test.ts(14,10), pre-existing and fixed on integration.
- lint: 2 errors in src/api/errors.ts (untouched by this branch, pre-existing), warnings only elsewhere; touched files clean.

### Conflict note
NewExperiment.tsx: 6-line change (useSearchParams import + `useState(searchParams.get('dataSource') ?? '')`). Clean merge now; polc1 (fix round, also editing NewExperiment.tsx) may collide on the import line and the dataSourceId useState line. Controller should merge A2b before or after C1 and re-check that line.

### Assessment
**Task quality:** Needs fixes (small)
**Reasoning:** Implementation is sound; the only blocker is the unresolved DataProfile test failures when run alongside AddDataDialog, most plausibly the missing projectsApi mock exposed by the new CTA.

CHANGES
1. Add projectsApi (list) mock to DataProfile.test.tsx and DatasetExploreModal.test.tsx, re-run AddDataDialog + DataProfile + DatasetExploreModal together single-fork and confirm green.
2. (Minor, optional) restore orphaned JSDoc in connectionForm.helpers.ts.
