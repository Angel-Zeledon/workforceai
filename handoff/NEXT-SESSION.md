# Handoff: mymlflow Studio v2 (2026-12-09)

This file is the starting prompt for the next session, on a more powerful
computer. Paste the "PROMPT" section into Claude Code, opened at the repo root.

---

## PROMPT (paste this)

You are continuing development of **mymlflow** (Studio v2), a machine-learning
platform for data scientists and ML engineers. The repo is
`Angel-Zeledon/mlflow` (private). Always reply to me in **Spanish**. You have
standing permission: "haz lo que tengas que hacer, tienes permiso de todo".
Work in parallel with agents.

**First, restore context:**

1. `git fetch --all`. `main` contains the integration branch
   `feat/studio-v2-int20` and the `handoff/` folder. All branches are on
   `origin` as `feat/studio-v2-*`.
2. Read `handoff/NEXT-SESSION.md` (this file) whole.
3. Then read, in `handoff/ledger/`: `progress.md` (the end),
   `brief-common.md`, `brief-wave11.md`, `brief-wave12.md`, `brief-wave13.md`,
   `task-int21a-report.md`, `release-notes-int21.md`, and every
   `task-<branch>-report.md` for the branches in the table below.
4. Copy `handoff/memory/*.md` into this project's Claude memory folder
   (`~/.claude/projects/<this-project>/memory/`), keeping `MEMORY.md` as the
   index. It holds the owner's decisions (see below).
5. The research is in `handoff/research/dsmle-gaps-2026-12-09/`: the platform
   inventory plus a comparison against MLflow, Azure ML, SageMaker, Vertex,
   Databricks, W&B, Comet, ClearML, DataRobot, H2O, Dataiku, ZenML and
   Kubeflow.

**Owner decisions (non-negotiable):**

- **Positioning:** a platform for DS/MLE. "Quiero tener todo lo que los
  grandes tienen, ser el más completo." Not a differentiator: full parity.
  No BI or store dashboards ("Mi tienda" was dropped).
- **WorkforceAI:** does not belong to this project. Don't review, research or
  touch it.
- **Business:** license sale, no plans. Evaluation accounts get every feature,
  with clear volume limits (`PYCARET_EVALUATION_MODE`). No plan gating.
- **LICENSE (critical, we sell it):**
  - Do NOT use the `mlflow` package or copy code from MLflow or other products
    (clean-room only).
  - Dependencies must be permissive only: MIT, BSD, Apache-2.0, ISC, PSF.
  - Never GPL, AGPL, LGPL, SSPL, BSL, FSL, Elastic, Commons Clause or
    non-commercial licenses.
- **Conventions:**
  - UI and docs in English and Spanish everywhere.
  - HelpTips at most 320 characters.
  - No Spanish `_many` keys.
  - Every OpenAPI tag registered with a description.
  - Never edit `docs/revamp/` (archive per CLAUDE.md); put release-note text
    in `handoff/ledger/release-notes-int21.md`.
- **Tests at the end:** first integrate everything, then ONE full test
  campaign on the integrated branch, then fix until green.
- **Production deploy** (mlflow.es, VPS) only after the campaign is green. See
  `handoff/memory/prod-mlflow-es.md`.

**Current state:**

- `main` = int20 at `622b4f92` plus the `handoff/` folder.
- int20 already integrates waves 1–7 and the evalfix/license fixes (INT20c),
  plus INT21a, which merged onboard, backtest, crmsync, statuspage, metrics,
  llmconf, wsowner, klaviyo, valreport and validator.
- Alembic head on main: `a7d3e9c1b5f4`.
- **Nothing in INT21a, or in waves 11–13, has been tested.** On their branches
  only static checks ran (`ast.parse`, `json.load`, control characters), plus
  a few local unit tests (noted in each report).

**Branches NOT yet integrated into main** (all on origin):

