#!/bin/sh
# Leaves, for the audit evidence export (server ctl evidence-export), the two things only the host knows: the backup log and
# the git history of what was deployed. The backend reads them read-only from /evidence-inputs (see docker-compose.yml).
# Run it before each export (or from cron). It writes plain files and changes nothing else.
#   /opt/workforceai/src/deploy/vps/evidence-inputs.sh
set -eu
OUT=${EVIDENCE_INPUTS:-/opt/workforceai/evidence-inputs}
SRC=${WF_SRC:-/opt/workforceai/src}
mkdir -p "$OUT"
umask 077
# Backup log written by backup.sh (cron: >> /var/log/workforceai-backup.log). Last 5000 lines are enough for one period.
if [ -f /var/log/workforceai-backup.log ]; then
  tail -n 5000 /var/log/workforceai-backup.log > "$OUT/backup-log.txt"
fi
# The backups that exist right now (name, size, date): proves retention and that the last one is recent.
if [ -d /var/backups/workforceai ]; then
  ls -l --time-style=full-iso /var/backups/workforceai > "$OUT/backup-files.txt" 2>/dev/null || ls -l /var/backups/workforceai > "$OUT/backup-files.txt"
fi
# Every commit that reached the server (deploy.sh does git pull --ff-only) with its tags, as JSON the exporter reads.
if command -v git >/dev/null 2>&1 && [ -d "$SRC/.git" ]; then
  git -C "$SRC" log --date=iso-strict --pretty=format:'%H%x1f%aI%x1f%an%x1f%s%x1f%D' > "$OUT/git-log.tsv"
fi
echo "evidence inputs written to $OUT"
