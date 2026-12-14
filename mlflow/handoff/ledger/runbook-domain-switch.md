# Runbook: browser hosts mlflow.es -> mymlflow.com

Prepared 2026-12-07 by DOMAIN-PREP. Everything marked **[READ]** was read on the VPS or in branch
`feat/studio-v2-domain` (4d5a88c9) today. **[UNVERIFIED]** = inferred, not tested. Nothing in this
document has been executed.

Decisions (owner): primary hosts `mymlflow.com`, `app.mymlflow.com`, `learning.mymlflow.com`,
`notebooks.mymlflow.com`. E-mail addresses stay `@mlflow.es` (SMTP user/from `no-reply@mlflow.es`,
`sales@mlflow.es`). Google OAuth redirect for app.mymlflow.com added by owner. ONVO webhook already
points at app.mymlflow.com. Phase C = 301 for browser traffic on the mlflow.es hosts; `app.mlflow.es`
keeps serving `/api`, `/mcp` etc.

Phases: A (DNS + Caddy blocks for mymlflow.com) is DONE. B = deploy code/env/site/learn (below).
C = redirects (below). Do B and verify before C.

## 1. Current ingress [READ]

- Proxy: shared `faro-caddy-1` (image `caddy:2-alpine`, Caddy v2.11.4), owned by StockAI. Its
  Caddyfile is `/opt/stockai/deploy/Caddyfile.split`, which has `import /etc/caddy/extra/*.caddy`.
  `/etc/caddy/extra` = host dir `/opt/workforceai/caddy` (files: `angelzeledon.caddy`, `mlflow.caddy`,
  `workforceai.caddy`). Do not touch the other files or other tenants' containers.
- Our file: `/opt/workforceai/caddy/mlflow.caddy`. TLS: automatic Let's Encrypt via Caddy, HSTS
  `max-age=31536000` header per site. Upstreams over docker network `mlflow-edge` (aliases
  `mlflow-es-site`, `mlflow-es-web`, `mlflow-es-learn`, `mlflow-notebooks`, all :8080;
  `ensure-edge.sh` cron re-attaches caddy to the network).
- Blocks today (both families present, identical upstreams):

| Host | Upstream |
|---|---|
| `mlflow.es`, `www.mlflow.es` (www -> 308 to apex) | `mlflow-es-site:8080` |
| `app.mlflow.es` | `mlflow-es-web:8080` (`flush_interval -1`) |
| `learning.mlflow.es` | `mlflow-es-learn:8080` |
| `notebooks.mlflow.es` | `mlflow-notebooks:8080` |
| `mymlflow.com`, `www.mymlflow.com` | `mlflow-es-site:8080` |
| `app.mymlflow.com` | `mlflow-es-web:8080` |
| `learning.mymlflow.com` | `mlflow-es-learn:8080` |
| `notebooks.mymlflow.com` | `mlflow-notebooks:8080` |

- `mlflow-es-web` is nginx (`infra/docker/nginx.ui.conf`) serving the SPA and proxying to `api:8020`:
  `/api/`, `/llm/v1/`, `= /mcp`, `= /mcp/` (internal rewrite), `/s/`, `/p/<token>.csv`, `/f/`,
  `/healthz`, `/.well-known/oauth-*` (404). It proxies with `Host $host`, so the API sees whichever
  host the client used (matters for MCP host check, below).
- Backups exist: `/opt/mlflow-es/mlflow.caddy.pre-mymlflow` (pre phase A). Take a new one before every edit.
- Current probe: `curl -s -o /dev/null -w '%{http_code}' -X POST https://app.mlflow.es/api/v1/billing/onvo/webhook` -> 401 today [READ].

## 2. Where the origin settings live [READ]

Prod env is NOT in the repo's compose; it is `/opt/mlflow-es/compose.yml` (anchor `x-backend-env`,
shared by api/worker/worker-share/migrate), `/opt/mlflow-es/billing.env` (`env_file` for api/worker),
`/opt/mlflow-es/.env` and the `notebooks` service block. Current values:

