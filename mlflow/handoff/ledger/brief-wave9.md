# WAVE 9 (2026-12-08) — common brief
Read LEDGER/brief-common.md first and follow every rule (VPS submit scripts only, no direct ssh, no local polling,
ast.parse check, unique log names, help texts <= 320 chars, no Spanish error keys ending in _many, en+es for all UI/docs/errors).
Read LEDGER/brief-bizfix.md for owner decisions: NO plans (license sale; evaluation accounts have ALL features with clear
volume limits; never write "plan"/"upgrade" gating), no invoicing, brand "mymlflow", app at https://app.mymlflow.com,
emails @mlflow.es. Product principle from the business audits: our buyer is a SME without a data scientist; every screen
must speak business language, show money/impact where possible, and never let an LLM take a destructive action.
Base: your branch was created from feat/studio-v2-int20 (1a8672bb) unless your prompt says otherwise = everything built so far (not yet in prod).
Migrations: chain new ones after the current single head f1a3c5e7b9d2 (verify with the alembic scripts, one head).
Write a design note LEDGER/design-<name>.md BEFORE coding (short: problem, how real businesses do it, what you build,
what you don't), then build, tests (pytest + vitest), docs en+es, release-notes entry.
Submit <name>-py1 (your test files + test_error_codes.py + test_public_api.py) and <name>-ci1 ALL, then STOP (no polling);
the controller sends you results. Report: LEDGER/task-<name>-report.md. Don't push, deploy, or touch main.
