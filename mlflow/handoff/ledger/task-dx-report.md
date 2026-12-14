# Task DX report: final docs pass

Worktree `.worktrees/sv2-dx`, branch `feat/studio-v2-dx`, base `38ee22fa`. Docs only. Nothing pushed or merged.

## Commits

| SHA | What |
|---|---|
| `d0e8bb56` | Consolidated release-notes block for Session 2026-11-11 — Studio v2 |
| `1abc98a3` | DECISIONS.md: separators in this effort's ADRs |
| `d725d5cd` | New `docs/revamp/STUDIO_V2.md` (user-facing "what's new") |
| `eedcaa67` | Dev sync command: dated note appended to PLATFORM_QUICKSTART.md; TESTING.md updated |
| `40414916` | Release notes: `×` spelled out (glyph rule) |
| `1687e08b` | DECISIONS.md: three new ADRs (httpx/respx, onnxruntime, site Geist fonts), added at the coordinator's request |

## 1. Release notes (`docs/revamp/release_notes_pycaret4.md`)

- Only the Studio v2 block changed. A script checked that the text before and after the block is byte-identical to `38ee22fa`. It also checked that every old line of the block is either still present verbatim or was edited on purpose (task tag added, moved, or a stale fact corrected).
- **Finding:** the block held only about 25 of the effort's entries. Per the ruling at ledger line 39, most tasks (T2–T22, T24, T25, T27, T31, T34, T35, T37–T44) had put their release-notes text in their reports, waiting for "a final docs task". This pass merged all of those, using the latest fix-round facts:
  - T34's privacy rules after its round 2.
  - T25's TLS, base-URL and token-race fixes.
  - The T37 limits, including the reset routes.
  - T27's cap on read-only roles.
  - T31's 422 for runs it cannot reproduce.
  - The migration ids after the integration re-chains: T19 is `2434ef130e34` and T22 is `e709b6490536`, not `b9c0d1e2f3a4`.
- New structure: Breaking, Added (with sub-groups), Changed, Fixed, Security, Removed, Build and dependencies, Tests, Internal. An intro line explains the consolidation and links `STUDIO_V2.md`. The Internal section has a line listing the full Alembic chain.
- TODOs applied:
  - **T24 N3-1:** the replacement line from `task-24-rereview-3.md` is used: the 5% buckets, at most 10, +0.5 smoothing, and the stated limitation. The round-2 "10 most frequent levels" text is dropped. T24 is assembled from the original report text, the full replacement and the round-2 delta (min 500, windows, timeout cancel). Its webhook change is tagged BREAKING.
  - **T25:** the drift email line now says "one email per drift incident (alert opened)". Verified in code: `notify_drift_alert` sends the webhook and the email together, and `app.py` registers the email notifier.
  - **T31 N4:** F1 had already added the REMOVED line, so it was not duplicated. The line is extended with a note that T31 moved the RunDetail dialogs onto the ensembles API.
- Stale text fixed:
  - T36 "Other screens are still English until phase B" is replaced by a phase-B line: all groups, 2,989 keys with exact parity.
  - T4's removed sidebar toggle is folded into the final T40 navigation.
  - The P6 TESTS line had landed under Dependencies. It moved to Tests.
  - The `CHANGED` + `SECURITY` and `FIXED` + `SECURITY` lines moved to Security.

## 2. DECISIONS.md

- This effort added five ADRs: 2026-11-13 i18n, 2026-11-12 Stripe, optuna, neural nets and text, and 2026-11-11 Geist. All five are well-formed (Decision / Alternatives / Why) and newest-first.
- Older entries are unchanged. The part below the Geist ADR is identical to `0e7e44af` (the fork base, whose DECISIONS.md equals main's). The diff against `64a3373a` has no removed lines.
- Merge artefacts fixed:
  - Added the missing `---` between 2026-11-13 and 2026-11-12.
  - Removed the stray `---` inside the 2026-11-12 group (it sat between Stripe and optuna).
- **ADR gap, closed in `1687e08b` (coordinator follow-up):** three new entries were added at the top, as new entries only.
  - T10 site Geist fonts (decided in `7686eaf8`).
  - T21 `httpx` as a runtime dependency plus `respx` in the `test` extra, as one decision (`0faf56ad`).
  - T12 `onnxruntime` in the `export` extra (`198ba6b4`).

  Each entry is dated 2026-11-13, when it was recorded, and names the decision date and commit, so the file stays newest-first. The text comes from the ADR sections of the task reports (for T21, its corrected text), the pyproject comment and the lockfiles. Where the record lists no alternatives, the entry says so. Each task report recorded its rationale, so no entry needed the "Rationale not recorded" wording.

## 3. Dev install docs

- `PLATFORM_QUICKSTART.md`: a dated note, "Update 2026-11-13 — dev install command (Studio v2)", is appended at the end with the current command. Option A and the Troubleshooting table are left as written, because the file is append-only.
- `docs/for_developers/TESTING.md`: the CI-matrix line and the troubleshooting line said plain `uv sync --all-extras`. Both now use the current command.
- These were already current: CLAUDE.md, CONTRIBUTING.md, README.md, `packages/engine/README.md` and SETUP.md. AGENTS.md has no sync command. `services/api/README.md` uses `--package pycaret-server --all-extras`, which pulls no deep or text extra, so it is left alone. TESTING.md line 43 is a dated historical baseline and is also left alone.

## 4. User-facing "what's new"

- No user-facing home exists for the control plane: `apps/site/content/docs` documents the engine library only. The page is therefore the fallback, `docs/revamp/STUDIO_V2.md`, a new file.
- It covers every feature in the brief, plus explainability, data quality, export, deploy kits, external deployments and the CV-mean metric change. All facts come from the task reports and the ledger, and route paths were spot-checked in the code.
- It is not linked from `docs/revamp/README.md`, because that would edit an existing docs/revamp file. The release-notes intro and the PLATFORM_QUICKSTART note link to it.

## Not done / for the controller

- F3 (the reconcile race) had not merged at base `38ee22fa`, so it has no release-note line. Add one when it lands.
- None left from section 2.
