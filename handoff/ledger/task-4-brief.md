## Task 4: Web — app shell restyle

**Do:** Rebuild `src/components/Layout.tsx` to the mockup's shell: a 56px
white icon rail (`#fff`, right border `#ececef`) with the brand mark (30px
rounded square, brand gradient) on top and lucide icons for the existing nav
destinations (keep every existing destination and route; collapsed labels as
tooltips; active item `bg-accent-50 text-accent-600`, dark equivalents);
keep the existing user menu and the light/dark/system theme picker (render it
as a `SegmentedControl` with `Sun` / `Moon` / `Monitor` icons) and add links
to Terms, Privacy and Cookies (`/legal/terms`, `/legal/privacy`,
`/legal/cookies`, routes created in Task 9 — links may 404 until then). Replace
every emoji or text-glyph icon inside `Layout.tsx`, `Dialog.tsx`,
`BackButton.tsx` and `CommandPalette.tsx` with lucide icons. Preserve all
existing behaviour and tests (update test queries only where markup changed).
Release-notes entry.

**Depends on:** Task 3.

---

