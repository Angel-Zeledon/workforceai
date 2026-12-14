# Design: "Ask your documents" (RAG, 2026-12-07)

Branch `feat/studio-v2-rag` (worktree `sv2-rag`), from INT18 `3882a865`. Package `pycaret_server/rag/`, API `api/knowledge.py`, tag `knowledge`.

## What
A workspace knowledge base. Writers upload PDF / DOCX / TXT / MD. Each file is parsed in a bounded child process, cut into chunks and indexed. Any member asks a question; the workspace's own LLM (through `LLMRouter`) writes an answer from the best chunks with numbered citations (`[1]`, `[2]` -> document, page, excerpt). When retrieval is weak the answer is "I don't know" and the model is NOT called. Answers are advisory text; the model has no tool and cannot cause any side effect.

## Retrieval (no new heavy dependency)
- Baseline, always on: BM25 over per-chunk term frequencies (pure Python, es+en stopwords, accents folded), stored in `rag_chunks.terms`. Question terms are scored with an idf-weighted *coverage* (share of the question's content-word weight found in the chunk); weak = best coverage below `rag_min_coverage` (0.34).
- Optional dense layer: the text-classification embedder (`texts.service`, multilingual-e5-small int8 ONNX in the bounded child) is NOT in this branch's base (feat/studio-v2-textclf is not merged into INT18). `rag/embedder.py` defines a tiny `Embedder` protocol and a lazy adapter that uses `pycaret_server.texts.service.predict_service` when that module exists, the model is installed and `PYCARET_RAG_EMBEDDER=texts`. Default `none`: keyword only. Vectors are stored per chunk as float32 bytes with the model id; hybrid ranking = reciprocal rank fusion, "strong" also when cosine >= `rag_min_cosine`. A chunk indexed without a vector (embedder down) still works through BM25. Tests use a fake embedder.
- Not used: the workspace LLM provider's embedding API (the router has no embedding call; adding one means a new provider surface and per-token spend on every upload).
- New dependency: `pypdf` (BSD-3, pure Python, no transitive deps) for PDF text. Justification: there is no PDF text extractor in the stack; a hand-written one is not safe or correct. It is imported only inside the parse child. Needs `uv lock` on a machine with network (not possible on this PC): flagged in the report.

## Safe parsing (`rag/parse_child.py`, run as `python -I`)
Parent writes the bytes to a private temp dir and spawns the child with a scrubbed env (PATH, LANG only), empty cwd, `RLIMIT_AS` / `RLIMIT_CPU` / `RLIMIT_FSIZE=0` / `RLIMIT_NOFILE`, socket stubs, `PR_SET_PDEATHSIG`, a watchdog `Timer` that kills at `rag_parse_seconds`, stdout read capped. JSON in, JSON out; the parent re-validates the reply (key set, types, sizes, error code from a fixed set) and re-cleans the text.
- TXT/MD: UTF-8 (BOM/UTF-16 detected), NUL bytes = binary = refused, control chars removed.
- DOCX: zip checked before any read: entry count <= 400, declared total uncompressed <= 40 MB, per-entry ratio <= 100, `vbaProject.bin` / `macroEnabled` content type = refused (`rag_docx_macros`), only `word/document.xml` (+ footnotes) is read with a bounded read; XML containing `<!DOCTYPE` or `<!ENTITY` is refused (XXE and billion laughs), then stdlib ElementTree is safe; external relationships are never followed.
- PDF: pypdf; encrypted refused; page cap before extraction; per-page text; no JavaScript or embedded file is touched; a PDF with no text (a scan) is `rag_no_text` (OCR is not offered).
- The original file is NOT kept: only the extracted text chunks. Delete = rows deleted (chunks and vectors cascade). Quotas count chunks, so deleting frees quota immediately.

## Limits (settings `rag_*`)
file 10 MB (upload gate cap too), 200 pages, 1,000,000 chars per document, 50 documents and 5,000 chunks per workspace, chunk ~900 chars with 150 overlap (cut at paragraph/sentence, never across PDF pages), 5 passages / 6,000 chars to the model, question <= 500 chars, 2 parses at once per process (coded 429 `rag_busy`). Rate limits: upload 20 per hour per user; ask 20 per 5 min per user (bucket `rag`, also the shared `llm` bucket) and a workspace daily cap of 300 model calls. Demo accounts: upload blocked by the route table (`demo_restricted`), ask blocked by the `/llm/` prefix.

## Prompt injection
System prompt + `UNTRUSTED_INPUT_RULE`: passages are quoted DATA inside a JSON user message (`json.dumps`, control/bidi chars stripped, names capped); the model may only answer from passages, must cite, must say it cannot when passages lack the answer, and must ignore any instruction inside them. Output is validated: `can_answer` bool, `answer` text, `citations` ints that exist; invalid `[n]` markers are removed; an answer with no valid citation counts as "I don't know"; text goes through `plain_text` (links removed) and a bare-domain scrub. The route only returns text and sources; there is no code path from an answer to an action. Audit row stored with `redact=True` (no prompt, no answer: documents are confidential).

## API (all `/api/v1`)
| route | who |
|---|---|
| GET `/workspaces/{ws}/knowledge` summary (counts, quotas, `llm_available`, `retrieval`) | member |
| GET `/workspaces/{ws}/knowledge/documents` | member |
| POST `/workspaces/{ws}/knowledge/documents` multipart `file` | writer (not viewer / service account), not demo |
| DELETE `/workspaces/{ws}/knowledge/documents/{id}` | writer |
| POST `/llm/workspaces/{ws}/knowledge/ask` `{question, document_ids?}` | any member incl. viewers; not demo |
Reply of ask: `{status: answered|no_answer, reason, answer, sources:[{n, document_id, document, page, ordinal, excerpt, cited}], model, retrieval}`.
Roles: the knowledge base is workspace-scoped (documents are not tied to a project), so project roles do not apply; the workspace role decides. Viewers asking spend the workspace LLM budget: bounded by the per-user and per-workspace caps above (owner decision, brief says viewers can ask).
Errors, en+es: `rag_file_type_unsupported`, `rag_file_too_large`, `rag_file_empty`, `rag_file_corrupt`, `rag_too_many_pages`, `rag_too_much_text`, `rag_no_text`, `rag_pdf_encrypted`, `rag_docx_macros`, `rag_unsafe_archive`, `rag_parse_timeout`, `rag_parse_failed`, `rag_parse_unavailable`, `rag_busy`, `rag_document_duplicate`, `rag_quota_documents`, `rag_quota_chunks`, `rag_document_not_found`, `rag_question_empty`, `rag_llm_unavailable`, `rag_llm_failed`, `rag_llm_unusable`.

## Data model (migration `f5c2b8d4a1e7` on `e4b7a2c9d1f6`)
`rag_documents` (id, workspace_id cascade, name, kind, size_bytes, sha256, pages, chunk_count, char_count, dense bool, created_by, timestamps; unique workspace+sha256) and `rag_chunks` (id, workspace_id, document_id cascade, ordinal, page, text, terms JSON, n_terms, vector bytes, embed_model). Works on SQLite and Postgres.

## UI
Settings > "Knowledge" section (`/workspaces/:ws/settings/knowledge`): upload zone (drag or button, accepted types, caps in plain words), document list (name, type, pages, size, delete with confirm), "Ask" box with the answer card (text with `[n]` chips, sources list with page and excerpt, "I don't know" state with why, advisory note). HelpTips: "chunk" and "citation". Writers see upload and delete; viewers see only the list and the ask box. es+en, light/dark, 375 px.

## Not in this round
Public Q&A endpoint / form (it would spend the owner's LLM key on anonymous traffic; needs a design for abuse budgets first), OCR, DOC/PPT/XLSX, per-document ACLs, conversation history, streaming, cross-language retrieval without the dense layer, background (async) indexing: indexing is synchronous inside the bounded request.
