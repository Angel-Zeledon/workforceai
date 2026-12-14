# N12 batch B (pipelines) report

Branch feat/studio-v2-n12b, commit 052e26be.

Changed (all inside file set + studio i18n + its tests):
- pages/PipelineStudioList.tsx: removed BackButton/hand-rolled trail and the now-unused workspace/project queries; PageHeader v2 with primary "New" menu (New pipeline -> create dialog; Quick train wizard -> /experiments/new); names via displayExperimentName.
- pages/PipelineStudio.tsx: removed BackButton/trail; primary Execute, secondary Save + Validate, overflow Comments; version select + unsaved pill moved to `meta`; title via displayExperimentName.
- i18n en/es studio.json: list.title "Pipelines", new list.new, list.quickTrain.
- Tests: PipelineStudioList.test (New menu flow, new wizard-link test), studio.i18n.test (Spanish menu).
- components/BackButton.tsx untouched.

Verification: vitest PipelineStudio/PipelineStudioList/studio.i18n 56/56 pass; typecheck clean; lint: only 2 pre-existing no-redeclare errors in a types file (not mine) + warnings; build see final message.

Notes: displayExperimentName already existed in nav/routes.ts (reused). Other `pipeline-studio:` display sites (ProjectRuns, RunResults, UseCaseTemplates) belong to other packages. The Comments tooltip hint (editor.commentsHint) is dropped since menu hints render inline.