| Setting (env var) | Where | Current | New |
|---|---|---|---|
| `PYCARET_PUBLIC_BASE_URL` | compose.yml x-backend-env | `https://app.mlflow.es` | `https://app.mymlflow.com` |
| `PYCARET_PUBLIC_URL` | compose.yml x-backend-env | `https://app.mlflow.es` | `https://app.mymlflow.com` |
| `PYCARET_CORS_ORIGINS` (api service env) | compose.yml api `environment` (line ~82) | `["https://app.mlflow.es"]` | `["https://app.mymlflow.com","https://app.mlflow.es"]` (keep old one until phase C is stable, then drop) |
| `PYCARET_NOTEBOOK_ORIGIN` | `/opt/mlflow-es/billing.env` | `https://notebooks.mlflow.es` | `https://notebooks.mymlflow.com` |
| `APP_ORIGIN` (notebooks container; CSP frame-ancestors + bridge) | compose.yml `notebooks` service | `https://app.mlflow.es` | `https://app.mymlflow.com` |
| `PYCARET_DOMAIN` | `/opt/mlflow-es/.env` | `mlflow.es` | `mymlflow.com` (not referenced by compose.yml; cosmetic) |
| `PYCARET_MCP_ALLOWED_HOSTS` | NEW, x-backend-env | unset | `app.mlflow.es` (see risk R2) |
| `PYCARET_CONTACT_CORS_ORIGINS` | NEW, x-backend-env | unset (code default in config.py: `https://mymlflow.com`, `https://www.mymlflow.com`) | `["https://mymlflow.com","https://www.mymlflow.com","https://mlflow.es","https://www.mlflow.es"]` during transition (the old landing keeps working until the site is rebuilt); drop the mlflow.es entries after phase C |
| `PYCARET_ACADEMY_SITE_URL` | NEW, x-backend-env | unset (code default `https://learning.mymlflow.com`) | leave unset (default is already right) |
| `PYCARET_ACADEMY_CORS_ORIGINS` | NEW, x-backend-env | unset (code default `["https://learning.mymlflow.com"]`) | `["https://learning.mymlflow.com","https://learning.mlflow.es"]` during transition |

Unchanged on purpose: `PYCARET_SALES_EMAIL=sales@mlflow.es`, `PYCARET_SMTP_USERNAME`/`PYCARET_SMTP_FROM=no-reply@mlflow.es`,
`PYCARET_SMTP_HOST`. The Google redirect URI is derived, not configured: `<PUBLIC_BASE_URL>/api/v1/auth/google/callback`
(config.py ~l.774), so it becomes `https://app.mymlflow.com/api/v1/auth/google/callback` as soon as PUBLIC_BASE_URL changes
(owner already registered it, per the brief). Same derivation for billing success/return URLs (`_web_base_url`),
share/form/CSV links (`/s/`, `/f/`, `/p/`), the Excel add-in manifest and deployment URLs: all follow PUBLIC_BASE_URL/PUBLIC_URL.

Already hardcoded in the branch (no env needed): `app_name=mymlflow`, contact CORS default, academy defaults.
Other origin-like settings in config.py that are NOT set in prod and need no change: `mcp_allowed_origins`
(browser Origin allowlist for /mcp; non-browser clients send none), `signup_blocked_email_domains`.
ONVO webhook has no URL setting (the secret `PYCARET_ONVO_WEBHOOK_SECRET` is in billing.env and is host independent).

## 3. Phase B: deploy the code, env, site and learn

Do at a quiet time (VPS has 4 shared CPUs; StockAI trains on it; tests are limited to one lane). Run all
as root on the VPS. Pre-flight: no test lane running (`ls /opt/mlflow-es/q`; `docker ps | grep mlflow-py`).

### B1. Build images from 4d5a88c9 (code + renamed UI/site)

