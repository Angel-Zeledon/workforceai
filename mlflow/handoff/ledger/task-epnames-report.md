# task EPNAMES report (branch feat/studio-v2-epnames, HEAD b2d91f00)

Built: model_identity.py (model block, name/slug suggestions, -2/-3 stepping); 3 suggestion endpoints; additive `model` block on predict (slug + alias routes), deployment get/list, /endpoint; OpenAPI ModelInfo; web (deploy dialogs, promote dialog, deployment header/list, endpoint card, snippets, en+es); MCP previews + predict; docs en/es; design-epnames.md.
Owner ruling applied: non-members of a public route get the block without trial_id/run_id (null).

Tests on final code:
- vpsci ALL (merged commit before the last backend/mcp commits; web unchanged since): tsc 0, eslint 0, vitest 191 files / 1736 tests passed.
- pytest (epn5): test_endpoint_names 2 passed, test_error_codes 7 passed, test_deployment_endpoint 9 passed.
- MCP (epn6, packages/mcp-server/tests): 54 passed, 1 failed: test_packaging::test_uv_takes_both_from_the_workspace needs /w/uv.lock, which the vpspy archive does not ship (environment, not this change).

Not done/notes: added mcp-server/tests/conftest.py so tests import the source tree (the VPS image had an older installed copy). Repaired two broken b"\n" literals in notebooks.py from the int7 merge (same as the controller's fix). epn4 (lane 2) left queued, superseded. No server-side refusal when a user hand-types a clashing registry name (old clients keep working).
