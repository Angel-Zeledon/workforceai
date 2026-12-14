## Task 34: Pipeline assistant (LLM, advisory)

**Do:** "Suggest a pipeline" button on the Transforms step: through the
existing `LLMRouter`, send the dataset profile (no raw rows) and get a
suggested steps + algorithms config, persisted as an `LLMConsultation` with
`suggested_config_json`, `reasoning_summary`, `risk_flags`; shown as a diff
the user accepts or rejects; hidden when no LLM provider is configured.
Never executes anything by itself. Tests with a fake provider.
**Depends on:** Tasks 5, 15.