```bash
# on the PC, from the worktree of feat/studio-v2-domain
git -C C:/Users/Jahir/Documents/mymlflow/pycaret/.worktrees/sv2-domain archive --format=tar.gz 4d5a88c9 -o /tmp/src-4d5a88c9.tgz
scp -i ~/.ssh/mlflow_es_ed25519 /tmp/src-4d5a88c9.tgz root@179.236.228.223:/opt/mlflow-es/

# on the VPS
cd /opt/mlflow-es && mkdir src-4d5a88c9 && tar xzf src-4d5a88c9.tgz -C src-4d5a88c9
cd src-4d5a88c9
docker build -f infra/docker/Dockerfile.api -t pycaret-api:rc-4d5a88c9 .
docker build -f infra/docker/Dockerfile.ui  -t pycaret-web:rc-4d5a88c9 .
```

Rehearse migrations on a scratch DB restored from the backup (see the memory deploy recipe) if the diff
vs 2b5700de contains migrations: `git diff --stat 2b5700de 4d5a88c9 -- services/api/alembic` (UNVERIFIED whether it does;
the merge report lists only renames plus 500fd5da and 2b5700de, which are already in prod, so likely none).

### B2. Edit compose.yml and billing.env (backups first)

```bash
cd /opt/mlflow-es
cp compose.yml compose.yml.pre-domain
cp billing.env billing.env.pre-domain
cp .env .env.pre-domain

# x-backend-env: base URLs
sed -i 's#^\(  PYCARET_PUBLIC_BASE_URL: \).*#\1https://app.mymlflow.com#; s#^\(  PYCARET_PUBLIC_URL: \).*#\1https://app.mymlflow.com#' compose.yml
# api CORS
sed -i "s#PYCARET_CORS_ORIGINS: '\[\"https://app.mlflow.es\"\]'#PYCARET_CORS_ORIGINS: '[\"https://app.mymlflow.com\",\"https://app.mlflow.es\"]'#" compose.yml
# notebooks container
sed -i 's#^\(      APP_ORIGIN: \).*#\1https://app.mymlflow.com#' compose.yml
# new keys appended to x-backend-env (after PYCARET_SMTP_FROM line)
sed -i '/^  PYCARET_SMTP_FROM: /a\
  PYCARET_MCP_ALLOWED_HOSTS: app.mlflow.es\
  PYCARET_CONTACT_CORS_ORIGINS: '"'"'["https://mymlflow.com","https://www.mymlflow.com","https://mlflow.es","https://www.mlflow.es"]'"'"'\
  PYCARET_ACADEMY_CORS_ORIGINS: '"'"'["https://learning.mymlflow.com","https://learning.mlflow.es"]'"'"'' compose.yml
# notebook origin + domain
sed -i 's#^PYCARET_NOTEBOOK_ORIGIN=.*#PYCARET_NOTEBOOK_ORIGIN=https://notebooks.mymlflow.com#' billing.env
sed -i 's#^PYCARET_DOMAIN=.*#PYCARET_DOMAIN=mymlflow.com#' .env

diff compose.yml.pre-domain compose.yml; diff billing.env.pre-domain billing.env
./dc.sh config -q && echo compose-ok
```

Check by eye that the three inserted lines are inside `x-backend-env` with two-space indent (the sed `a` text is
UNVERIFIED against the exact file; the `diff` is the check). Note `x-backend-env` is a YAML anchor, so the new keys reach
api, worker, worker-share and migrate. If the api service has its own `environment:` that merges `<<: *backend-env`, the
CORS line stays api-only (that is how line ~82 is today).

### B3. Deploy

```bash
cd /opt/mlflow-es
./deploy-full.sh 4d5a88c9 src-4d5a88c9       # backup.sh, tags prev-2b5700de + keep- containers, up -d migrate api worker worker-share web, waits for healthy
./dc.sh up -d notebooks                        # recreates notebooks with new APP_ORIGIN (compose picks the change up)
docker exec mlflow-es-api-1 env | grep -E "PUBLIC|CORS|NOTEBOOK|MCP_ALLOWED"
docker exec mlflow-es-notebooks-1 env | grep APP_ORIGIN
```

