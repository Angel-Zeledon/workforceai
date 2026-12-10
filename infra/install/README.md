# `infra/install` - installer for one server

`install.sh` installs mymlflow with Docker Compose on one Linux server. `mlflowctl` (installed to `/usr/local/bin`) manages it afterwards. `make-bundle.sh` builds an offline bundle for servers without internet access.

```bash
sudo ./install.sh --domain mlflow.example.com --admin-email you@example.com
mlflowctl status | logs | upgrade | backup | restore | config
```

Run `./install.sh --help` and `mlflowctl --help` for every option.

## Air-gapped install

A bundle holds the installer and every container image (application, web, PostgreSQL, Redis, Caddy). The target server needs Docker with the Compose plugin and `openssl`, and no internet access.

### 1. Build the bundle (connected machine)

You need Docker (buildx for a foreign architecture), git, tar and `sha256sum`, and a checkout of the release.

```bash
infra/install/make-bundle.sh --ref v1.2.0 --version 1.2.0 --arch amd64 --out ./dist
```

Output in `./dist`: `mlflow-1.2.0-amd64.tar.gz` and `SHA256SUMS`. Build once per CPU architecture (`amd64`, `arm64`); the installer refuses a bundle for the wrong one. Add `--push REGISTRY/NS` to also push the application images to a registry.

### 2. Carry it

Copy both files to the server (USB disk, internal file share, `scp` through a jump host). Verify:

```bash
sha256sum -c SHA256SUMS --ignore-missing
```

### 3. Install

```bash
tar xzf mlflow-1.2.0-amd64.tar.gz
cd mlflow-1.2.0-amd64
sudo ./install.sh --domain mlflow.example.com --admin-email you@example.com
```

Or pass the archive directly: `sudo ./install.sh --from-bundle ./mlflow-1.2.0-amd64.tar.gz --domain ... --admin-email ...`. The installer loads the images from the bundle; it never pulls from a registry.
HTTPS: a server with no internet cannot get a public certificate. Use a domain with an internal certificate setup (see the domains and TLS page of the docs) or run on a trusted internal network.

### 4. Upgrade

Build and carry a new bundle the same way, then on the server:

```bash
mlflowctl upgrade --from-bundle ./mlflow-1.3.0-amd64.tar.gz
```

It takes a backup, loads the new images, migrates the database and restarts. If something fails, restore with `mlflowctl restore <backup.tar>`.

## Kubernetes without internet

The Helm chart pulls images by repository name, so mirror them to a registry your cluster can reach and point the chart at it.

1. On a connected machine, pull the images listed in the chart (`api`, `web`, and, if you use them in-cluster, `postgres`, `redis`), retag them for your registry and push:

   ```bash
   docker pull ghcr.io/example/mlflow-api:1.2.0
   docker tag  ghcr.io/example/mlflow-api:1.2.0 registry.internal/mlflow/api:1.2.0
   docker push registry.internal/mlflow/api:1.2.0
   ```

   Without a shared network, use `docker save -o images.tar ...`, carry the file, `docker load -i images.tar` on a machine that reaches the private registry, then tag and push. Tools such as `skopeo copy` or `crane copy` do the same in one step.

2. Set the repositories in your values file:

   ```yaml
   global:
     imageTag: "1.2.0"
   api:
     image: { repository: registry.internal/mlflow/api }
   worker:
     image: { repository: registry.internal/mlflow/api }
   web:
     image: { repository: registry.internal/mlflow/web }
   postgres:
     image: { repository: registry.internal/mirror/postgres }
   redis:
     image: { repository: registry.internal/mirror/redis }
   ```

3. If the registry needs a login, create an image pull secret in the namespace (`kubectl create secret docker-registry ...`) and reference it in the chart values.
4. With the Terraform module `modules/aws-eks`, set `api_image_repository` and `web_image_repository` (for example Amazon ECR repositories) and `image_tag`.

Also copy the Helm chart itself (the `infra/helm/pycaret` folder) to the machine that runs `helm`.
