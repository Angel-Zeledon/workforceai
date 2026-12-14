# featstore2 design note

Base feat/studio-v2-int21 @ 8e3bde602. Migration c9e4a7b2d6f1. No new dependencies.

- Expression grammar: reuse `dataprep/expr.py` (vectorised, deadline, no eval), not the scalar pipedag one.
- Redis store: HASH per (workspace, view, generation); generation pointer in DB; swap then unlink old. Fallbacks: `featstore_redis_unavailable` (409) at configuration, `featstore_redis_unreachable` (503) at read.
- Streams: `FeatureStreamIngest` mirrors `StreamConsumer`; Supervisor claims both tables.
- Warehouse PIT: nested derived tables only (SQL Server guard forbids CTE), ROW_NUMBER latest-row selection, per-dialect quoting and interval math, same-connection check, fallback to local on auto.
- Quarantine: per-suite flag, rows hashed and deduped, capped; clean copy via frame_store.
- Import: GE legacy and 1.x, pandera YAML/JSON; anything needing code is skipped, never run.
- Embedding drift: baseline from reference window or first 2000 logged rows; centroid cosine distance and MMD (Gaussian kernel, fixed bandwidth).
