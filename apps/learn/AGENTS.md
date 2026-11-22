# `apps/learn` — agent maintenance guide

learning.mlflow.es: machine-learning theory and the data-science craft, in
lessons that link to the matching screen in the app and page in the docs.
Next.js static export (`output: 'export'`), light mode only, en + es.

## Layout

```
app/page.tsx, app/[module]/..., app/es/...   routes (thin wrappers)
content/curriculum.json                      module order, module titles en/es, lesson order
content/lessons/<locale>/<module>/<lesson>.mdx  one file per lesson and locale (en is the source)
components/lesson/                           LessonPage, CurriculumPages, Quiz, progress widgets, Toc
components/diagrams/                         one inline-SVG component per file (default export);
                                             index.ts is generated (scripts/gen-diagrams.mjs)
components/mdx/                              MDX kit shared with apps/site (identical copies) + Math.tsx
lib/curriculum.ts                            loader, fallback, neighbours, headings
lib/i18n.ts                                  locales and UI strings
lib/urls.ts                                  LEARN_URL, SITE_URL, APP_URL, appLink(section)
lib/docs-catalog.json                        docs titles (generated: npm run catalogs)
lib/progress.ts                              reader progress in localStorage (best effort)
```

## Commands

```bash
npm run dev            # http://localhost:3022
npm run build          # static export to ./out
npm run typecheck
npm run catalogs       # regenerate cross-site catalogs + check links (exit 1 on a broken link)
npm run check-shared   # components/mdx and CSS identical to apps/site
npm run i18n           # translation status
```

## Rules

- Brand "mlflow"; never PyCaret, GitHub or open source in user-facing text.
- Light mode only; Geist, lucide icons, no emojis, 375px usable.
- Lesson template, frontmatter and quiz format:
  `docs/superpowers/specs/2026-11-21-docs-learning-design.md` section 8.
- Numbers in examples are either computed (say how) or labelled illustrative.
- Diagrams: Tailwind token classes on SVG (`fill-accent-500`, `stroke-ink-300`),
  labels as props so translations can pass their own words.
