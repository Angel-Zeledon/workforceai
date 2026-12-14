# learning.mymlflow.com — deploy notes (not deployed yet)

The learning site is `apps/learn`, a static Next.js export served by nginx
exactly like the landing (`apps/site`). Image: `infra/docker/Dockerfile.learn`
(reuses `nginx.site.conf`, listens on 8080, `/healthz`).

## 1. DNS

Add an **A record** in the Hostinger DNS zone of `mymlflow.com`:

| Type | Name | Value | TTL |
|---|---|---|---|
| A | `learning` | `179.236.228.223` | default |

Caddy can only obtain the certificate once this resolves.

## 2. Repo compose (bundled Caddy)

`infra/docker/docker-compose.prod.yml` now has a `learn` service and the
bundled `Caddyfile` routes `PYCARET_LEARN_DOMAIN` to `learn:8080`. Set in
`infra/docker/.env`:

```ini
PYCARET_LEARN_DOMAIN=learning.mymlflow.com
```

Behind an existing proxy (`docker-compose.shared-host.yml`) the service joins
the proxy network with the alias `pycaret-learn:8080`.

## 3. Production VPS (shared faro-caddy)

Production does not use the repo compose verbatim: `/opt/mlflow-es/compose.yml`
is standalone and the shared `faro-caddy-1` serves
`/opt/workforceai/caddy/mlflow.caddy` over the `mlflow-edge` network, where
the landing is reachable as `mlflow-es-site:8080`.

Add a `learn` service next to `site` in `/opt/mlflow-es/compose.yml`, built
from the deployed source (or from a pre-built `learn-out/` like `site-out/`),
joined to `mlflow-edge` with the alias `mlflow-es-learn`:

```yaml
  learn:
    build:
      context: ./src
      dockerfile: infra/docker/Dockerfile.learn
      args:
        NEXT_PUBLIC_LEARN_URL: https://learning.mymlflow.com
        NEXT_PUBLIC_SITE_URL: https://mymlflow.com
        NEXT_PUBLIC_APP_URL: https://labs.mymlflow.com
    restart: unless-stopped
    networks:
      default: {}
      mlflow-edge:
        aliases: [mlflow-es-learn]
```

Then append this host block to `/opt/workforceai/caddy/mlflow.caddy` and
reload faro-caddy (`docker exec faro-caddy-1 caddy reload --config /etc/caddy/Caddyfile`,
or the reload command already used for mlflow.caddy):

```caddyfile
learning.mymlflow.com {
	encode zstd gzip
	reverse_proxy mlflow-es-learn:8080
}
```

The landing also needs a rebuild so its header/footer "Learn" links and docs
"Learn the theory" cards point at `https://learning.mymlflow.com`
(`NEXT_PUBLIC_LEARN_URL`, defaulted in `Dockerfile.site`).

## 4. Verify

```bash
curl -sI https://learning.mymlflow.com/ | head -1            # 200
curl -s https://learning.mymlflow.com/healthz                 # ok
curl -s https://learning.mymlflow.com/sitemap.xml | head      # lessons + hreflang
curl -s https://mymlflow.com/docs/ | grep -c learning.mlflow  # links present
```

## 5. Before going public

- The "Try it in mymlflow" buttons open `https://labs.mymlflow.com/go/<section>`.
  That route must exist in `apps/web` first (follow-up package W-GO in
  `docs/superpowers/specs/2026-11-21-docs-learning-design.md`).
- Stub lessons and docs pages carry `noindex` and stay out of the sitemaps
  until their `status` is no longer `stub`.