`deploy-full.sh` brings up the full compose, so the env changes are applied in the same step. Do not print the
whole env of the api container (it contains the DB password).

### B4. Rebuild site and learn (static export, baked at build time)

Defaults in `Dockerfile.site`/`Dockerfile.learn` on this branch already are mymlflow.com
(`NEXT_PUBLIC_SITE_URL=https://mymlflow.com`, `NEXT_PUBLIC_APP_URL=https://app.mymlflow.com`,
`NEXT_PUBLIC_LEARN_URL=https://learning.mymlflow.com`); pass them explicitly anyway.
Memory note says learn is built "with `--webpack`": UNVERIFIED how that is passed (probably set in the Dockerfile/package script already;
check `grep -n webpack infra/docker/Dockerfile.learn apps/learn/package.json` before building). The merge report says the OG/Wordmark
TSX edits were NOT type-checked, so a build failure here is possible: if it fails, the old `site-out` keeps serving, nothing is lost.

```bash
cd /opt/mlflow-es/src-4d5a88c9
A="--build-arg NEXT_PUBLIC_SITE_URL=https://mymlflow.com --build-arg NEXT_PUBLIC_APP_URL=https://app.mymlflow.com --build-arg NEXT_PUBLIC_LEARN_URL=https://learning.mymlflow.com"
docker build -f infra/docker/Dockerfile.site  $A -t mlflow-site:rc-4d5a88c9  .
docker build -f infra/docker/Dockerfile.learn $A -t mlflow-learn:rc-4d5a88c9 .

cd /opt/mlflow-es
for t in site learn; do
  rm -rf $t-new && mkdir $t-new
  c=$(docker create mlflow-$t:rc-4d5a88c9)
  docker cp $c:/usr/share/nginx/html/. $t-new/
  docker rm $c
done
# sanity: nothing should point to the old host except e-mail addresses
grep -rho "https\?://[a-z.]*mlflow\.es[^\"' )<]*" site-new learn-new | sort | uniq -c | sort -rn | head
# swap (keep previous for rollback); containers read the bind mount live, no restart needed
rm -rf site-out.prev learn-out.prev
mv site-out site-out.prev   && mv site-new  site-out
mv learn-out learn-out.prev && mv learn-new learn-out
docker exec mlflow-es-site-1 wget -qO- http://127.0.0.1:8080/robots.txt
docker exec mlflow-es-learn-1 wget -qO- http://127.0.0.1:8080/sitemap.xml | head -5
```

Note: the 2026-12-06 hot-patched `sitemap.xml/robots.txt` in site-out and learn-out are replaced by this rebuild.
If `nginx` caches inodes after `mv` of the mount source, `./dc.sh restart site learn` (cheap, static containers).

### B5. Healthcheck cron (otherwise phase C pages the owner)

`/opt/mlflow-es/ops/healthcheck.sh` defaults `HC_APP_URL=https://app.mlflow.es`, `HC_SITE_URL=https://mlflow.es`,
`HC_APP_HOST=app.mlflow.es`, `HC_SITE_HOST=mlflow.es`, `ALERT_EMAIL=sales@mlflow.es` [READ]. After phase C the site URL answers 301.
Point the cron at the new hosts (alert mailbox stays on mlflow.es):

```bash
crontab -l > /root/crontab.pre-domain
crontab -l | sed 's#^\(\*/5 \* \* \* \* \)/opt/mlflow-es/ops/healthcheck.sh#\1HC_APP_URL=https://app.mymlflow.com HC_SITE_URL=https://mymlflow.com HC_APP_HOST=app.mymlflow.com HC_SITE_HOST=mymlflow.com /opt/mlflow-es/ops/healthcheck.sh#' | crontab -
crontab -l | grep healthcheck
```

(UNVERIFIED: how the script uses the *_HOST variables, e.g. as a `--resolve`/Host header; read lines 20-60 of the script
before applying and confirm the env-var override pattern `${HC_...:-default}` is honoured; it is for the four named above.)

