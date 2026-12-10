# Task 14 review

### Spec Compliance
- Spec compliant with one gap: manual port is faithful to feat/recommendations-in-studio (23dc7ff8). Checked `git diff d2517852 23dc7ff8 -- apps/web`: API client/types/contract test identical in size; accept = append engine step unchanged + `save.mutate({steps: next})` (same tick, saved via the existing save flow, `dirty` is derived from steps vs spec.data so Save/ensureSaved stay correct); Edit columns = append unsaved + select block (opens config drawer, dirty=true); Dismiss = local-only, keyed by `rule` (identical to old branch, not persisted); Show dismissed present. Nothing functional lost.
- Panel placement: top of canvas column inside the `else` branch, so hidden for Algorithms step and TrainingOverlay; coexists with catalog and the config drawer (xl 3rd column). aria-expanded + aria-controls on the header button, real Buttons (keyboard), errorMessage() used, dark: variants on all surfaces, max-h-64 scroll, target pill `hidden sm:inline-flex`, action row flex-wrap (375px OK by classes; no browser check was done).
- Cannot verify: visual 375px / dark rendering (no browser run).

### Strengths
Clean port, small Studio diff, mutation signature change applied at all 3 call sites; tests cover accept/edit/dismiss/collapse and "Algorithms still opens when recommendations fail". Focused run: RecommendationsPanel + PipelineStudio tests 34/34 pass.

### Issues
#### Critical
None.

#### Important
1. UI copy not English: engine reasoning strings are Spanish and rendered verbatim (`packages/engine/pycaret/steps/recommender.py` lines ~101-105, 121-125 and every other `reasoning = (...)` in that file, e.g. "es constante (1 solo valor unico) ... se recomienda eliminarla(s)"; rendered at `apps/web/src/components/RecommendationsPanel.tsx` `data-testid="recommendation-reason"`). Fix: translate the engine strings to English (also update `packages/engine/tests/test_recommender.py` and any server test asserting them, plus Spanish fixtures in RecommendationsPanel/PipelineStudio tests if they assert text). Alternative if the engine strings must stay: server-side English message per `rule` code in `services/api/pycaret_server/api/recommendations.py` (add `message_en` to the schema in `schemas.py`) and render that. Engine translation is simpler.
2. Accepting / Edit-columns can be repeated on the same recommendation, appending the same step (same `step.id`) twice: `PipelineStudio.tsx` handleAcceptRecommendation/handleEditRecommendationColumns (~lines 208-221) and `RecommendationsPanel.tsx` visible list (accepted recs are never hidden; the engine regenerates ids only on refetch, staleTime 5 min). Result: duplicate step ids in steps_json (React key collisions, selection/duplicate/remove acting on both) and a duplicated transformation. Inherited from the old branch but still a real defect. Fix: in the handlers no-op (or just select) when `steps.some(s => s.id === step.id)`, and/or have the panel take `appliedStepIds` and hide/mark accepted recs ("Added"); add a test clicking Accept twice.

#### Minor
3. `PipelineStudio.test.tsx`: older Studio tests do not mock `dataSourcesApi.recommendations`, producing stderr noise "Query data cannot be undefined ... ['data-sources','src-1','recommendations','target']" (alongside pre-existing models/metrics noise). Default the mock to `{recommendations: []}` in the shared setup.
4. `RecommendationsPanel.tsx` uses a fixed `id="recommendations-body"`; fine for one instance, but use `useId()` to be safe. Body uses `hidden` attribute (fine) but the `data-testid` div and id live on the same element as the collapsed content (OK).
5. Dismiss state is lost on remount/navigation (save navigates to the new spec id, which remounts `AlgorithmsStep` via key but not the panel; still, a page reload restores dismissed recs). Matches the old branch; note for the release notes.

### Assessment
**Spec compliance:** Spec compliant (no functional loss vs the old branch).
**Task quality:** Needs fixes
**Reasoning:** Port is faithful and well integrated, but Spanish user-facing copy (owner rule) and repeatable accept creating duplicate step ids need fixing before it can be trusted.
