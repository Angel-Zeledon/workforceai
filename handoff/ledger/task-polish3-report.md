# POLISH3 report (branch feat/studio-v2-polish3, commit 8f692c39)

1. KPI cards: done. formatMetricCompact (runResults.helpers): table rule, >=1e6 compact with exact value in title; card value uses clamp font and wraps. Test in runResults.helpers.test.ts.
2. Results table: done. Below 2xl only the first 3 metrics show; the rest (time, size, status) sit behind a "Show all columns" toggle; no hidden-under-sticky content. Test in RunResults.test.tsx.
3. Pipeline diagram: done. API names remainder columns from feature_names_in_ and flags the remainder branch; UI shows "Quitar columnas" / "Las demás columnas, sin cambios"; class name in tooltip/detail. Tests: test_pipeline_tree_names.py, studio.i18n.test.tsx. Run-snapshot fallback not added (positions stay if names unknown).
4. Template language: done. ?lang or Accept-Language picks name and description; English default. Test in test_polf_automation.py.
5. Cookie notice: done. Bottom bar with spacer at all widths, starts right of the sidebar on desktop; dismissed once via localStorage. Test in AuthPages.test.tsx. Not visually checked in a real browser.

Totals: vitest ALL 194 files, 1759 tests passed (tsc 0, eslint 0). pytest: test_polf_automation 6, test_pipeline_tree_names 2, test_use_case_cases 60 passed 3 skipped, test_error_codes 7.