### B6. Phase B verification: see section 5 (V1-V9), run against the mymlflow.com hosts.

## 4. Phase C: Caddy redirects

Goal: GET/HEAD browser traffic on the old hosts 301 to the same path on the new host. `app.mlflow.es` keeps
proxying API/machine paths. Redirect only GET and HEAD so a POST is never turned into a GET.

Kept on app.mlflow.es (no redirect): `/api/*` (REST, tracking, public share/form data, Google callback, **ONVO webhook**),
`/mcp` and `/mcp/`, `/llm/*` (LLM gateway for API clients), `/p/*` (published CSV URLs already embedded in
Google Sheets `IMPORTDATA`; Sheets follows redirects poorly, keep serving), `/healthz`, `/.well-known/*`.
Everything else (SPA routes, `/s/<token>`, `/f/<token>`, assets) is redirected.

```bash
cd /opt/workforceai/caddy
cp mlflow.caddy /opt/mlflow-es/mlflow.caddy.pre-phaseC     # backup (also keep a copy next to the live file's other backups)
```

Diff to `/opt/workforceai/caddy/mlflow.caddy` (only the four old-host blocks change; the mymlflow.com blocks are untouched):

```diff
-mlflow.es, www.mlflow.es {
-	encode zstd gzip
-	header Strict-Transport-Security "max-age=31536000"
-
-	@www host www.mlflow.es
-	redir @www https://mlflow.es{uri} 308
-
-	reverse_proxy mlflow-es-site:8080
-}
+mlflow.es, www.mlflow.es {
+	header Strict-Transport-Security "max-age=31536000"
+	redir https://mymlflow.com{uri} 301
+}

 app.mlflow.es {
 	encode zstd gzip
 	header Strict-Transport-Security "max-age=31536000"

+	# Browser GET/HEAD -> new host. API, MCP, LLM gateway, published CSVs,
+	# health and well-known paths keep being served here (webhooks, API/MCP clients).
+	@legacy_browser {
+		method GET HEAD
+		not path /api/* /mcp /mcp/ /llm/* /p/* /healthz /.well-known/*
+	}
+	redir @legacy_browser https://app.mymlflow.com{uri} 301
+
 	reverse_proxy mlflow-es-web:8080 {
 		flush_interval -1
 	}
 }

-learning.mlflow.es {
-	encode zstd gzip
-	header Strict-Transport-Security "max-age=31536000"
-
-	reverse_proxy mlflow-es-learn:8080
-}
+learning.mlflow.es {
+	header Strict-Transport-Security "max-age=31536000"
+	redir https://learning.mymlflow.com{uri} 301
+}

-notebooks.mlflow.es {
-	encode zstd gzip
-	header Strict-Transport-Security "max-age=31536000"
-
-	reverse_proxy mlflow-notebooks:8080
-}
+notebooks.mlflow.es {
+	header Strict-Transport-Security "max-age=31536000"
+	redir https://notebooks.mymlflow.com{uri} 301
+}
```

Notes on the config:
- `redir` runs before `reverse_proxy` in Caddy's directive order, so no `route {}` wrapper is needed.
- `redir` default status would be 302; the explicit `301` is required. `Caddyfile.mymlflow.example` in the repo uses `permanent` (301) and
  redirects ALL of app.mlflow.es; do not copy that block for app.mlflow.es, it would break API/MCP/webhook clients.
- HSTS stays on the old hosts so browsers keep using https for the redirect.
- `www.mlflow.es` now goes straight to `mymlflow.com` (one hop).
- notebooks.mlflow.es redirect: an old notebook iframe would be blocked anyway after APP_ORIGIN changed; harmless.

Apply (shared Caddy: validate first, reload gracefully, never restart):

```bash
docker exec faro-caddy-1 caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker exec faro-caddy-1 caddy reload   --config /etc/caddy/Caddyfile --adapter caddyfile
docker logs --since 1m faro-caddy-1 2>&1 | tail -5
```

