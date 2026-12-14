# Production backups report (mlflow-es)

Installed on 179.236.228.223 (UTC server, no other container/config touched, no restarts):
- /opt/mlflow-es/backup.sh (700): pg_dump -Fc + artifacts tar via ./dc.sh exec -T, writes .part then renames, files 600, dir backups/ 700, log backups/backup.log, keeps newest 7 of each kind, set -euo pipefail.
- /opt/mlflow-es/RESTORE.md: restore steps.

Cron line (appended; existing 2 entries untouched):
`30 3 * * * /opt/mlflow-es/backup.sh >> /opt/mlflow-es/backups/cron.log 2>&1`
Note: workforceai backup also runs at 03:30 (stockai at 03:00); small overlap, low load. Move to e.g. 03:45 if contention is seen.

First backup (2026-11-15 23:23 UTC):
- db-20261115-2323.dump: 190,777 B; pg_restore -l OK (491 lines, 480 TOC entries, 52 table-data entries).
- artifacts-20261115-2323.tgz: 115 B (valid, but the artifacts volume is currently empty: only the artifacts/ dir).
Restore check: listing only via pg_restore -l inside the postgres container; nothing restored on the live DB.

Disk: / 193G, 32G used, 161G free (17%). DB is ~50 MB on disk, dump ~0.2 MB; artifacts empty. Estimate under 1 MB/day now; 7 copies well under 10 MB. Will grow with artifacts.
Caveats: backups are on the same disk (copy off-host); .env secrets not included.
