# Task tl2: Spanish translation of batch L2 lessons

Status: done. Commit bcb262e7 on branch feat/studio-v2-tl2 (worktree sv2-tl2). Not pushed or merged.

Pages (8): data/outliers, data/data-leakage, data/train-test-split, data/imbalanced-data, features/scaling, features/encoding, features/imputation, features/transformations.

Files: apps/learn/content/lessons/es/{data,features}/*.mdx, each with sourceHash stamped via `node scripts/i18n.mjs stamp`.

Notes:
- Frontmatter translated per guide section 9; quiz answer indices kept identical to English.
- Diagram label props passed in Spanish for every diagram used (English defaults would otherwise show).
- Links remain root-relative; UI labels follow apps/web es locale.
- Site not built (per brief). Build/catalogs check left to integration.