| Branch `feat/studio-v2-…` | Head | Status (see `task-<x>-report.md`) | Its migration (re-chain!) |
|---|---|---|---|
| reasoncodes | b70c82e8 | Done. INT21a aborted the merge over a migration collision | `a7c3e9b1d5f2` COLLIDES with wsowner, use a new id |
| fairness2 | 29391996 | Done | see report |
| evidence | 5a86b02a | Done. Unify its hash chain with the validator log; register evidence providers | see report |
| finetune | 814c78f4 | Done (earlier wave). Shares the JobSubmitter seam with dltrain | see report |
| labeling | e52bac0b | Done (earlier wave) | see report |
| dataval | 30e8e8c7 | Done (data validation). pipedag expects it to register its `validate` backend | see report |
| featstore | 732b7d6f | Complete | `a9f4c2e6b8d1` |
| genaiops | 5edb0611 | Phase 1 complete. Phase 2 PARTIAL: online judges, routes for masking/retention/visibility and the settings UI are missing | `a4d9e2c7f1b8` |
| dltrain | 22c8b5d7 | Complete. Missing: environment picker in the UI, SDK tests | `d7e1a3c5b9f2` |
| tracksrv | f63fc330 | Complete. Missing: evaluation import cap (5 per day) | `c4e8a2f6d1b3` |
| hpo | 252fb22e | Engine and backend complete. Missing: plots (parallel coordinates, learning curve, Pareto) and moving the Tune dialog and Algorithms step onto the new engine (UI) | `a7d3b1c9e5f2` |
| serving | c2b9f855 | Complete (standalone runtime, canary, async, streaming, KEDA) | `b8d2f4a6c1e3` |
| monitor2 | e80dd11b | Complete. Web UI never compiled; UI↔backend mismatches listed in its report | see report |
| pipedag | f2defb7e | Complete. Steps run as worker jobs. Packages `airflow-provider-mymlflow` and `prefect-mymlflow` | see report |
| notebooks | ecfddba3 | Complete. Missing: Redis tunnel broker for multi-replica, Helm notes | see report |
| integrations | 2abab00b | PARTIAL: backend done. Missing: bucket browser dialogs, HF and W&B import UI, vitest | none |
| platform | 82c8f11b | PARTIAL, HIGH RISK: central RBAC already active on every route (may return 403s); routes for 2FA, custom roles and SAML not mounted; SAML protocol and SCIM missing; front-end MFA missing (Google + 2FA login blocked until it lands) | `a7c3e9b1d5f2` COLLIDES, use a new id |
| scale | e0a369d7 | PARTIAL: backend only, no HTTP router, tests, UI, deps or docs | `a7c3e9b1d5f2` COLLIDES, use a new id |
| repro | 098fc095 | PARTIAL: backend done. Missing: HTTP tests, SDK, MCP, docs, notebook auto-stop, evaluation cap | `f7d2b4a6c8e1` |
| automlplus | a3e9ccde | PARTIAL: logic done. Missing: routes (leaderboard insights, blueprint, compare, challenger), mounting the backtest route and the `automl` tag, all the UI, SDK, MCP and docs | none |

**Plan for the session:**

1. **INT21b (integration).** Merge into a new integration branch off `main`, in
   this order: reasoncodes, fairness2, evidence, finetune, labeling, dataval,
   then all of waves 11–13. Avoid conflicts this way:
   - Re-chain every migration into a single linear chain; give the colliding
     ids new ones.
   - Union shared files: `app.py`, `openapi.py`, `errors.json`,
     `PlanLimits`/`demo.py`, `routes.ts`, `App.tsx`, `resources.ts`, docs nav,
     MCP tool lists.
   - Connect the seams between branches:
     - pipedag ↔ dltrain (`python` step and custom training);
     - pipedag ↔ dataval (`validate`);
     - hpo ↔ dltrain (`TrialLauncher`);
     - hpo ↔ scale (`ExecutionBackend`);
     - repro ↔ dataval (`resolve_dataset_version`);
     - tracksrv code runs → `POST /runs/{id}/repro`;
     - finetune ↔ dltrain (JobSubmitter);
     - Helm `gpuWorker` (platform) ↔ `gpuAgents` (dltrain);
     - scheduler leader lock (pipedag) ↔ scheduler resync (platform).
   - Finish INT21a's pending items, listed in `task-int21a-report.md`:
     - unify the hash chains;
     - evidence providers;
     - reason codes into CRM;
     - backtest on evalfix;
     - OpenAPI tags and evaluation caps;
     - "plan" wording sweep;
     - validator gate on every promotion.
2. **Finish the PARTIAL branches** (one agent per branch, in parallel):
   - platform
   - scale
   - integrations
   - automlplus
   - repro
   - genaiops phase 2
   - the UI pieces of hpo and dltrain
   - the notebooks Redis broker
   - the tracksrv cap
3. **Final test campaign** on the integrated branch. Use the full local suite
   if this machine can handle it; otherwise the VPS (`lane.sh` FIFO, see
   memory). Cover:
   - all of pytest for the API, engine, SDK and MCP;
   - vitest plus `tsc` plus eslint plus build for web, site and learn;
   - alembic upgrade and downgrade from the production head;
   - the docker image smoke test: boot, health, login, train a sample,
     deploy, predict;
   - a bugbash smoke pass.

   Fix until everything is green.
4. **Deploy.** Merge into `main`, push, then run the full production deploy
   with these env vars:
   - `PYCARET_SSO_ALLOWED_DOMAINS`
   - `PYCARET_EVALUATION_MODE=true`
   - `PYCARET_EVIDENCE_SIGNING_KEY`
   - the new ones from waves 11–13, listed in each report

   Then rebuild site and learn, and run the post-deploy checks.

**Questions still open for the owner (ask when relevant):**

- **INT20c evaluation caps:** 5 action rules, 5 destinations, 20 forecast
  series, approvals on.
- **serving:** start runtimes when the server starts, or on demand? Are the
  evaluation caps (1 runtime, 1 replica, 2 consumers) acceptable? Should
  rollouts require approval of the challenger?
- **automlplus:** should Autopilot's 32% sample and top 4 be settings? Should
  evaluation accounts be limited to Quick and Autopilot?
- **integrations:** server ambient credentials off by default? Keep Snowflake
  and BigQuery as experimental? Is the no re-upload rule for models with
  non-permissive licenses acceptable?
- **platform:** confirm the Terraform providers (MPL-2.0) are acceptable as
  operator tooling, not distributed with the product.
- **Other:** support wording, license maintenance terms, domain phase C
  redirects (302 first), healthcheck cron.
