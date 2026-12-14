# Task PROV: code provenance, licensing and clean-room plan

Status: **DONE (analysis and drafts only; no product code changed, nothing pushed, prod untouched).**
Branch `feat/studio-v2-prov` (worktree `.worktrees/sv2-prov`, base `b7289060`). Not legal advice:
everything here is for the owner and a lawyer.

## Deliverables (committed on feat/studio-v2-prov)

- `docs/superpowers/specs/2026-11-22-provenance/README.md`: method, limitations, verdict rules.
- `docs/superpowers/specs/2026-11-22-provenance/provenance-by-file.csv`: 1,543 files, line counts
  per class, the file's creator, and a verdict.
- `docs/superpowers/specs/2026-11-22-provenance/summary-generated.md`: aggregates, the top 50
  modules and the top 60 files by FSL lines, and FSL lines per upstream commit.
- `docs/superpowers/specs/2026-11-22-provenance/dependencies-licenses.csv`: 256 PyPI packages and
  about 1,860 npm entries, each with licence and risk.
- `docs/superpowers/specs/2026-11-22-cleanroom-plan.md`: the clean-room plan.
- `docs/legal/LICENSE-PROPRIETARY-DRAFT.md`: commercial EULA template, marked DRAFT, with
  placeholders and counsel notes.
- `docs/legal/THIRD_PARTY_NOTICES.template.md`: notices template, including the PyCaret MIT
  notice and a table of obligation-bearing licences.
- The drafts are in `docs/legal/`, not the repo root, because CLAUDE.md forbids agents from
  touching top-level legal files. They move to the root of the new repo after counsel review.

## Key facts

- **Owner:** Angel Zeledon (`angel.zeledon.fernandez@gmail.com`), 752 commits from 2026-07-12 to
  2026-11-22. No other owner identity was found.
- **Relicense:** `99adbd64` (2026-04-27, moezali1) relicensed the engine and `apps/site` to
  FSL-1.1-MIT. There are **18 upstream FSL commits** (`99adbd64` plus 17 more, through
  2026-05-16). Most surviving FSL lines come from `f7f52725` ("Phase 0", 26,268 lines),
  `4ee04a2b` (server V2, 3,266), `a90a78ba` (web V2, 2,566) and `661d6eff` (engine, 965).
- **Already restricted before 04-27:** upstream declared the platform packages
  (services/api, apps/web) **"MIT OR BUSL-1.1"** from 2026-04-23. The README reads this as MIT for
  self-hosting and BUSL for hosted SaaS. These lines are counted separately as MIT_DUAL (counsel
  question Q2).
- **PyPI:** pycaret 4.0.0a0–a2 (04-23/24) are MIT. 4.0.0a3–a8 (05-08) are FSL.
- **When FSL becomes MIT:** each FSL version converts on its 2nd anniversary: 2028-04-27,
  2028-05-08 and 2028-05-16. After **2028-05-16** every upstream line in this repo is MIT.

## Headline numbers (non-blank lines, current feat/studio-v2 tree)

| Scope | Lines | OWNER | MIT | MIT_DUAL | FSL |
|---|--:|--:|--:|--:|--:|
| **All 1,543 files** | 280,840 | **63.7 %** | **16.9 %** | **6.5 %** | **12.9 %** |
| Product code (869 files) | 173,891 | 55.8 % | 18.6 % | 7.8 % | 17.7 % |
| web code | 69,203 | 69.1 % | 0.4 % | 7.4 % | 23.2 % |
| api code | 45,306 | 53.7 % | 0.6 % | 17.8 % | 28.0 % |
| engine code | 32,996 | 18.9 % | 78.6 % | 0 % | 2.5 % |
| learn code | 8,184 | 98.8 % | 0.7 % | 0.5 % | 0.1 % |
| site code | 3,885 | 89.0 % | 1.2 % | 9.5 % | 0.2 % |
| sdk code | 2,104 | 96.6 % | 2.1 % | 0.1 % | 1.2 % |
| mcp code | 1,124 | 97.2 % | 1.7 % | 0.2 % | 1.0 % |
| infra code | 5,294 | 56.9 % | 22.7 % | 0 % | 20.4 % |
| tests (all areas) | 61,395 | 77.5 % | 10.7 % | 7.4 % | 4.4 % |
| docs/content | 45,554 | 75.2 % | 18.8 % | 0.3 % | 5.7 % |

