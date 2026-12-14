# Task 14 report - Recommendations in the Studio, restyled

Path: manual port, branch feat/recommendations-in-studio left unmerged. It is web-only (no server code, no Alembic migration; the recommendations route already exists on base), and its PipelineStudio.tsx diverges completely from the new stepper/viewport layout, so a merge would be all conflicts. Ported: API client + types + contract test (applied as a patch), RecommendationsPanel + its tests (restyled), accept/edit handlers in PipelineStudio (save mutation now takes `{steps}`).

Placement: collapsible Card (aria-expanded header button, lucide chevron/Lightbulb, InfoTooltip, scrollable max-h-64 body) at the top of the canvas column; hidden while the Algorithms step or TrainingOverlay is showing. Accept/Edit columns/Dismiss are Buttons (keyboard accessible, lucide Check/Columns3/X); errors via errorMessage(); dark mode via ink/accent tokens; reasoning rendered verbatim.

Tests: typecheck clean, eslint clean; vitest 50 passed over RecommendationsPanel, endpoints.recommendations, PipelineStudio* (new: accept/edit/dismiss/collapse in the Studio, Algorithms step still opens when recommendations fail).

Release-notes text: ADDED - Pipeline Studio shows deterministic step recommendations (with the engine's reasoning) in a collapsible card; accept, edit columns or dismiss each one.

Concerns: engine reasoning strings are Spanish next to English chrome (rendered verbatim by design). No visual 375px browser check was done. apps/web/node_modules in this worktree is a junction to studio-v2's.

## Fix round 1
1. Engine reasoning strings translated to English at the source (recommender.py); test_recommender.py and the web fixtures updated. No server test asserted the text.
2. No duplicate steps: Accept is ignored (Edit columns only selects) when the step id is already in `steps`; the panel takes `appliedStepIds` and shows applied recommendations as "Added" with actions removed. New tests: Accept twice (Studio), Added state (panel).
3. Minors: fixed #4 (useId for the body id). #3 already covered by the default mock added in round 0 (remaining stderr noise is pre-existing models/metrics). Skipped #5 (dismiss state not persisted; matches the old branch, noted for release notes).
Tests: engine test_recommender 34 passed; server test_recommendations_api 12 passed; web 48 passed; typecheck, eslint, ruff clean.
