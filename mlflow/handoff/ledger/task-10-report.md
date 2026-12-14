# Task 10 report - Site product landing page

Status: DONE_WITH_CONCERNS. Branch feat/studio-v2-t10 (worktree sv2-t10).

## Commits
- 7686eaf8 design tokens (ink=zinc, accent=blue), Geist fonts, metadata, OG image, deps
- bb9277b7 landing page rewrite (app/page.tsx + app/(home)/sections/*, lib/app-url.ts)
- beafd5b3 footer Legal column (Terms/Privacy/Cookies -> ${APP_URL}/legal/*)

## What was done
- tailwind.config.ts: ink/accent remapped to zinc/blue exactly; fonts Geist Variable / Geist Mono Variable.
  globals.css base vars and body font updated. layout.tsx imports @fontsource-variable/geist and geist-mono
  (Google Fonts links removed); title/description/OG/twitter text updated. opengraph-image.tsx text and colours updated.
- Sections (server components except NetworkCanvas): Hero, ProductPreview (HTML/CSS Algorithms screen in a browser
  frame, aria-hidden + sr-only alt text, English copy), HowItWorks, Features (11 cards, only allowed claims),
  ForDevelopers (existing CodeBlock sample + docs link), Faq (details/summary), FinalCta (brand gradient).
- NetworkCanvas: 70 points, 120px links, alpha (1-d/120)*0.28, #2563eb, blue->cyan points, DPR aware,
  single static frame under prefers-reduced-motion.
- APP_URL in apps/site/lib/app-url.ts (NEXT_PUBLIC_APP_URL ?? http://localhost:3020), used by hero, CTA, footer.

## Verification
- `tsc --noEmit` clean. `npm run build` (sync + next build) succeeded: 97 static pages, all docs/blog/reference routes
  intact, `/` prerendered; out/index.html contains the new H1 and signup links.
- Layout at 375/1280 checked by reading classes only: grids collapse to 1 column below sm, hero CTAs stack, the
  product preview scrolls horizontally inside its frame (min-w 760px) so the page never overflows.

## Concerns
- `npm run lint` is non-functional: script is `next lint`, removed in Next 16 (pre-existing). Not fixed (out of scope).
- The site had no dark-mode support at all (no `dark:` classes), so the page is light only; adding dark would need a
  site-wide theme change.
- eslint-config-next in package.json is 15.1.0 (pre-existing mismatch).
- AGENTS.md of apps/site still says "Inter / JetBrains Mono are the only fonts"; stale now (not edited).
- Footer/header still show the old PyCaret logo image; header nav unchanged.
- node_modules got corrupted by an interrupted first install; rebuilt with `npm ci` (no effect on committed files).

## ADR
### ADR: Self-hosted Geist fonts on the public site
Context: Studio v2 uses Geist / Geist Mono across the product. The site loaded Inter and JetBrains Mono from Google
Fonts at runtime.
Decision: add `@fontsource-variable/geist` and `@fontsource-variable/geist-mono` (OFL-licensed, npm-distributed font
files) to apps/site and import them in `app/layout.tsx`; remove the Google Fonts links. Same packages are used by
apps/web, so both surfaces share one font source.
Consequences: no third-party font requests (privacy, static-export friendly, works offline); ~ a few hundred KB of
woff2 in the export; two small dependencies with no transitive deps.

## Release notes entry
- CHANGED (site): landing page rewritten to present PyCaret Studio, the visual ML platform (hero with canvas network
  animation, product preview, how it works, features, developer section, FAQ, final CTA); Tailwind `ink`/`accent`
  palettes remapped to zinc/blue; page metadata and OG image updated; footer gains Terms/Privacy/Cookies links.
- DEPS (site): added `@fontsource-variable/geist` and `@fontsource-variable/geist-mono`; Google Fonts links removed.
- DOCS (site): `NEXT_PUBLIC_APP_URL` (default http://localhost:3020) controls CTA and legal link targets.

## Fix round 1
Changes:
- app/layout.tsx: title.default "PyCaret Studio — machine learning, built visually" (template kept); description,
  openGraph.title/description rewritten to the Studio pitch; keywords gained visual machine learning, no-code, self-hosted.
  (Cause of the miss: my first Python edit script decoded UTF-8 as cp1252, so the em-dash replacements silently did not match.)
- app/opengraph-image.tsx: alt, subline (hero substance) and pill "Open source · Self-hosted" updated.
- apps/site/AGENTS.md: font line now Geist / Geist Mono via @fontsource-variable.
- package-lock.json: diff vs base is +33 lines (only the two font packages); no further trimming needed.
Command: `cd apps/site && npx tsc --noEmit && npm run build`
Output: exit 0; 97 static pages; built out/index.html has <title>PyCaret Studio — machine learning, built visually.
