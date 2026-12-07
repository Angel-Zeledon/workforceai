# Installing mymlflow on your own server

mymlflow runs entirely on a server you control. One command installs the
database, the job queue, the application, and automatic HTTPS. Your data never
leaves your infrastructure.

## Requirements

| | Minimum | Recommended |
|---|---|---|
| OS | 64-bit Linux (Ubuntu 22.04+, Debian 12+, RHEL 9+ or similar) | same |
| CPU | 2 cores, x86_64 or aarch64 | 4+ cores |
| Memory | 4 GiB | 8 GiB or more (model training is memory hungry) |
| Disk | 20 GiB free | 100 GiB+ (datasets, models and backups grow) |
| Software | Docker Engine 24+ with the Compose plugin 2.24+, `openssl` | |
| Network | Ports 80 and 443 free and reachable from your users | |
| DNS | A host name (for example `mlflow.example.com`) pointing at the server | |

Install Docker by following the official guide for your distribution:
<https://docs.docker.com/engine/install/>. Make sure `docker compose version`
works.

Outbound internet access is needed during installation to download the images
(and, for HTTPS, to reach the certificate authority). If your server has no
internet access, use the [offline install](#offline-air-gapped-install).

## Quick install

You receive the installer as part of your license delivery. Run it as root (or
a user that can use Docker):

```bash
sudo ./install.sh \
  --domain mlflow.example.com \
  --admin-email you@example.com \
  --registry <REGISTRY-HOST>/<NAMESPACE> \
  --version <VERSION>
```

> **TODO (vendor):** the registry address, namespace and your credentials are
> supplied with your license. Until the final registry is published, the
> installer default (`registry.mymlflow.com/mlflow`) is a placeholder. If the
> registry needs a login, run `docker login <REGISTRY-HOST>` first.

The installer:

1. checks the server (Docker, Compose, memory, disk, ports 80/443, DNS);
2. generates every secret (database password, signing key, encryption key)
   and stores them in `/opt/mlflow/.env` with mode `0600`;
3. starts the services and waits until the application is ready;
4. creates the first administrator account and prints its one-time password.

**Copy the password from the terminal right away.** It is shown once and is
not stored anywhere. Sign in at `https://mlflow.example.com` and change it.

All options:

| Option | Meaning |
|---|---|
| `--domain HOST` | Public host name (required) |
| `--admin-email ADDR` | Email of the first administrator (required) |
| `--email ADDR` | Contact address for certificate notices (default: admin email) |
| `--admin-name NAME` / `--workspace NAME` | Display name / first workspace name |
| `--dir PATH` | Install directory (default `/opt/mlflow`) |
| `--version TAG` | Release to install |
| `--registry HOST/NS` | Where to pull images from |
| `--from-bundle FILE` | Install from an offline bundle |
| `--non-interactive` | Never ask questions; fail if something is missing |
| `--skip-checks` | Skip the memory / disk / port checks |

For unattended installs set `MLFLOW_ADMIN_PASSWORD` to choose the admin
password yourself (then nothing is printed). Re-running the installer is safe:
it keeps your secrets and data and never creates a second administrator.

## DNS and TLS

Create an `A` (and, if you use IPv6, `AAAA`) record for your host name that
points to the server's public address **before** installing. mymlflow obtains
and renews a free Let's Encrypt certificate automatically; this needs ports 80
and 443 open from the internet. Certificates are kept in a Docker volume, so
restarts do not request new ones.

Using an internal name (a corporate network with its own CA)? Use
`--domain localhost` or an IP address to get a self-signed certificate, and
put a proxy of your own in front for trusted TLS.

If another web server already uses ports 80/443 on the machine, either move
it, or ask your contact for the "behind an existing proxy" configuration.

## Advanced settings: `config.env`

Everything beyond the installer's own options (email, S3 storage, rate limits,
network policy, public sign-up, CORS, limits...) goes in an optional file,
`/opt/mlflow/config.env`. The installer creates it from a template that lists
every supported setting, all commented out. Names start with `MLFLOW_`.
The file may hold secrets and is kept readable by root only; upgrades never
overwrite it.

```
sudo mlflowctl config edit       # edit in $EDITOR, then it is checked
sudo mlflowctl config validate   # unknown names (with a suggestion), wrong value types
sudo mlflowctl config apply      # validate, then recreate api and worker
```

Email (password reset, invitations) is the most common one:

```
MLFLOW_SMTP_HOST=smtp.example.com
MLFLOW_SMTP_PORT=587
MLFLOW_SMTP_USERNAME=...
MLFLOW_SMTP_PASSWORD=...
MLFLOW_SMTP_FROM=mlflow@example.com
```

