# Site deploy report: mlflow.es from 81b14a7f

Status: DONE (live, verified).

- Build: git archive of apps/site @ 81b14a7f (first worktree attempt was disrupted by a machine-wide node kill / ENOTEMPTY), `npm ci && npm run build`, static export OK (routes: /, /_not-found, opengraph-image, robots, sitemap).
- Deploy: tar -> scp -> /opt/mlflow-es, site-out.prev kept, extracted to site-out.new, renamed into place (permissions a+rX).
- nginx restart WAS required: the bind mount follows the directory inode, so after the rename the container kept serving the old tree (site-out.prev). Ran `./dc.sh restart site` (only the site service). Short blip only.
- Verification after restart: / 200 with "mlflow", "$20,000", "Contact sales", zero PyCaret/GitHub matches; /favicon.svg, /favicon.ico, /brand/logo-tile.svg 200; /docs, /docs/, /blog, /blog/ 404; www.mlflow.es 308 -> https://mlflow.es/; app.mlflow.es/healthz 200; other containers (faro, workforceai, portfolio, mlflow-es web/api/worker) unchanged/healthy.
- Cleanup: site-out.prev removed after verification; local temp worktree removed. Nothing outside /opt/mlflow-es touched.
- Note: new export has no CNAME file (irrelevant for nginx). Future deploys: use `cp -a`/rsync into the existing dir or restart site after swapping.

## Hotfix c92a9af3

Status: DONE (live, verified). Landing is now light mode only (no dark prefers-color-scheme block; tailwind darkMode 'class').

- Build from `git archive c92a9af3 apps/site` in scratch dir, `npm ci` (no shared node_modules existed) + `npm run build`, static export OK.
- Deploy: tar -> scp -> site-out.new -> swap in /opt/mlflow-es, `./dc.sh restart site`, site-out.prev removed afterwards.
- Verified: https://mlflow.es 200 with "mlflow", "$20,000", "Contact sales", 0 PyCaret; served CSS (/_next/static/chunks/11ggxrg9vdmbd.css) has 0 `prefers-color-scheme:dark`; app.mlflow.es/healthz 200. Nothing outside /opt/mlflow-es touched.
