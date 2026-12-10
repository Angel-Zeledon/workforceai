# Redeploy 79d112cd - report

Result: no changes made; production was already at 79d112cd.

Found on arrival (2026-11-21 ~20:11 UTC):
- /opt/mlflow-es/DEPLOYED_COMMIT = 79d112cd (written 2026-11-20 04:19), contrary to the expected b273665a.
- Images pycaret-api:studio-v2 (built 2026-11-20 04:20) and pycaret-web:studio-v2 (04:23); previous kept as :prev-b273665a. Running api/worker/web containers use the current api image id.
- /opt/mlflow-es/src content is byte-identical to `git archive 79d112cd` (1137 files, sorted md5 list matches).
- src.prev on server is the older Nov 16 tree (pre-existing, left untouched).
- The site service is stock nginx serving ./site-out (not built from src), so no site rebuild applies.

Because a rebuild would be a no-op, I did not run backup.sh, scp, build or up -d (avoids needless downtime). Latest existing dump: backups/db-20261121-0350.dump (daily, 206918 bytes).

Verification: all 6 mlflow-es containers healthy; app.mlflow.es /healthz, /login, /projects = 200; mlflow.es = 200; worker logs 0 error/traceback lines in 2h; other hosts (angelzeledon.com, app.workforceai.es, workforceai.es) checked, see final message.
