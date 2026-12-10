## Task 3: Web — visual foundation (fonts, icons, tokens, primitives)

**Do:**
1. Add deps to `apps/web`: `lucide-react`, `@fontsource-variable/geist`,
   `@fontsource-variable/geist-mono` (latest stable). Import the two font
   packages once in `src/main.tsx`. ADR at top of `docs/revamp/DECISIONS.md`:
   "2026-11-11 · Self-hosted Geist fonts and lucide-react icons" — why
   (owner-approved modern look; self-hosting avoids a third-party font request,
   relevant to the privacy policy; lucide is tree-shaken, MIT/ISC).
2. `tailwind.config.js`: `fontFamily.sans = ['"Geist Variable"', 'system-ui', 'sans-serif']`,
   `fontFamily.mono = ['"Geist Mono Variable"', 'ui-monospace', 'monospace']`;
   remap `colors.accent` to the blue scale and `colors.ink` to the zinc scale
   (exact values in Global Constraints) so every existing page restyles. Add
   `backgroundImage.brand` = the brand gradient. Light page background
   `#f7f7f8` (update wherever the body/root background is set; dark stays
   `ink-950`).
3. New primitives in `src/components/ui/` (each with a Vitest test), styled to
   the mockup: `Button` (variants `primary|secondary|ghost`, optional
   `icon`), `SegmentedControl` (options, value, onChange, disabled options
   with `title` tooltip), `Switch`, `Checkbox` (lucide `Check` inside),
   `Slider` (range input + synced number box; props min/max/step/value/
   onChange; integer mode), `Select`, `Card` (header/body slots), `Icon`
   re-export convenience is **not** needed — import lucide directly.
4. Do not restyle pages individually in this task (token remap covers them).
5. Verify the web suite and build; release-notes entry (CHANGED + DEPS).

---

