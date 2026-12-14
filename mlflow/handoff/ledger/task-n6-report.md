# N6 report - Trial header diet

Status: DONE (branch feat/studio-v2-n6, worktree sv2-n6)

Changes
- TrialDetail.tsx header -> PageHeader v2: title, status pills, meta (model id). Primary: Promote (or Deploy, which opens the Deploy tab, once promoted); secondary: Compare, Improve menu (Tune, Ensemble); overflow: Download pipeline, Export model card, Event log, then Withdraw (destructive, confirm). Viewers (no canEdit) get no primary, no Improve, no Withdraw; only Compare + read-only overflow.
- Hand-rolled Lineage breadcrumb and BackButton removed (registry trail).
- Sections are URL tabs via useUrlTab (?tab=); new "Model card" tab renders ModelCardPanel.
- ModelCard.tsx: body extracted as exported ModelCardPanel; standalone ModelCard page kept (old URL) with PageHeader v2, no BackButton/breadcrumb.
- i18n en+es: trialDetail.improve, trialDetail.deploy, trialDetail.tabs.modelCard.
- Tests: tuneHistory tests now await the lazily loaded Plotly chart (flaky dark-theme test fixed); TrialDetail.i18n panel() helper uses role=tabpanel.

Tests: TrialDetail.i18n, TrialDetail.tuneHistory, ModelCard (17 pass, single worker). typecheck clean; eslint clean on touched files. Full `npm run lint` / `npm run build` NOT run (memory).

Outside file set: i18n runs.json (en, es), TrialDetail.i18n.test.tsx.
Notes: ModelCardPanel is run-scoped (plots for the run's promoted pipeline), not per-trial. studio-v2 node_modules is partial; my junction points at sv2-n0's (not committed).
