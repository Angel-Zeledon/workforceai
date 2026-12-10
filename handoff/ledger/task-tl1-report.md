# task tl1: L1 lessons to Spanish

Status: done. Branch feat/studio-v2-tl1, worktree C:/Users/Jahir/Documents/mymlflow/pycaret/.worktrees/sv2-tl1.
Commit: 1a8d7ba0
Pages: 8 (apps/learn/content/lessons/es/craft/{what-is-machine-learning,problem-framing,ml-workflow,working-with-stakeholders,baselines}.mdx, es/data/{data-types,exploratory-data-analysis,missing-values}.mdx)

Notes:
- Stamped with node scripts/i18n.mjs stamp. i18n status: 10 up to date, 56 missing (other lessons, not in scope).
- Structure (h2 count, figures, math expressions) matches English for every page.
- Diagram English labels are passed as props from the MDX (existing label-prop mechanism; components keep English defaults). Props: RulesVsLearned, ProblemFramingChain, WorkflowLoop, CostMatrix, BaselineBars, DataTypeCards, AnscombeQuartet, MissingnessPatterns.
- UI labels taken from apps/web/src/i18n/locales/es (e.g. Leaderboard -> Ranking, Missing -> Faltantes, Model card -> Ficha del modelo). Use-case template names (Churn prediction, etc.) are not in the locale; translated by hand.
- Internal links kept root-relative and unchanged, per the guide.
- Not built or visually checked (per brief). ProblemFramingChain/DataTypeCards text is longer in Spanish, so wrapping may need a visual check.
