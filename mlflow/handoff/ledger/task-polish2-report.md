# polish2 report
- Model names: API only returns `name ?? model_id` (raw id), baseline = name "baseline"/model_id "dummy". New `hooks/useModelNames.ts` resolves via `GET /describe/models` (all tasks, cached); baseline -> "Baseline"/"Linea base" (`runs:leaderboard.baselineName`). ProjectRuns shows human name + mono id. `useRunResults.nameOf` (leaderboard) now falls back to catalogue when trial name equals the raw id, and renders baseline localised.
- Status: root cause was `pill-info` (undefined CSS class). New `components/ui/StatusPill.tsx` (`RunStatusPill`, pill-accent for running, sentence casing via first-letter) used by ProjectRuns.
- Deployments empty: nextStep now "Open a project and deploy its best model from a run" (es too), links to workspace page instead of monitoring.
- Not changed: project overview (ProjectDetail) shows no model names in this tree.
- Verified: typecheck clean, eslint clean on touched files, vitest ProjectRuns/RunResults/runs.i18n pass (new test added).
