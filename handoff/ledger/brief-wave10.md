# WAVE 10 (2026-12-09) — "Model validation for financial institutions" pack — common brief
Read LEDGER/brief-common.md and LEDGER/brief-wave9.md (same rules: VPS submit scripts only, no direct ssh, no local polling,
ast.parse, unique log names, HelpTips <= 320 chars, no Spanish error keys ending in _many, en+es everywhere, no plan gating
— license model). Base: feat/studio-v2-int20 at 1a8672bb (license + evalfix are being merged into int20 in parallel; do not
depend on their internals except as noted; evalfix adds positive_class + PR-AUC helpers — if you need them, implement behind a
small function and note it for integration).
Buyer: a bank / fintech / credit cooperative / microfinance in LatAm or Spain, self-hosting mymlflow. Their model risk team and
auditors need evidence that credit-scoring and fraud models were validated independently, are monitored, are fair, and that
individual decisions can be explained. Reference practice: SR 11-7 (US model risk management: development, independent
validation, effective challenge, ongoing monitoring, documentation), EU AI Act (credit scoring = high-risk: documentation,
logging, human oversight), adverse-action reason codes (ECOA/Reg B style), standard credit-risk validation metrics (Gini/AUC,
KS, PSI/CSI stability, calibration by band, rank ordering). Do NOT claim compliance with any specific LatAm regulator
(SUGEF, CNBV, SFC, CMF, Banco de España) — wording: "helps you produce the evidence your regulator/auditor asks for".
Everything deterministic; any LLM text is advisory, labelled, and never decides.
All new features: design note LEDGER/design-<name>.md first, tests (pytest + vitest), docs en+es under a new docs section
"Model validation" (create it if absent; coordinate by using your own page file names), REST with summary/tag + register the
tag in openapi.py's tag list (test_public_api checks every tag has a description), MCP read tool where useful.
Migrations: chain after f1a3c5e7b9d2 (other wave branches also do; integration will re-chain) — keep one head on your branch.
Submit <name>-py1 (your tests + test_error_codes.py + test_public_api.py) and <name>-ci1 ALL, then STOP (no polling).
Report LEDGER/task-<name>-report.md. Don't push/deploy/touch main.

## OVERRIDE 2026-12-09 (owner: "haz las pruebas al final")
Do NOT submit any VPS run (no vpspy/vpsci submits). Write the tests, run only cheap local static checks (ast.parse, json.load of locale files, no control chars), commit, write the report and STOP. All tests run at the end on the integrated branch; the controller will send failures back.
