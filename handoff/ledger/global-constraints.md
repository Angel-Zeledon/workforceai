## Global Constraints

- Follow `AGENTS.md` conventions (from `__future__ import annotations`,
  absolute imports, numpydoc, TS strict, `@/` alias, `import type`).
- **docs/revamp/**: only *append* — a release-notes entry in
  `docs/revamp/release_notes_pycaret4.md` (new block
  `## Session 2026-11-11 — Studio v2` at the top of the session list, created
  by the first task that needs it) and, where a task adds a dependency, a new
  ADR at the top of `docs/revamp/DECISIONS.md`. Never edit existing entries.
- Never edit `version = …` in any pyproject, LICENSE files, or push/merge.
- **No emojis and no text glyphs (`×`, `▸`, `▾`, `⌄`, `✓`) as icons** in any
  file this plan creates or rewrites — use `lucide-react` icons (after Task 3).
- **Design tokens (exact):** accent blue scale = Tailwind `blue`
  (`50 #eff6ff, 100 #dbeafe, 200 #bfdbfe, 300 #93c5fd, 400 #60a5fa,
  500 #3b82f6, 600 #2563eb, 700 #1d4ed8, 800 #1e40af, 900 #1e3a8a,
  950 #172554`); primary action colour = `accent-600` `#2563eb`; brand
  gradient = `linear-gradient(135deg, #2563eb, #06b6d4)`; neutrals (`ink`) =
  Tailwind `zinc` scale (`50 #fafafa … 950 #09090b`); app background light
  `#f7f7f8`, cards `#ffffff` with border `#ececef`; radii: controls 8–9px,
  cards 12px, shells 14px; font `Geist Variable`, mono `Geist Mono Variable`.
- Every new UI works in light **and** dark (`dark:` variants), and is usable
  at 375px width.
- UI copy in **English**.
- No fabricated numbers: every progress/ETA/metric shown comes from the API.
- Verification commands — engine: `uv run pytest packages/engine/tests/ -q -k <subset>`;
  API: `uv run --package pycaret-server pytest services/api/tests/<files> -q`;
  web: `cd apps/web && npm run typecheck && npm run lint && npm test && npm run build`.
  First run in a fresh worktree needs
  `uv sync --all-packages --all-extras --no-extra deep --no-extra deep-torch --no-extra deep-keras --no-extra text`
  (never plain `--all-extras`: it would download torch/TensorFlow) and
  `cd apps/web && npm install`.
- Ruff must pass on touched Python files: `uv run ruff check <files> && uv run ruff format --check <files>`.



- **Web type-check command:** run `npm run typecheck` (= `tsc -b --noEmit`) in `apps/web`. Do NOT use `npx tsc --noEmit -p .` — the root `tsconfig.json` has `files: []` + references, so that command checks nothing.

- NEVER kill processes by name (taskkill /IM, Stop-Process -Name, pkill): the machine is shared with the owner's browser and other sessions. Only stop PIDs you started yourself.
