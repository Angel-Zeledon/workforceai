# WAVE 11 (2026-12-09) — DS/MLE parity roadmap, batch 1 — common brief
Owner goal: mymlflow must have EVERYTHING the big ML platforms have (MLflow, Azure ML, SageMaker, Vertex AI, Databricks,
W&B, Comet, ClearML, DataRobot, H2O, Dataiku, ZenML, Kubeflow) for data scientists and ML engineers. Research:
C:\Users\Jahir\Documents\mymlflow\research\dsmle-gaps-2026-12-09\competitors-a.md, competitors-b.md (read the rows for
your feature: they describe what "parity" means). Read LEDGER/brief-common.md and brief-wave9.md: same rules (VPS submit
scripts only, no direct ssh, no local polling, ast.parse before submit, unique log names, HelpTips <= 320 chars, no
Spanish error keys ending in _many, en+es everywhere, no plan gating — license model, evaluation accounts get every
feature with clear volume caps: add a cap for your feature to the evaluation limits if it consumes resources).
LICENSING (owner sells this product under its own license — hard rules):
- Do NOT add the `mlflow` package as a dependency, do NOT copy or adapt code, docs text or UI from mlflow.org/MLflow
  or any other product. Write your own implementation from the behaviour described in public docs. Reading public docs
  to understand concepts is fine; copying is not.
- New dependencies only with permissive licenses (MIT, BSD, Apache-2.0, ISC, PSF). No GPL/AGPL/LGPL, SSPL, BSL/BUSL,
  FSL, Elastic, Commons Clause, or "non-commercial" licenses. List every new dependency + license + version in your report.
FIRST: check what already exists (grep services/api/pycaret_server, apps/web/src, packages/engine, packages/sdk-python,
packages/mcp-server) and EXTEND it instead of building a parallel system; say in the design note what you found.
Base: feat/studio-v2-int20 at dc771df7. Migrations chain after f1a3c5e7b9d2 (other wave branches also do; integration
re-chains) — one head on your branch. Design note LEDGER/design-<name>.md first. Tests (pytest + vitest), REST with
summary/tag + register any new tag with a description in openapi.py, SDK method(s) in packages/sdk-python, MCP read
tool(s), UI en+es, docs en+es. Submit <name>-py1 (your tests + test_error_codes.py + test_public_api.py) and <name>-ci1
ALL, then STOP. Report LEDGER/task-<name>-report.md. Don't push/deploy/touch main.

## OVERRIDE 2026-12-09 (owner: "haz las pruebas al final")
Do NOT submit any VPS run (no vpspy/vpsci submits). Write the tests, run only cheap local static checks (ast.parse, json.load of locale files, no control chars), commit, write the report and STOP. All tests run at the end on the integrated branch; the controller will send failures back.
