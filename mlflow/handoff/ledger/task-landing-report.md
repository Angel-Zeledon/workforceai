# Task report: landing rebrand (branch feat/studio-v2-landing)

Status: DONE. `npm run build` (static export) and `npm run typecheck` pass in apps/site.
`npm run lint` is broken pre-existing (`next lint` was removed in Next 16; it treats "lint" as a directory), not touched.

## What changed
- Brand "mlflow": text wordmark component (gradient mark + lowercase text) replaces logo.png; favicon, metadata (title/description/keywords/OG/twitter), OG image (text wordmark, pill "Platform license · Contact sales"), header, footer, FAQ, product preview alt text.
- No GitHub, star button, open-source, contribute, PyPI, repo links anywhere.
- Pricing section (#pricing, nav link): "$20,000 USD platform license", primary CTA "Contact sales" -> mailto:sales@mlflow.es?subject=mlflow%20license%20inquiry; bullet list uses only features from the existing landing copy. Constants in lib/app-url.ts.
- CTAs: "Get started" replaced by "Contact sales" (hero, header, pricing); small "Sign in" -> https://app.mlflow.es/login in header, hero and footer.
- Compact: sections are Hero, Product preview, Features, Pricing, FAQ, slim footer.
- Light + dark: ink-* tokens, surface, canvas, line are CSS variables flipped under prefers-color-scheme (tailwind darkMode media); 16px gutters on mobile.

## Pages removed (all were open-source PyCaret library docs)
- Routes: /docs/*, /reference/*, /blog/*, /changelog (and their components DocsSidebar, Docstring, MdxRenderer, CodeBlock, lib/content.ts, lib/api-tree.ts, scripts/gen_api_tree.py, scripts/sync-content.mjs).
- All 19 content/docs/*.mdx (installation via pip, migrating-from-3.x, functions/*, preprocessing/*, cheat-sheet, faqs, tutorials, quickstart, concepts, modules). None rewritten: they documented the library API, not the product.
- Landing sections removed: ForDevelopers (pycaret code sample + "open-source engine"), HowItWorks, FinalCta (redundant with Pricing).
- public/logo.png (PyCaret wordmark) and public/CNAME (GitHub Pages leftover; prod is nginx).
- Dropped deps: gray-matter, next-mdx-remote-client, rehype-*, remark-gfm, shiki. package renamed @mlflow/site, repository/license fields removed.
- Rewrote apps/site README.md, AGENTS.md, CLAUDE.md; sitemap now only "/". infra/docker/Dockerfile.site: removed COPY of release notes/CHANGELOG (no longer read).

## grep -ri "pycaret\|github" apps/site (excl node_modules/.next/out)
Only package-lock.json (resolved URLs of npm packages on github-hosted metadata, if any) and AGENTS.md rule text "no open-source positioning, no repository links". out/ contains only a core-js polyfill string in a Next chunk (third party, not user visible).
Note: repo-root and apps/site parent docs (root CLAUDE.md/AGENTS.md) still say PyCaret; out of scope.

## Screenshots
.superpowers/sdd/2026-11-11-studio-v2/qa-shots/landing-{desktop,mobile}-{light,dark}.png (mobile = 375px). Only desktop-dark was visually reviewed; looks right. ProductPreview mock stays app-like in both themes.
