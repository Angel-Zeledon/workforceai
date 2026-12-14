# Design: ragops (WAVE14, GenAI completion)

Branch feat/studio-v2-ragops, migration 9c4e1a7b2d65 (down n1b3d5f7a9c2).

## Shape
New package `pycaret_server/ragops/` with its own tables; the existing `rag/` knowledge base is untouched (documents can be copied into a pipeline).

- Pipelines: chunking policy (paragraph, sentence, fixed, markdown), embedding policy (none, hashing, texts ONNX, gateway endpoint), index backend (pgvector, hnswlib, exact), retrieval (hybrid RRF, dense, keyword). Changing chunking/embedding marks the pipeline `stale` until rebuilt.
- Vector index: pgvector only when Postgres reports the extension (server-side, never a Python dependency, not exercised against a live server in this build); else hnswlib if installed (optional, Apache-2.0); else exact numpy. Portable vectors always live in `ragops_chunks.vector`.
- Deploy: a ready pipeline gets a serve name on the gateway. `gateway_hooks.maybe_rewrite` retrieves for the last user message and rewrites the call to the generation endpoint; usage is billed to that endpoint. The answer carries `rag.sources`.
- Evaluation: recall/hit/precision/nDCG@k and MRR with no model call; optional judges (groundedness, relevance, correctness) through the gateway, budget capped. Runs are rows in `ragops_runs` executed by a 2-worker pool.
- Guardrails: per endpoint (`ragops_guardrails`), rules pii/toxicity/jailbreak (input, output) and json_schema (output), actions off/flag/mask/block, optional LLM judge for borderline scores. Events store metadata only. Trace flags `mymlflow.guardrail.flags` and tag `guardrail`.
- Agents: sessions from `GenaiTrace.session_id`, session judges, tool metrics and expected-tool checks, simulated conversations (simulator endpoint plays the user), playground with registry prompt refs that writes one trace.

## Decisions
- LLM stays advisory: judges only produce scores; a judge failure never blocks a request.
- Streams with output mask/block rules are refused (cannot retract sent bytes); flag-only rules run after the stream.
- Heuristics are a first line, not classifiers. The hashing embedder is lexical.
- Evaluation caps (`ragops/limits.py`) are volume caps, no plan wording.

## Seams
scale ExecutionBackend (long runs could move off the in-process pool), integrations, automlplus, repro/costs are not in this base.
