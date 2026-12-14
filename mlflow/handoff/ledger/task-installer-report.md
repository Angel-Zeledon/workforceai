# Task installer report

Branch feat/studio-v2-installer (commits 5163107e, then exec-bit commit on top). Nothing pushed; prod not touched.

## Delivered (infra/install/)
- install.sh: prereq checks (Linux, arch, Docker daemon, compose >= 2.20, openssl, RAM >= 4 GiB, disk >= 20 GiB, ports 80/443 unless our stack runs, DNS warning), flags + prompts, secrets via openssl into 0600 .env, idempotent re-run (secrets kept, no second admin), image source `--registry` or `--from-bundle` (.tar.gz or extracted dir; auto-detects when run from inside an extracted bundle), readiness wait on /readyz, admin bootstrap through POST /api/v1/setup/bootstrap executed inside the api container (password via stdin only), one-time password printed to stdout only (no log file; MLFLOW_ADMIN_PASSWORD env to supply own).
- templates/docker-compose.yml + Caddyfile: postgres, redis, migrate, api, worker, web, caddy (auto HTTPS, single domain); named volumes; artifacts volume gets uid 10001 ownership from the image (prod gotcha); same healthchecks / XFF hops=2 as prod; env mapped from MLFLOW_* to the unchanged PYCARET_* app settings.
- mlflowctl.sh (installed as <dir>/mlflowctl, symlinked in /usr/local/bin): status, logs, restart, upgrade (backup, pull|load, migrate service, restart, env rollback on pull/migrate failure), backup (single .tar: pg_dump -Fc + artifacts tgz, retention --keep, optional --include-env), restore (confirmation + safety backup), uninstall [--purge] with confirmation.
- make-bundle.sh: git archive of a ref, builds api/web images, docker save with postgres/redis/caddy, installer, manifest.env, images.sha256, versioned tar.gz + SHA256SUMS; optional --push.
- docs/install/README.md (customer-facing, no vendor-internal names); release-notes entry under Studio v2 "Build and dependencies".

## Verification
- shellcheck 0.11.0 (via uvx shellcheck-py) clean at -S style on all scripts incl. tests.
- infra/install/tests/run.sh: 61 passed, 0 failed on Git Bash (validation, arg parsing, secret generation, env render idempotency, `docker compose config` on the rendered compose incl. missing-secret refusal). Windows openssl emits CRLF; gen_hex/gen_fernet strip it.
- NOT run: a real install, make-bundle image builds, upgrade/backup/restore against live containers (low-memory machine, no Linux host). These need one pass on a throwaway Linux VM before shipping. Specific unverified points: bootstrap via in-container urllib (no X-Forwarded-For with TRUST_FORWARDED_FOR=true), `pg_restore --clean` on a fresh DB, restore's `find -delete` of artifacts as uid 10001.

## Open vendor decisions
1. Registry: default `registry.mlflow.es/mlflow` is a PLACEHOLDER (lib.sh MLFLOW_DEFAULT_REGISTRY; marked TODO in lib.sh and docs). Image names expected: <ns>/api:<ver>, <ns>/web:<ver>. Credentials / pull-token delivery unspecified.
2. License key: no license enforcement exists in the installer or the stack; need a decision (env var MLFLOW_LICENSE_KEY checked by api? signed file?) and where the installer would take it (`--license`).
3. Distribution of the installer itself (customer tarball per release vs bundle only); registry-mode upgrades keep the installed compose file, so compose changes need a new installer package re-run with --force.
4. Third-party images (postgres/redis/caddy) are pulled from Docker Hub in registry mode; consider mirroring into the vendor registry and pinning digests.
5. Backups are local only; off-host copy is the customer's job (documented). S3 artifact storage and "behind existing proxy" mode are not in the installer (prod shared-host override exists in infra/docker).
6. Multi-arch: bundles are per-arch (amd64/arm64); decide the release matrix.