If validate fails, restore the backup and do not reload (validate runs against the on-disk file, which Caddy
already reads live; a failed reload keeps the old config running, but fix the file immediately because the next unrelated
reload by the StockAI/WorkforceAI deploy would pick up your broken file and could affect their sites).
Do the edit in a copy first (`cp mlflow.caddy /tmp/mlflow.caddy.new`, edit, then `cp` over) to keep that window to seconds.

## 5. Verification checklist

Replace `$K` with a real API key (`mlk_...`); never paste it in chat or logs.

Phase B (after B3-B4), against the new hosts:

1. V1 hosts and certs: `for h in mymlflow.com www.mymlflow.com app.mymlflow.com learning.mymlflow.com notebooks.mymlflow.com; do printf "%s " $h; curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://$h/; done`
   Expect 200 (www: 308 to apex). `echo | openssl s_client -servername app.mymlflow.com -connect app.mymlflow.com:443 2>/dev/null | openssl x509 -noout -dates -subject`.
2. V2 API up and healthy: `curl -s https://app.mymlflow.com/healthz` and `curl -s https://app.mymlflow.com/api/v1/auth/config` (path UNVERIFIED; any public GET under /api/v1 will do).
3. V3 CORS: `curl -s -i -H 'Origin: https://app.mymlflow.com' https://app.mymlflow.com/api/v1/healthz | grep -i access-control-allow-origin` expects the origin echoed (credentials header per app config);
   with `Origin: https://evil.example` expect none. Contact form CORS: `curl -s -i -X OPTIONS https://app.mymlflow.com/api/v1/public/contact -H 'Origin: https://mymlflow.com' -H 'Access-Control-Request-Method: POST'`.
4. V4 Google login (manual, browser): open https://app.mymlflow.com, "Continue with Google", must land back on `https://app.mymlflow.com/...` signed in. Check the redirect URI the app sends:
   `curl -s -o /dev/null -D- https://app.mymlflow.com/api/v1/auth/google/start | grep -i location` (path UNVERIFIED; the Location must contain
   `redirect_uri=https%3A%2F%2Fapp.mymlflow.com%2Fapi%2Fv1%2Fauth%2Fgoogle%2Fcallback`). Google console error `redirect_uri_mismatch` = owner's URI not saved / wrong project (633348883754).
5. V5 ONVO webhook probe (do both hosts; no secret must give 401, never 503):
   `curl -s -o /dev/null -w '%{http_code}\n' -X POST https://app.mymlflow.com/api/v1/billing/onvo/webhook -H 'content-type: application/json' -d '{}'` -> 401.
   Valid secret: read it on the VPS without printing in chat history (`S=$(grep ^PYCARET_ONVO_WEBHOOK_SECRET /opt/mlflow-es/billing.env | cut -d= -f2-)`) and
   `curl -s -o /dev/null -w '%{http_code}\n' -X POST https://app.mymlflow.com/api/v1/billing/onvo/webhook -H "X-Webhook-Secret: $S" -H 'content-type: application/json' -d '{"type":"ping"}'`
   -> expect 200 (an unknown event type is "ignored"; if 4xx on payload shape, 401 vs not-401 is the check that matters; do not send a real payment event).
   Then ask the owner to send ONVO's "test webhook" from the dashboard and look at `docker logs --since 5m mlflow-es-api-1 | grep -i onvo`.
6. V6 MCP: `curl -s -i -X POST https://app.mymlflow.com/mcp -H 'content-type: application/json' -H 'accept: application/json, text/event-stream' -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"probe","version":"0"}}}'`
   -> without key expect 401 (not 421 / 403 / 404). With `-H "Authorization: Bearer $K"` expect 200 and an `mcp-session-id` header or SSE body. Repeat against `https://app.mlflow.es/mcp` (must also work: needs `PYCARET_MCP_ALLOWED_HOSTS=app.mlflow.es`; 421 means the Host check rejected it).
7. V7 Notebooks embed: open a notebook in the app; devtools shows the iframe from `https://notebooks.mymlflow.com` and no CSP `frame-ancestors` error.
   `curl -sI https://notebooks.mymlflow.com/ | grep -i content-security-policy` must contain `frame-ancestors https://app.mymlflow.com`.
