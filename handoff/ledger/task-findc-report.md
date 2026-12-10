# FINDINGS-C report
Items 1 and 2 done; item 3 (RecipeRail add-step) dropped per coordinator.
1. Engine recommend_steps now adds reason_code (== rule) + reason_params (additive; English `reasoning` kept). Web: recommendationText.ts localises reason and shows a human rule label (runs.json en+es: recommendations.reason/rule/item). Parity test in packages/engine/tests/test_recommender.py checks every emitted code has en+es reason and rule strings. Only the Recommendations panel used these strings; data profile suggestions / wizard already use suggestionReasonText. AI assistant cards show LLM free text (not localised).
2. Held-out target chip: span margin ml-1 -> mx-1.
Verified: vitest (RecommendationsPanel, recommendationText) 17 pass; pytest test_recommender 36 pass; ruff, tsc, eslint clean.
Not verified: API test file test_recommendations_api.py not run (response is plain dicts, additive).
