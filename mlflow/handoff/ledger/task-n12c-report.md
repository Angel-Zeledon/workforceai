# N12c report (branch feat/studio-v2-n12c, worktree .worktrees/sv2-n12c)

Commits: 7f8687b4 (migration), 2e70051c (merge feat/studio-v2), a432a676 (displayExperimentName).

Changed (apps/web/src): pages/ExperimentDetail.tsx (BackButton + hand-rolled crumbs removed, subtitle -> meta, ws/project queries dropped, displayExperimentName for title and new-run dialog), pages/NewExperiment.tsx (hero header replaced by PageHeader v2, titled "Quick train wizard"; "Ask AI" is a secondary action; ws/project queries and SparkIcon removed), pages/Analyses.tsx, pages/UseCaseTemplates.tsx, pages/Workspaces.tsx (subtitle/actions -> meta/primary), Notebooks already v2 (no change), i18n en/es experiments.json (newExperiment.title -> "Quick train wizard" / "Asistente de entrenamiento rapido"), tests experiments.i18n and workspaces.i18n (new title, allow breadcrumb API names).
UseCaseTemplates shows no experiment/pipeline names, so displayExperimentName not needed there.

BackButton: after merging feat/studio-v2, no non-test source imports it. Only components/BackButton.tsx remains, plus ~11 *.i18n.test.tsx files that vi.mock it and sharedUi.i18n.test.tsx which renders it. I left the component in place; controller can delete it and clean those mocks.

Tests: vitest (forks, no-file-parallelism) on experiments.i18n, workspaces.i18n, NewExperiment, UseCaseTemplates, tabs, pageHeaders: pass, except pageHeaders "QueueAdmin" heading (QueueAdmin not touched by me; likely unrelated/pre-existing). tsc clean, eslint clean (pre-merge); tsc clean post-merge. Build: see final message.