**Derivative-work flag:** 417 files contain both OWNER and FSL lines. 61 files have at least
10 % FSL alongside owner lines ("OWNER-on-FSL derivative", 24,057 lines). Owner refactors that
split FSL files are caught: for example, `components/monitoring/MonitoringBody.tsx` has 241 of
537 lines traced back to the FSL page `Monitoring.tsx`.

**Rewrite volume:**
- Product code: **273 files, 67,775 lines** (conservative), plus a line-level scrub of 492 lines
  in 149 more files.
- If counsel clears MIT_DUAL (Q2), product code drops to 185 files, 59,136 lines.
- **Reusable as-is:** 939 files, 129,493 lines (verdict A).
- **Stored models are safe:** every pickled class (`steps/*` and `deep/*` are OWNER,
  `meta_estimators.py` and `persistence.py` are MIT) has 0 FSL lines.

## Top modules needing rewrite (lines in files with verdict B or C)

| Module | Rewrite lines | Note |
|---|--:|---|
| `apps/web/src/pages` | 14,701 | `TrialDetail` (1,768 FSL lines), `DataProfile`, `NewExperiment`, `Analyses`, `RegisteredModelDetail`, `Connections`, `GitRepositories`, `Schedules`, `Lineage`, `Approvals`, `Notebooks`, `Webhooks`, `QueueAdmin` |
| `apps/web/src/components` (flat) | 12,077 | `DatasetExploreModal`, `PipelineDiagram`, `ExperimentConfigForm`, `TrialsCard`, `TrialActionDialog`, `EventLogDrawer`, `ColumnPickerModal`, `TrainingChart`, `SampleDatasetsBrowserModal` |
| `apps/web/src/api` | 3,632 | `endpoints.ts`, `types.ts` |
| `services/api` runs (`runs/*`, `worker.py`, `scheduler.py`, `api/runs.py`) | 6,047 | `orchestrator.py` 615 FSL lines, `dispatch.py` 459 |
| `services/api` db and migrations | 4,236 | `models.py` (36.5 % FSL, 41.5 % MIT_DUAL); 14 upstream revisions |
| `services/api` datasources and connections | 3,888 | plus 1,392 lines to scrub |
| `services/api` llm (MIT_DUAL) | 2,653 | rewrite only if Q2 = no |
| `services/api` deployments, registry, monitoring, drift, governance, webhooks, schedules | about 3,800 | |
| `services/api` analyses, notebooks, git | 2,392 | each about 95 % FSL |
| `services/api` shell (`app.py`, `config.py`, `cli.py`, auth, audit, backup, billing api, …) | about 4,100 | |
| engine `core/experiment.py`, `core/supervised.py`, `tasks/*`, `api/describe.py` | 5,857 in files (about 900 FSL lines) | restore the MIT version and re-spec the deltas |
| infra helm chart, prod compose, entrypoint | 1,706 | the helm chart is almost all FSL |

## Dependency risks

None of the ~1,860 npm entries or 256 Python packages has a GPL, AGPL, SSPL, BSL or
non-commercial licence.

- **HIGH (our own supply chain).** Export bundles and deploy kits pin **upstream PyPI
  `pycaret==4.0.0a8` (FSL)** (depyc E1). The colab notebook installs `pycaret==4.0.0a3` (FSL).
  Both must go: vendor our own engine wheel.
- **MEDIUM: LGPL-3.0.**
  - `psycopg` / `psycopg-binary` are in the prod image. Use is fine as an unmodified, replaceable
    library, but the LGPL text, a source offer and the right to replace must be honoured. The
    EULA draft §5.3 carves this out.
  - The `sharp` / libvips binaries are used by the site and learn Next.js builds. Avoid shipping
    them (images are unoptimized in static export) or add notices.
