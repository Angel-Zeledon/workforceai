# Task 3 report: web visual foundation

Worktree: .worktrees/sv2-t3, branch feat/studio-v2-t3.

## What was done
- Added deps (npm): lucide-react ^1.72.0, @fontsource-variable/geist ^5.3.0, @fontsource-variable/geist-mono ^5.3.0. Fonts imported once in src/main.tsx.
- tailwind.config.js: sans = Geist Variable, mono = Geist Mono Variable; accent remapped to Tailwind blue (50..950); ink was already the exact zinc scale (kept); backgroundImage.brand gradient added.
- Light page background #f7f7f8: index.css body and Layout.tsx root (bg-[#f7f7f8]); dark stays ink-950. Removed Inter-specific font-feature-settings; .btn-accent now accent-600/700/800 (primary action = accent-600).
- ADR "2026-11-11 · Self-hosted Geist fonts and lucide-react icons" added at top of docs/revamp/DECISIONS.md.
- New primitives in src/components/ui/: Button (primary|secondary|ghost, icon), SegmentedControl (disabled options + title tooltip), Switch, Checkbox (lucide Check), Slider (range + synced number box, integer mode, clamp, invalid-input restore), Select (lucide ChevronDown), Card (header/body slots). Styled from the mockup values; all have dark: variants. Tests in ui/ui.test.tsx (15 tests).

## Verification
typecheck, lint (max-warnings 0), vitest (27 files, 142 tests passed), build: all pass. No existing test needed changing for the remap.

## Files
apps/web/package.json, package-lock.json, tailwind.config.js, src/main.tsx, src/index.css, src/components/Layout.tsx, src/components/ui/*.tsx, docs/revamp/DECISIONS.md.

## Self-review / concerns
- package-lock.json diff is larger than the three additions (about 170 added / 370 removed lines), mostly "peer": true flag churn from the local npm version. Functionally equivalent; reviewer may want to regenerate with the CI npm version.
- Hardcoded teal remains in stepCategoryStyle.tsx (teal-* utilities, one category colour) and Inter in Plotly chart font families (TrialsCard, DataProfile, TrialDetail); left alone per "no per-page restyling".
- First npm install attempts collided with a parallel agent's concurrent install and was slow; resolved by reinstalling.
- Build took ~6 min on this machine.

## Release notes entry
- **CHANGED** (web): Visual foundation for Studio v2. Fonts are now self-hosted Geist / Geist Mono; the `accent` colour scale is remapped from teal to blue (primary action `accent-600`), `ink` is the zinc scale, light app background is `#f7f7f8`, and a `bg-brand` gradient utility is available. Adds UI primitives in `apps/web/src/components/ui/` (Button, SegmentedControl, Switch, Checkbox, Slider, Select, Card) with Vitest coverage.
- **DEPS** (web): Added `lucide-react`, `@fontsource-variable/geist`, `@fontsource-variable/geist-mono` to `apps/web` (ADR 2026-11-11 in DECISIONS.md).

## Fix round 1
Changes (props backward compatible; one new optional prop):
- SegmentedControl: focus-visible inset ring; roving tabIndex (selected, else first enabled); Arrow keys/Home/End move selection and focus, skipping disabled and wrapping; disabled options now use aria-disabled (not native disabled) so title stays exposed to AT, activation blocked.
- Slider: new opt-in `allowOutOfRange` (default false). Number box accepts any finite number (integer mode rounds); range input position stays clamped.
- Tests: keyboard, ring class, allowOutOfRange (2), Enter commit, disabled. ui.test.tsx now 20 tests.
Command: `npx vitest run src/components/ui; npm run typecheck; npm run lint`
Output: 1 file, 20 tests passed; typecheck and lint clean (EXIT 0).
