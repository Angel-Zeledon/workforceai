# w2 bi-depth report

Branch feat/w2-bi-depth (int22 merged, web slices A/B/C merged). Contract: design-bi-depth.md. Alembic 08e28c20ab25 off 18ee2bef8677.

Matrix rows moved to REAL (DA): 7 (pivot/semantic panel sources), 8, 9, 10 (dashboards/pivot consume semantic; ask bridge), 13 (PNG/PDF), 15 (funnel/retention panels), 21 (Google Sheets), 22 (per-dashboard), 23, 24 (dashboard mobile layout), 25, 28.
Still not REAL: DA-22 per-pivot calculated column (not built; pivot `ratio` measure covers part); Sheets has no user-consent OAuth; stale badge not on dataset list (API lacks the time).

Tests: python run w2-bi-depth-1 failed on a test bug (fixed); w2-bi-depth-2 (dashboards depth, connect, authz, error codes, refresh, semantic, comments, sdk, mcp) and web run w2-bi-depth-web-1 queued behind the campaign >30 min: PENDING IN PROD. Slice runs w2bd-a-1, w2bd-c-1 queued; w2bd-b-1 had 3 vitest failures (Explore drill test, two SemanticModels duplicate-text queries) being fixed by its agent. Site docs checks not run.
