# Task WL1 report (lessons L1)

Branch feat/studio-v2-wl1, worktree .worktrees/sv2-wl1, commit 5cce473a.

## Pages done (8 lessons, status complete, ~1,000-1,200 words each, 3 quiz questions each)
craft/what-is-machine-learning, craft/problem-framing, craft/ml-workflow, craft/working-with-stakeholders, craft/baselines, data/data-types, data/exploratory-data-analysis, data/missing-values.

## New diagrams (apps/learn/components/diagrams)
RulesVsLearned, ProblemFramingChain, WorkflowLoop, CostMatrix, BaselineBars, DataTypeCards, AnscombeQuartet, MissingnessPatterns. All take label props with English defaults.

## Verification
- No build run (no node_modules in the worktree, per brief). Not run: `npm run build`, `typecheck`, `catalogs`. The controller should run them at integration; the diagrams are untested TSX.
- Python self-check: frontmatter docs/prerequisites resolve to existing stubs, all internal lesson links exist, all diagram tags exist, H2 order correct, 3 quiz items each, no forbidden words, no stray braces/angle brackets in prose.
- Worked-example arithmetic computed with numpy (apartment fit 24 + 2.5x, mean-baseline MSE 26.22 / R2 0.657, Anscombe stats, cyclic distance 0.518, income means 52.9 and 35.7); other numbers hand-checked and labelled illustrative.

## Code facts used / discrepancies
- Baseline row: only for compare runs of classification (most_frequent) and regression (mean); never ranked, cannot be exported, deployed, promoted or blend/stack source (dispatch.py, runs.py, TrialsCard). The stub brief said "baseline row on the leaderboard"; in the UI it is a Baseline pill in the Trials card on the run's Leaderboard tab.
- Model card (Runs > run > overflow) needs a promoted pipeline; page offers Promote run otherwise.
- Data profile: tabs Overview, Columns, Correlations, Missing, Quality, Sample; types numeric/categorical/datetime/boolean/text (no ordinal type; spec stub for data-types mentions ordinal, handled in prose).
- New pipeline dialog lists CSV sources only (documented as limitation). The spec's titanic/juice sample references were not used (not verified in code).
- Quiz correct answers are index 1 in most questions; translators or a later pass may want to vary positions.
- CRLF warnings on some files (Windows); git normalises.

## Skipped
Nothing. Spanish files, nav, components untouched.
