# `apps/learn` — agent maintenance guide

learning.mymlflow.com: machine-learning theory and the data-science craft, in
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

app/courses/..., app/verify/, app/es/...     training courses (academy), thin wrappers
app/training/, app/capacitacion/             certification exam (exam/, examen/) and public
                                             certificate pages (certificate/, certificado/), en / es
content/courses/index.json                   course catalog order
content/courses/<id>/course.json             course metadata, modules, steps (en/es)
content/courses/<id>/<locale>/<module>/<step>.mdx  one file per step and locale (en is the source)
components/academy/                          CoursePages (server), CourseWidgets, ExamClient,
                                             CertificationBand, EmailCodeForm, SignInDialog,
                                             AccountButton, SignInLanding,
                                             CertificatesClient, VerifyClient, CertificateActions
lib/courses.ts                               course loader (build time, fs), fallback, step params
lib/course-links.ts                          course routes + view types (client-safe)
lib/academy.ts                               academy API client, learner session, course progress
lib/academy-i18n.ts                          academy UI strings
e2e/certification.mjs                        browser walk of the certification flow (see its header)
```

**The exam never depends on the modules** (owner's rule, modelled on StockAI):
modules are only for studying, progress is informative, and every page links
straight to the exam (`certificationHref`). `services/api/tests/test_academy_site.py`
fails when a page gates it, hides it or words it as the end of a course.

Courses format and API: `docs/superpowers/specs/2026-11-22-academy-design.md`
(sections 6 to 8). `NEXT_PUBLIC_ACADEMY_API` overrides the API base
(default `${NEXT_PUBLIC_APP_URL}/api/v1/academy`).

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

- Brand "mymlflow"; never PyCaret, GitHub or open source in user-facing text.
- Light mode only; Geist, lucide icons, no emojis, 375px usable.
- Lesson template, frontmatter and quiz format:
  `docs/superpowers/specs/2026-11-21-docs-learning-design.md` section 8.
- Numbers in examples are either computed (say how) or labelled illustrative.
- Diagrams: Tailwind token classes on SVG (`fill-accent-500`, `stroke-ink-300`),
  labels as props so translations can pass their own words.
