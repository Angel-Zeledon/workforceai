# onboarding-personas (wave 2) report

Branch `feat/w2-onboarding-personas`, base INT22b a889e593e, merged `feat/studio-v2-int22` again (clean, single Alembic head `86b86dbb1d6b`).

## Built
Server `pycaret_server/onboarding/` (models, steps, packs, service), router `api/onboarding.py`, migration `86b86dbb1d6b`, RBAC overrides and tag rule, OpenAPI tag, `onboarding_*` error codes en+es.
Web: `OnboardingCard` on persona homes, `PageTour` on 10 pages, `EmptyNext` on 9 empty states, `onboarding/personaConfig.ts` (steps, tips, lesson links), `onboarding.json` and `help/onboarding.json` en+es, docs guide `guided-start` en+es.

## Verification
- Python, Docker label `w2-onb-py-1`: 103 passed (new test file, test_error_codes, test_authz_routes, test_quickstart_sample, migration chain).
- Web (tsc, eslint, vitest): pending: integrated web build (owner cancelled node runs). New vitest files are written but never executed; the web code has not been typechecked.

## Matrix rows moved toward REAL (U§9 first-run)
Per-persona first-run question (existing), checklist from real data, sample pack, empty states with next step, tours, learn links: all five personas. Not REAL until the web build passes.

## Weak points
MLE and AE reuse `dsmle`/`foundations` lessons (no dedicated track); some step links hit "coming soon" lessons; DA pivot step links to Explore.
