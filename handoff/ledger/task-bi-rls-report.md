# task-bi-rls report (wave BI) - PAUSED by coordinator, 2026-12-13

Status: design only plus scaffolding. NOT RUN: no tests, no rig processes were started (nothing to kill).
- Done: design-bi-rls.md; ORM models RlsPolicy / MemberAttribute / EmbedToken; migration c4e8a2d6f0b7 (down_revision a8c2e4f6b1d3); PlanLimits max_rls_policies / max_embed_tokens (+evaluation defaults 10/25, billing read model, types.ts); settings rls_* / embed_*; usage-label i18n en+es for the two caps.
- NOT done: bi_security.py seam, executor row_security, drill.py, rls/embed routes, ask_data + shares wiring, usage items in billing.py (removed: they imported the missing module), errors en+es, web UI, tests, docs, release notes.
- Note: types.ts / UsagePlan.tsx already list usage keys rls_policies and embed_tokens; the API does not emit them yet.
