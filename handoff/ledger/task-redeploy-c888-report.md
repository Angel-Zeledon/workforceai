# Redeploy c8884d1f - report (2026-11-21)

- Backup: backups/db-20261121-2201.dump (207996 B) + artifacts tgz, before changes.
- src replaced with `git archive c8884d1f`; old tree removed after verification. The older pre-existing src.prev (Nov 16) was renamed src.prev.nov16 (kept, not ours to delete blindly).
- Images rebuilt: pycaret-api:studio-v2 (api/worker/migrate share it), pycaret-web:studio-v2. Previous kept as :prev-79d112cd. Site service not touched.
- `./dc.sh up -d`: migrate ran; log "migrated postgresql+psycopg://***@postgres:5432/pycaret to revision head" (password masked); alembic_version = b7d2e9c4a1f8.
- Users: 1 total, 0 with email_verified_at NULL.
- All 6 mlflow-es containers healthy. app.mlflow.es /healthz, /login, /projects = 200; mlflow.es 200.
- POST /api/v1/auth/forgot-password (admin@mlflow.es) = 202; password_reset_tokens row created; no smtp/error/traceback lines in api/worker logs. Mailer does not log successful sends, so actual delivery not confirmed from logs (check inbox).
- Other sites: angelzeledon.com, app.workforceai.es, workforceai.es = 200; other containers untouched.
- DEPLOYED_COMMIT = c8884d1f. compose.yml (SMTP edit) and signup setting unchanged.
