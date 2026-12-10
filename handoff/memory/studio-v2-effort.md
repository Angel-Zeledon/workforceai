---
name: studio-v2-effort
description: "PyCaret \"Studio v2\" build — where the plan, ledger, branches and dev stack live, and how the owner wants the work run"
metadata:
  node_type: memory
  type: project
  originSessionId: e217320b-6c73-4e7d-a6c1-bc37b6208905
  modified: 2026-11-12T01:29:09.186Z
---

Owner is turning PyCaret (repo at C:\Users\Jahir\Documents\mymlflow\pycaret) into a visual ML platform ("PyCaret Studio"), per C:\Users\Jahir\Documents\mymlflow\PORPUSE.md.

- Integration branch `feat/studio-v2` in worktree `pycaret/.worktrees/studio-v2`; each task on `feat/studio-v2-tN` in `.worktrees/sv2-tN`, merged by the controller. Nothing pushed or merged to main.
- Plan: `docs/superpowers/plans/2026-11-11-studio-v2.md` (tasks 1–44 + 40b); spec `docs/superpowers/specs/2026-11-11-studio-v2-design.md`; approved mockup `docs/superpowers/specs/assets/2026-11-11-studio-v2-mockup.html`.
- Ledger with every ruling and status: `.worktrees/studio-v2/.superpowers/sdd/2026-11-11-studio-v2/progress.md` (gitignored). Trust it over memory after compaction.
- Dev stack: API 127.0.0.1:8021 (Vite proxies to 8021, not 8020), web :3020, landing :3021; SQLite `.local-dev.db`; test login creds in `local-dev-credentials.txt` in the ledger dir.

**Why:** long multi-session effort; context gets compacted and sessions hit usage limits.
**How to apply:** resume from the ledger; owner wants many small parallel agents, each reviewed before merge; machine is low on memory (run tests one command at a time, avoid full server suite per task). See [[owner-preferences]].

2026-11-21: product rebranded to **mlflow** (landing at mlflow.es, private commercial product, $20,000 license + "Contact sales", no GitHub/open-source wording). Logo = StockAI-style wordmark tile (navy #0f1e45, "mlflow" Geist 600 white, cyan #22d3ee bar under "ml"). Navigation redesign approved (spec docs/superpowers/specs/2026-11-21-navigation-design.md, packages N0–N13). Public API + SDK (`mlflow-es` / `mlflow_es`, not `mlflow` to avoid clashing with OSS MLflow) + MCP server in progress.
2026-11-21: owner wants extensive public product docs at mlflow.es/docs and an ML-theory education site learning.mlflow.es (apps/learn), both bilingual en+es (writers Sonnet, translators Haiku to save tokens), linked from the app.
2026-11-22 owner backlog: after the current deploy, add product-training courses + "tests de capacitación" (app-first, concepts second) to learning.mlflow.es; remove PyCaret naming/dependency entirely (plan via Opus, keep MIT notice, pickle compat for stored models). Owner wants many parallel agents but complains about too many open browser windows — close tabs/servers you open.
