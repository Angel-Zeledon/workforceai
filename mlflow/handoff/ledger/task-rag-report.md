# RAG report ("Ask your documents")

STATUS: submitted rag-py1 and rag-ci1, awaiting controller. Branch feat/studio-v2-rag, worktree sv2-rag, head b8396a97 (3 commits on INT18 3882a865). Nothing was run locally. Design: design-rag.md.

## Built
- Backend: package `pycaret_server/rag/` (chunker, BM25 + idf-coverage retrieval, optional dense layer, bounded parse child `parse_child.py`, answer module), API `api/knowledge.py` (tag `knowledge`), migration f5c2b8d4a1e7 (rag_documents, rag_chunks) on head e4b7a2c9d1f6, settings `rag_*`, demo restriction, upload-gate cap, 22 coded errors en+es.
- Safe parsing: child via `python -I`, scrubbed env, rlimits, watchdog, strict reply validation; DOCX zip limits, macro refusal, DOCTYPE/ENTITY refusal (XXE, billion laughs); PDF encrypted/page-cap/no-text refusals. Original file is not stored; delete removes chunks and vectors.
- Answers: model sees quoted passages as JSON data, must cite; output validated (citations must exist, links removed); weak retrieval = "I don't know" with no model call; audit row redacted.
- UI: Settings > Knowledge (upload, list, delete with confirm, ask box, answer card with source chips), HelpTips ragChunk/ragCitation, en+es. Docs guide en+es (apps/site guides/data/ask-your-documents) + nav entry.
- Tests: test_rag_engine.py, test_rag_api.py, Knowledge.test.tsx.

## Decisions for the owner
- Embedder: the textclf embedder is not in INT18, so retrieval is keyword (BM25) by default; `rag/embedder.py` adapts `texts.service` when textclf is merged and PYCARET_RAG_EMBEDDER=texts. The dense path is tested only with a fake embedder; cross-language questions need it.
- New dependency `pypdf` added to services/api/pyproject.toml. uv.lock NOT updated (no network on this PC): run `uv lock`. Add a DECISIONS.md ADR entry. PDF tests use importorskip, so they skip if the test image lacks pypdf.
- Viewers can ask (per brief) and so spend the workspace LLM budget; bounded by per-user (20/5min) and workspace daily (300) caps.
- Public Q&A endpoint/form NOT built (anonymous traffic on the owner's LLM key needs an abuse-budget design).
- Merge note: tests/_error_codes.py HELPERS gets "RagError" (will touch the same lines as textclf's "ImageError/TextError").

## Not verified
Everything: pytest (rag-py1: test_rag_engine, test_rag_api, test_error_codes, test_public_api, test_upload_gate) and vpsci ALL (rag-ci1) are pending. Likely first-run risks: the oversize-upload error code in test_bad_files (accepts three codes), parse-child spawn on the VPS image, and any test that enumerates OpenAPI tags or settings sections.

## Update (rag-py1 result)
rag-ci1 green; rag-py1: engine 16 passed/2 skipped, error_codes 7, public_api 809, upload_gate 22 passed; test_rag_api had 5 failures. Cause: retrieval coverage counted question words found nowhere in the corpus ("many", "have") at full weight, so a normal question was judged weak (4 failures: no model call). Fix: stop words added, unknown words weigh a quarter. 5th: oversize upload returns the gate's code `upload_exceeds_value_mb_cap`; test now expects it. STATUS: submitted rag-py2 (test_rag_engine, test_rag_api), awaiting controller. Head = fix commit after c20f9b0f.
