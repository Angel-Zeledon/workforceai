# Task INFRA report

Status: done. Branch feat/studio-v2-infra (worktree sv2-infra), one commit on base 7aa6e145. Not pushed.

## Changes
- docker-compose.prod.yml: removed minio + minio-bootstrap; local storage default (`PYCARET_STORAGE_BACKEND=local`, `PYCARET_ARTIFACT_DIR=/data/artifacts`, `artifacts` volume on api + worker); added `site` service (Dockerfile.site, NEXT_PUBLIC_* build args), `PYCARET_PUBLIC_BASE_URL`, CORS = app URL; caddy depends on site. The worker healthcheck (Redis ping + DB SELECT 1) already existed; kept, comment updated.
- S3 choice: no bundled object store. `docker-compose.s3.yml` override takes any S3-compatible endpoint via env (endpoint required, because an empty endpoint string is unsafe for boto). `docker manifest inspect` confirmed minio/minio is denied and quay.io/minio/minio:latest does not exist.
- Caddyfile: two hosts. Compose resolves PYCARET_APP_DOMAIN (fallback PYCARET_DOMAIN, then localhost); site defaults to the unroutable `http://site.invalid` (no cert requested).
- `docker-compose.shared-host.yml`: attaches web/site to an external proxy network (PYCARET_PROXY_NETWORK), aliases pycaret-web / pycaret-site; start named services to leave caddy out.
- Dockerfile.api verified: `mkdir -p /data/artifacts && chown -R pycaret:pycaret /data` before USER pycaret (uid 10001).
- Docs: .env.example (both), INSTALL.md, OPERATIONS.md, infra/README.md (new "Shared host" section), infra/helm/README.md.
- Helm: minio.enabled=false default, backend `s3`, externalS3 credentials wired, PUBLIC_BASE_URL + CORS, site-deployment.yaml (site.enabled, global.siteDomain), two-host ingress. Gap: no local-storage option in Helm (needs RWX volume shared by api/worker).
- Release notes: one line appended in the Studio v2 block (end of "Build and dependencies").

## Validation
- `docker compose config -q` with dummy env: base, +s3, +shared-host all pass; resolved values checked for custom and default domains.
- Not done: Caddy `validate` (Docker daemon not running), `helm lint/template` (helm not installed; YAML of values parsed with Python only), no docker build.