Save, then `sudo mlflowctl config apply`. All settings are described in the
configuration reference of the documentation.

## Day-to-day: `mlflowctl`

The installer adds `mlflowctl` (in `/opt/mlflow` and linked into
`/usr/local/bin`).

| Command | What it does |
|---|---|
| `mlflowctl status` | Version, container health, readiness |
| `mlflowctl logs [service]` | Follow logs (`--no-follow` to just print). Services: `api worker web caddy postgres redis migrate` |
| `mlflowctl restart [service]` | Restart |
| `mlflowctl config edit\|validate\|apply` | Optional advanced settings in `config.env` |
| `mlflowctl upgrade --version X` | Back up, pull, migrate, restart |
| `mlflowctl backup` | Database + artifacts into one file |
| `mlflowctl restore FILE` | Restore a backup (asks first) |
| `mlflowctl uninstall [--purge]` | Remove containers; with `--purge` also all data |

## Upgrade

```bash
sudo mlflowctl upgrade --version <NEW-VERSION>
# offline:
sudo mlflowctl upgrade --from-bundle mlflow-<NEW-VERSION>-amd64.tar.gz
```

The command takes a backup first, loads the new images, runs the database
migrations, then restarts the services. Read the release notes before
upgrading. If the new version does not become ready, restore the backup that
was just taken (see below) and upgrade to the previous version again. Expect
a short interruption while services restart.

## Backup and restore

```bash
sudo mlflowctl backup                  # keeps the newest 7 in /opt/mlflow/backups
sudo mlflowctl backup --keep 14 --out /mnt/backups
sudo mlflowctl backup --include-env    # also store .env (contains secrets)
```

A backup is a single `.tar` containing a PostgreSQL dump and an archive of all
uploaded data and trained models. Files are readable by root only.

Important:

- **Back up `/opt/mlflow/.env` separately.** It contains the encryption key; a
  database restored without it cannot decrypt stored credentials.
- Backups live on the same disk as the data. **Copy them to another machine**
  (rsync, object storage) so a disk failure does not take both.
- Schedule it, for example daily at 03:30:
  `echo '30 3 * * * root /opt/mlflow/mlflowctl backup' | sudo tee /etc/cron.d/mlflow-backup`

Restore:

```bash
sudo mlflowctl restore /opt/mlflow/backups/mlflow-backup-20261122-033000.tar
```

It asks for confirmation, takes a safety backup of the current state, stops
the application, replaces the database and artifacts, and starts it again.
Restoring onto a new server: install the same version, put the original `.env`
in place, then restore.

## Offline (air-gapped) install

On a machine with internet access you (or your vendor contact) get an offline
bundle `mlflow-<version>-<arch>.tar.gz` and a `SHA256SUMS` file. Copy both to
the server, then:

```bash
sha256sum -c SHA256SUMS --ignore-missing
tar xzf mlflow-<version>-amd64.tar.gz
cd mlflow-<version>-amd64
sudo ./install.sh --domain mlflow.example.com --admin-email you@example.com
```

The bundle contains every image, so nothing is downloaded. (Without internet
access the server cannot get a public Let's Encrypt certificate; use an
internal domain behind your own proxy, or `--domain localhost`.)
You can also point the installer at the archive:
`sudo ./install.sh --from-bundle ../mlflow-<version>-amd64.tar.gz ...`.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Installer: "port 80/443 already in use" | Another web server runs here. `sudo ss -ltnp 'sport = :80'`; stop it or use another machine. |
| Installer: "cannot talk to the Docker daemon" | Run with `sudo`, and check `systemctl status docker`. |
| Browser shows a certificate warning / site unreachable | DNS must point to this server and ports 80/443 must be open in every firewall (cloud security groups too). Watch `mlflowctl logs caddy`. |
| Installer: "did not become ready" | `mlflowctl logs api migrate`. A wrong or unreachable database shows here. |
| "could not pull images" | `docker login <registry>`; check the registry address and outbound access. |
| Models/uploads fail with permission errors | The artifacts volume must be owned by uid 10001. On a bind-mounted directory: `chown -R 10001:10001 <dir>`. The default Docker volume is already correct. |
| Forgot the admin password | Use "Forgot password" once email is configured, or contact support. |
| Disk full | Old backups: `mlflowctl backup --keep 3`; images: `docker image prune`. |
| Anything else | Send the output of `mlflowctl status` and `mlflowctl logs --no-follow` to support. Remove secrets first. |

## Uninstall

```bash
sudo mlflowctl uninstall          # removes containers; data and .env are kept
sudo mlflowctl uninstall --purge  # also deletes ALL data, backups and /opt/mlflow
```

Both ask for confirmation. `--purge` cannot be undone, so take a backup and
copy it elsewhere first.