8. V8 Links built by the API: create a share link / public form and confirm the URL starts with `https://app.mymlflow.com/`; trigger "forgot password" and check the e-mail link host (sender still `no-reply@mlflow.es`).
   Billing: open checkout; the Stripe/ONVO return URL must be on app.mymlflow.com.
9. V9 Site and learn: `curl -s https://mymlflow.com/robots.txt https://mymlflow.com/sitemap.xml | head`, `curl -s https://mymlflow.com/ | grep -o 'https://[a-z.]*mlflow\.[a-z]*' | sort | uniq -c`
   (no `mlflow.es` except e-mail addresses), the contact form on https://mymlflow.com sends OK, the "Open app" CTA goes to app.mymlflow.com, learn sitemap host is learning.mymlflow.com.

Phase C (after the Caddy reload):

10. C1 browser redirects: `for u in https://mlflow.es/ https://www.mlflow.es/pricing https://learning.mlflow.es/es/ https://notebooks.mlflow.es/ https://app.mlflow.es/ https://app.mlflow.es/workspaces/abc/billing?x=1 https://app.mlflow.es/s/tok; do curl -s -o /dev/null -w "%{http_code} -> %{redirect_url}\n" $u; done`
    expect `301 -> https://<new host><same path+query>`.
11. C2 machine paths still served (no redirect): `curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://app.mlflow.es/healthz` (200),
    `.../api/v1/...` with and without key (401/200, never 301), `POST https://app.mlflow.es/api/v1/billing/onvo/webhook` (401, never 301/302),
    `POST https://app.mlflow.es/mcp` as V6, `https://app.mlflow.es/p/x.csv` (404 from the API, not 301), `https://app.mlflow.es/llm/v1/models` (401/404 from the app, not 301).
12. C3 `HEAD`/`GET` vs `POST` on a browser path: `curl -s -o /dev/null -w '%{http_code}\n' -X POST https://app.mlflow.es/` must not be 301 (falls through to the SPA).
13. C4 SDK/MCP clients: run the Python SDK and the MCP client once against `https://app.mlflow.es` with the real key (existing user configs point there).
14. C5 healthcheck: `/opt/mlflow-es/ops/healthcheck.sh; tail -3 /opt/mlflow-es/ops/healthcheck.log` shows OK (no alert e-mail).
15. C6 Google login from the old host: open `https://app.mlflow.es` in a browser, it must redirect to app.mymlflow.com, then log in.

## 6. Rollback

Config only, in order of blast radius (all reversible within a minute; images/volumes are untouched):

- **Phase C (redirects):** `cp /opt/mlflow-es/mlflow.caddy.pre-phaseC /opt/workforceai/caddy/mlflow.caddy && docker exec faro-caddy-1 caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile && docker exec faro-caddy-1 caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile`. Browsers cache 301s hard: the old hosts will keep redirecting in browsers that already followed them. Mitigation: use 302 first (change `301` to `302` in the 4 redirects, run C1-C6 for a day, then switch to 301). Recommended.
- **Phase B env:** `cd /opt/mlflow-es && cp compose.yml.pre-domain compose.yml && cp billing.env.pre-domain billing.env && cp .env.pre-domain .env && ./dc.sh up -d api worker worker-share notebooks`. This restores the mlflow.es PUBLIC_BASE_URL; new-host links already e-mailed or shared keep working because both host families route to the same containers. Google login on app.mymlflow.com stops working after this (redirect URI is derived), it still works on app.mlflow.es.
- **Code image:** `docker tag pycaret-api:prev-2b5700de pycaret-api:studio-v2; docker tag pycaret-web:prev-2b5700de pycaret-web:studio-v2; echo 2b5700de > DEPLOYED_COMMIT; ./dc.sh up -d migrate api worker worker-share web` (`deploy-full.sh` creates `prev-<sha>` tags and `keep-pycaret-*-prev-2b5700de` pin containers so the nightly image prune does not delete them). Only roll back migrations from a backup if 4d5a88c9 added any (`/opt/mlflow-es/RESTORE.md`); the pre-deploy `backup.sh` run by deploy-full.sh is the restore point.
- **Site / learn:** `cd /opt/mlflow-es && mv site-out site-out.bad && mv site-out.prev site-out` (same for learn-out). Instant.
- **Healthcheck cron:** `crontab /root/crontab.pre-domain`.
- Old mlflow.es hosts never lose their Caddy blocks before phase C, so before phase C a rollback is purely env/images.

