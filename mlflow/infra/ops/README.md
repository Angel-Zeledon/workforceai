# mlflow-es production monitoring

`healthcheck.sh` runs from root cron every 5 minutes on the VPS and emails
`ALERT_EMAIL` (default `sales@mlflow.es`). It only observes the `mlflow-es`
compose project (through `/opt/mlflow-es/dc.sh`); other tenants are never touched.

## Checks
- HTTPS 200: app `/healthz`, `/readyz`, `/api/docs`, landing `/`
- all mlflow-es containers running and healthy (cleanly exited one-shots like migrate are ignored)
- disk usage of `/` and the docker data dir (warn 80%, crit 90%)
- newest `backups/db-*.dump` younger than 26h and non-empty
- TLS cert expiry > 14 days for `labs.mymlflow.com`, `app.mymlflow.com` (portal) and `mymlflow.com`
- postgres `pg_isready`, redis `PING`, worker container healthy

## Alerting
- A check must fail 2 runs in a row (about 10 min) before the first email.
- Then one reminder every 6h while it keeps failing, and a `RECOVERED` email when it passes.
- One email per run covers all changes. If SMTP fails, state is not updated and the next run retries.
- Daily summary ("mymlflow daily health: all OK" / "N issues") on the first run at or after
  14:00 UTC (08:00 America/Costa_Rica).
- Mail is sent by a small `smtplib` snippet run inside `dc.sh exec -T api`, reusing the app's
  `PYCARET_SMTP_*` env. No secret is read or printed by the script.

## Install (server)
```
install -d -m 700 /opt/mlflow-es/ops
install -m 700 healthcheck.sh /opt/mlflow-es/ops/healthcheck.sh
printf 'ALERT_EMAIL=sales@mlflow.es\n' > /opt/mlflow-es/ops.env && chmod 600 /opt/mlflow-es/ops.env
# crontab -e (keep the existing backup entry):
*/5 * * * * /opt/mlflow-es/ops/healthcheck.sh >/dev/null 2>&1 # mlflow-es healthcheck
```
State lives in `/opt/mlflow-es/ops/state/`, log in `ops/healthcheck.log` (rotated to `.1` at 1 MB).

## Config (`/opt/mlflow-es/ops.env`, all optional)
`ALERT_EMAIL`, `HC_DISK_WARN`, `HC_DISK_CRIT`, `HC_BACKUP_MAX_H`, `HC_CERT_MIN_DAYS`,
`HC_FAIL_THRESHOLD`, `HC_REMIND_S`, `HC_DAILY_HOUR_UTC`, `HC_APP_URL`, `HC_SITE_URL`.

## Testing without side effects
Use a scratch state dir and an override so real state is untouched:
```
HC_STATE_DIR=/tmp/hc-test HC_FAIL_THRESHOLD=1 HC_DOCS_PATH=/api/does-not-exist HC_DAILY_HOUR_UTC=99 ./healthcheck.sh   # ALERT mail
HC_STATE_DIR=/tmp/hc-test HC_DAILY_HOUR_UTC=99 ./healthcheck.sh                                                       # RECOVERED mail
HC_SEND=0 ./healthcheck.sh   # print mails instead of sending
```
