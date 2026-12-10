# Task alerts report (mlflow-es monitoring)

Repo: worktree sv2-alerts, branch feat/studio-v2-alerts, commits 2e3526e0 (healthcheck.sh + README) and fe8f3330 (ignore exited one-shot `migrate`). Not pushed. shellcheck clean (shellcheck-py).

Server (179.236.228.223), only files/cron added, nothing restarted:
- /opt/mlflow-es/ops/healthcheck.sh (700), /opt/mlflow-es/ops.env (600, ALERT_EMAIL=sales@mlflow.es), state in ops/state/, log ops/healthcheck.log (script rotates to .1 at 1MB; also /etc/logrotate.d/mlflow-es-healthcheck).
- Root cron: `*/5 * * * * /opt/mlflow-es/ops/healthcheck.sh >/dev/null 2>&1 # mlflow-es healthcheck`; the 3 existing crons untouched.
- 13 checks: app healthz/readyz/api-docs, landing, containers (mlflow-es project only), disk / and docker dir, backup age/size, 2 certs, postgres, redis, worker. All pass on the live system.
- Alerting: 2 consecutive failures before first mail (avoids blips during deploys), reminder every 6h, RECOVERED mail, one batched mail per run, state only advanced after SMTP success. Mail via smtplib inside `dc.sh exec -T api` using PYCARET_SMTP_* (no secret read/printed).
- Daily summary: first run at/after 14:00 UTC (08:00 Costa Rica), once per UTC day. Not yet exercised live (it will fire for the first time at 14:00 UTC); it uses the same send path as the tested alerts.

Tests (isolated scratch state dir, real state untouched):
1. Normal run: 13 checks, 0 failing, no mail.
2. HC_DOCS_PATH=/api/does-not-exist: 404 -> email "[mlflow ALERT] 1 issue(s) in production" sent to sales@mlflow.es.
3. Re-run still failing: no second mail (dedupe works).
4. Restored: "[mlflow RECOVERED] 1 check(s) back to normal" sent.
Total real emails sent: 2.
