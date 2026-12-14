# Report: w2 rag-connectors (branch feat/w2-rag-connectors, 2026-12-14)

Scope: document connectors for RAG, incremental re-index, better retrieval, cheaper gateway (waves.md section 12). Release notes: handoff/ledger/release-notes-int21.md (section "rag-connectors").

## Built
- Sources (`ragops/sources.py`, `api/ragops_sources.py`): S3/GCS/Azure prefixes (via `object_backends` + workspace connection), web crawl (robots.txt, crawl-delay, noindex, same-host, caps, public-only egress), sitemap (lastmod, DOCTYPE refused), generic REST (bearer/header/basic from a secret, link/cursor paging). Drive, SharePoint, Confluence, Notion = REST presets (no vendor client, no new dependency); Drive/SharePoint libraries need export to a bucket.
- Incremental sync: change token + content hash per document, vector reuse by text hash (also on rebuild), removals only after a complete listing, per-item failure isolation, run history, worker-thread sync + 5-minute scheduler tick, stale repair.
- Retrieval: HTML parsing (sandboxed child, stdlib), chunking `recursive` and `semantic`, document metadata + `filters`, rerank (`lexical`, `mmr`, gateway `endpoint`, optional `cross_encoder`, lexical fallback), advisory query rewrite.
- Knowledge mirrors into the default `knowledge` pipeline (upload/delete hooks, backfill route, migration). PARTIAL: the Knowledge page still answers with its own retrieval.
- Gateway: per-endpoint answer cache (exact/semantic, opt-in, PII requests bypass, hash-only keys, caps, TTL), cheap-first routing with escalation (cheap attempt billed), cost dashboard + Costs view; `llm_usage.cache_hit/routed/saved_micro`.
- Plan limits: `max_rag_sources` 5, `max_rag_source_items` 100, `max_gateway_cache_entries` 500 (PlanLimits, PlanLimitsRead, web type, Usage rows `rag_sources`, `gateway_cache_entries`).
- UI en+es with help tips, 22 coded errors en+es, RBAC tags (`rag-sources` experiment.write, `llm-optimizer` llm.manage), demo restrictions, OpenAPI tags, docs `api/rag-sources` and `api/gateway-cache-routing` en+es.
- Migration `c56ac0cde771`, down `18ee2bef8677` (rebased after merging feat/studio-v2-int22).
- Dependencies: none added (cross-encoder = optional Apache-2.0 `sentence-transformers`, lazy, not in pyproject).

## Matrix rows
- AE-12 (document connectors and sync): REAL (object storage, web, sitemap, REST; Drive/SharePoint/Confluence/Notion via REST presets).
- AE-13 (reranking, query rewriting): REAL (rerank kinds + advisory rewrite).
- AE-29 (semantic cache on the gateway): REAL.
- U section 4 (Knowledge and RAG merged): PARTIAL, see above.

## Tests (Docker rig)
- Python, final run `w2-rc-5` (after merge): 237 passed, 13 failed. All of test_ragops_sources, test_llm_optimizer, test_billing, test_authz_routes and the LLM demo-restriction test pass.
- 8 failures are in the existing `test_ragops_api.py` / `test_ragops_core.py` and fail identically on the int22 base (`w2-rc-base-1`: same 8 failed, 83 passed): not mine, not touched.
- 5 failures in `test_error_codes.py` come from non-literal codes in `importer.py` (another branch); the earlier `executor.py` ones are gone after the merge, none are from this package.
- Web: pending: integrated web build (node runs skipped by owner policy). Before the merge: tsc, eslint and 148/149 vitest passed, the 1 failing test (my CostsPanel test) was fixed and passed (`w2-rc-web-1`, `w2-rc-web-2`).
- Pending in prod: pgvector path with sources, real S3/GCS/Azure and live web crawl (all tested with fakes/mock transports), cross-encoder with a real model.
