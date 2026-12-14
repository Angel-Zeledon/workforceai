# Task report: site (branch feat/studio-v2-site)

Commit: bf6048cf "feat(site): point CTAs at app.mlflow.es, mlflow.es metadata, site container"

## CTAs changed
- Hero "Get started" (was APP/signup) and "Sign in": now LOGIN_URL = ${NEXT_PUBLIC_APP_URL ?? https://app.mlflow.es}/login (apps/site/lib/app-url.ts).
- FinalCta "Get started" (was APP/signup): LOGIN_URL.
- SiteHeader "Get started" (was /docs install page, text arrow glyph): LOGIN_URL, lucide ArrowRight.
- Footer legal links keep APP_URL; default changed from localhost:3020 to https://app.mlflow.es.
- No pricing buttons, "Open Studio", "Try it" or mailto exist on the site; none invented.

## Brand/metadata
- New lib/site-url.ts (NEXT_PUBLIC_SITE_URL, default https://mlflow.es) used by layout metadataBase/og:url, robots, sitemap.
- Root-wide canonical "/" removed (it pointed every page at home); per-page canonicals added (home, blog, changelog, reference, docs, blog post, reference module).
- OG image footer text, docs/README/CLAUDE/AGENTS mentions, public/CNAME -> mlflow.es.

## Build
npm ci + npm run build in apps/site: success. out/index.html, 404.html, robots.txt, sitemap.xml present; built HTML has app.mlflow.es/login links, canonical https://mlflow.es/, 0 pycaret.org/localhost:3020 occurrences. Build is slow (~10 min) because sync-content runs griffe via uv.

## Docker
Files: infra/docker/Dockerfile.site, infra/docker/nginx.site.conf (+ .dockerignore excludes apps/site/.next and out). Context copies docs/revamp/release_notes_pycaret4.md and CHANGELOG.md (read by sync-content). The image build was NOT run: docker daemon not available here. In the container there is no uv, so the griffe step falls back to an empty api-tree ({}) and /reference will be empty; commit content/api-tree.json or add python/uv to the builder stage if that matters.

    docker build -f infra/docker/Dockerfile.site       --build-arg NEXT_PUBLIC_SITE_URL=https://mlflow.es       --build-arg NEXT_PUBLIC_APP_URL=https://app.mlflow.es       -t pycaret-site .
    docker run --rm -p 8080:8080 pycaret-site

## Release notes
One line appended to "Build and dependencies" under Session 2026-11-11 — Studio v2.
