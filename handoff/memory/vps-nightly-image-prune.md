---
name: vps-nightly-image-prune
description: The shared VPS deletes unused Docker images older than 24h every night; pin test and rollback images with stopped containers
metadata:
  node_type: memory
  type: project
  originSessionId: 256464ce-cc18-4353-9afa-f111f225c708
  modified: 2026-12-01T15:36:47.983Z
---

The shared VPS (179.236.228.223) has `/etc/cron.d/docker-image-prune`: `42 1 * * * docker image prune -af --filter until=24h` (server-wide, created 2026-09-30, not ours — don't edit it). It deletes our test images (mlflow-pytest:base, mlflow-pw:base, node:22) and rollback images (pycaret-*:prev-*) once they are a day old and unused.

**Why:** found 2026-12-01 when all VPS test runs failed with "Unable to find image mlflow-pytest:base"; earlier "someone pruned images" incidents were this cron.

**How to apply:** keep a stopped container per image to pin it: `docker create --name keep-<img> --label mlflow-es.keep=1 <img> true`. After every deploy, pin the new `prev-<sha>` api/web images (and the notebooks image) the same way and remove the keep- containers of older prev images. Rebuild test images from `/opt/mlflow-es/pytest-img` and `pw-img` if missing. See [[prod-mlflow-es]].