- **MEDIUM: container images.**
  - `redis:7-alpine` floats to 7.4.x, which is **RSALv2/SSPLv1** (Redis 8 adds AGPLv3). Pin
    `redis:7.2-alpine` (BSD) or move to Valkey before mirroring images to `registry.mlflow.es`.
  - MinIO (AGPLv3) is disabled in helm. Do not bundle or mirror it.
- **LOW.** MPL-2.0 (`certifi`, `tqdm`, `orjson`, `pathspec`, `next-mdx-remote-client`),
  CC-BY-4.0 (`caniuse-lite`) and OFL-1.1 (Geist fonts) only need notices.
  - `mapbox-gl` and `@plotly/mapbox-gl` 1.13.x are BSD-3. The lockfile says "SEE LICENSE", but
    v2 and later are proprietary, so do not upgrade.
- **Defect (from depyc).** The engine wheel ships no LICENSE or NOTICE, so it currently breaks
  MIT attribution.
- **Data.** The bundled `datasets/` are of unknown licence. Re-source or verify them before the
  clean-room release.

## Method and limitations

- **Blame command.** Final run: `git blame -w -C --first-parent` per file, plus a cross-commit
  copy pass. An owner line with at least 25 characters that is not boilerplate is matched
  against the trees at `5ec8f662` and `99adbd64^`. Results: 659 FSL_COPY and 1,305 MIT_COPY
  lines.
- **Full `-C -C` was abandoned.** It ran about 90 minutes and stalled at 5–15 minutes per
  `services/api` file, with more than 5 hours left. Single `-C` still catches moves made in the
  same commit.
- **First-parent check.** `--first-parent` was verified safe: all 174 owner merges contain only
  owner commits, and all FSL commits are on the first-parent chain.
- **`--ignore-rev` was not used.** The only pure lint commit after the relicense, `5ec8f662`,
  accounts for 17 lines.
- **Not detected:** non-literal copying, i18n rewrites of FSL components (these are flagged at
  file level instead), and code written by agents after reading FSL files. The plan's review
  packages R1/R2 and a fingerprint similarity gate cover these.
- **Copyright in AI-written code.** All owner commits were made with Claude Code, so how much
  copyright the owner holds in them is a question for counsel (Q5).

## Recommended path

1. **Stop commercial activity that uses the current code.** Do not sell or invoice licences on
   the current code, and get counsel's view (Q1) on whether the public mlflow.es on FSL code is
   itself a Competing Use.
2. **Ask counsel three cheap questions first.**
   - Q6: a commercial licence or a buy-out from PyCaret / Moez Ali. This may be the cheapest
     fix.
   - Q2: whether MIT_DUAL can be used under its MIT branch. A yes removes about 9,000 code lines
     from the rewrite.
   - Q4: whether the clean-room process as designed is adequate evidence.
3. **If no licence, run the clean room in a fresh repo `mlflow-es`.**
   - Import the 939 verdict-A files (with MIT notices) and scrub the 247 verdict-S files.
   - Re-specify and rewrite the 273 B/C code files, about 68k lines, mostly web pages and API
     modules. The engine is about 97 % reusable.
   - Plan: **105 agent packages (30 Opus, 71 Sonnet, 4 Haiku)**, roughly 8–12 working days plus a
     week of shadow running.
   - Prod stays up throughout: schema adoption instead of re-migration, pickles untouched,
     one-window cut-over with rollback.
4. **Before selling:** fix the E1 bundle pin and the Redis image, ship
   `THIRD_PARTY_NOTICES`, and finalise the EULA with counsel. Clear the "mlflow" trademark
   separately (Q7).

## Not done

- No product code was changed, and the de-PyCaret execution stays on hold.
- No counsel contact was made.
- The `-C -C -C` and fingerprint-similarity runs are left to plan packages P0, R1 and R2.
