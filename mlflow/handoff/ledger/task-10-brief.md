## Task 10: Site — product landing page

**Context.** `apps/site/` is the public Next.js 16 site (static export only —
read `apps/site/CLAUDE.md`; nothing may break `output: 'export'`). Its landing
`apps/site/app/page.tsx` currently sells the *Python library* ("Low-code
machine learning for Python"). The owner wants the landing to talk about the
**product**: the visual ML platform (control plane + Pipeline Studio).

**Do:**
1. Product name on the page: **PyCaret Studio** (the visual platform), built
   on the open-source **PyCaret** engine.
2. Rewrite `app/page.tsx` (split into section components under
   `app/(home)/sections/` as its header comment intends) in the Studio v2
   visual language (Global Constraints tokens, Geist via
   `@fontsource-variable/geist` + `@fontsource-variable/geist-mono` imported in
   `app/layout.tsx`, lucide icons — already a site dependency, no emojis, light
   page with dark-mode support if the site already supports dark). Remap the
   site's Tailwind `accent`/`ink` palettes to blue/zinc exactly as the web app
   (Global Constraints). Sections, in order:
   - **Hero:** eyebrow pill "Open source · Self-hosted"; H1 "Machine learning,
     built visually."; subline "Connect a dataset, decide how every column is
     transformed, train any algorithm you want — and compare, version and
     export the results. No code required."; primary CTA "Get started" →
     `${APP_URL}/signup`, secondary "Sign in" → `${APP_URL}/login`; background:
     a client-side canvas network animation (≈70 drifting points, lines between
     points closer than 120px, alpha `(1-d/120)*0.28`, colour `#2563eb`, points
     blue→cyan; static frame when `prefers-reduced-motion`).
     `APP_URL` = `process.env.NEXT_PUBLIC_APP_URL ?? 'http://localhost:3020'`.
   - **Product preview:** an HTML/CSS (not image) rendition of the Algorithms
     screen from the approved mockup
     (`docs/superpowers/specs/assets/2026-11-11-studio-v2-mockup.html`, step 1),
     inside a browser-window frame, scaled to fit, `aria-hidden` with a text
     alternative.
   - **How it works:** 4 numbered steps with icons — Connect your data ·
     Transform each column · Pick and tune algorithms · Compare, version and
     export.
   - **Features grid** — claim ONLY these (they exist in the product):
     upload CSV, Excel or Parquet; connect PostgreSQL, MySQL, SQL Server,
     Oracle, BigQuery or Snowflake; automatic dataset profile (column types,
     missing values, distributions, correlations, outliers); per-column
     transformations (scaling, encoding, imputation, PCA and more) chosen
     column by column; every algorithm of the engine for classification,
     regression, clustering, anomaly detection and time series, discovered
     automatically; every hyperparameter editable, or automatic defaults;
     train several algorithms at once and compare them on a leaderboard;
     versioned pipelines; export as a scikit-learn pipeline, Python script,
     Jupyter notebook or ONNX; deploy a model as a REST endpoint; self-hosted
     and open source — your data stays on your servers. Do NOT claim
     recommendations, leakage detection, AutoML magic, model counts or
     customer logos/testimonials.
   - **For developers:** short section keeping the existing library code
     sample (reuse `CodeBlock`) under "Prefer code? The same engine is a Python
     library." with a link to the docs.
   - **FAQ** (accordion with `<details>`): Is it free? (open source, self-host
     it) · Where is my data stored? (on your own server/database/object
     storage) · Do I need to know Python? (no; the code export is optional) ·
     Which algorithms are available? (all that the installed engine provides,
     per task).
   - **Final CTA** band with brand gradient and "Get started".
3. Footer (`components/SiteFooter.tsx`): add Terms · Privacy · Cookies links to
   `${APP_URL}/legal/terms|privacy|cookies` alongside existing links.
4. Update page metadata (title "PyCaret Studio — machine learning, built
   visually", description) and the OG image text if `opengraph-image.tsx`
   carries the old tagline.
5. Keep docs/blog/reference routes untouched and building.
6. Verify: `cd apps/site && npm install && npm run build` (static export
   succeeds) and `npm run lint` if the site has it. Check layout at 375px and
   1280px by reading the rendered HTML/CSS (no screenshots required).
7. New deps (`@fontsource-variable/geist`, `@fontsource-variable/geist-mono`
   for the site): put ADR text and release-notes entry text in the report
   (do not edit docs/revamp files).

**Depends on:** nothing (runs in parallel).