## 7. Risks and unverified points

- R1 **Sessions/logins**: browser state (tokens, cookies, localStorage) is per origin. Users signed in on app.mlflow.es will have to sign in again on app.mymlflow.com (UNVERIFIED how the web client stores the token, `apps/web` auth storage not inspected). API keys are unaffected.
- R2 **MCP host check**: `app.py::_mcp_allowed_hosts` allows only the hosts of PUBLIC_BASE_URL/PUBLIC_URL plus `PYCARET_MCP_ALLOWED_HOSTS`. After PUBLIC_BASE_URL moves, `Host: app.mlflow.es` gets 421 unless `PYCARET_MCP_ALLOWED_HOSTS=app.mlflow.es` is set (it is in B2). This is the most likely way to break existing MCP clients. Whether the env value should be bare host or `host:*` follows the `name:*` pattern in the config comment; bare host without port is expected for 443 (UNVERIFIED, V6 against app.mlflow.es is the test).
- R3 **Old links**: public form/share/CSV URLs already issued use `app.mlflow.es`. `/s/` and `/f/` get redirected (fine for browsers); `/p/*.csv` is deliberately not redirected. Forms embedded on third-party pages posting to `https://app.mlflow.es/api/v1/public/forms/...` keep working because `/api` is not redirected, but their CORS comes from the API's rules for public data (UNVERIFIED if it checks Origin against `PYCARET_CORS_ORIGINS`; the old origin entry is kept in B2 for that reason).
- R4 **ONVO**: webhook is host independent, the probe in V5 must be done on both hosts. ONVO checkout return URLs are built from PUBLIC_BASE_URL, so a checkout started before the switch returns to app.mlflow.es (redirects to the new host; fine).
- R5 **Shared Caddy**: one bad edit of `mlflow.caddy` is read by StockAI/WorkforceAI reloads too. Validate before reload, edit via a copy.
- R6 **Notebooks**: `APP_ORIGIN` is a single origin; once it changes, only app.mymlflow.com can frame notebooks. Browsers on app.mlflow.es are redirected in phase C, but between B3 and C there is a window where app.mlflow.es (still HTML-served) cannot embed notebooks. Keep that window short (do C right after B verification).
- R7 **Builds not verified**: site/learn TSX edits (OG, Wordmark) were never type-checked or built (merge report); VPS test totals for 4d5a88c9 are in progress.md (ci green 2071 vitest, py all passed, c8-domain runs), but the Docker image builds of api/web/site/learn from 4d5a88c9 were NOT done. Build first, deploy only on success.
- R8 **Email deliverability**: unchanged (stay on mlflow.es). mymlflow.com has no MX and SPF `-all` (memory note); the Reply-To/From must not be changed to @mymlflow.com until the mailbox + SPF/DKIM exist.
- R9 **SEO**: 301 plus the new sitemap; Search Console property for mymlflow.com must be created by the owner (outside this runbook).
- R10 Not verified in this prep: the exact `api` service `environment` block (compose.yml lines 60-100 were not printed in full), the `sed` insertion into `x-backend-env`, auth endpoint paths used in V2/V4, the healthcheck script's use of host variables, whether 4d5a88c9 includes migrations, how `--webpack` is applied to the learn build.
- Security note from this prep: reading the api container env on the VPS printed the DB URL with its password into this session's output. The password was not copied anywhere in this document; consider it exposed to the session transcript only.
