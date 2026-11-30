#!/usr/bin/env bash
# mlflow-es production healthcheck + email alerts.
# Installed at /opt/mlflow-es/ops/healthcheck.sh, run from root cron every 5 min.
# Observes ONLY the mlflow-es compose project (via /opt/mlflow-es/dc.sh).
# Mail is sent through the api container's PYCARET_SMTP_* env (nothing is read or printed here).
set -u
set -o pipefail

BASE="${HC_BASE:-/opt/mlflow-es}"
OPS="${HC_OPS_DIR:-$BASE/ops}"
STATE="${HC_STATE_DIR:-$OPS/state}"
LOG="${HC_LOG:-$OPS/healthcheck.log}"
if [ -r "$BASE/ops.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$BASE/ops.env"
  set +a
fi

ALERT_EMAIL="${ALERT_EMAIL:-contacto@mymlflow.com}"
APP_URL="${HC_APP_URL:-https://app.mymlflow.com}"
SITE_URL="${HC_SITE_URL:-https://mymlflow.com}"
APP_HOST="${HC_APP_HOST:-app.mymlflow.com}"
SITE_HOST="${HC_SITE_HOST:-mymlflow.com}"
HEALTHZ_PATH="${HC_HEALTHZ_PATH:-/healthz}"
READYZ_PATH="${HC_READYZ_PATH:-/readyz}"
DOCS_PATH="${HC_DOCS_PATH:-/api/docs}"
DISK_WARN="${HC_DISK_WARN:-80}"
DISK_CRIT="${HC_DISK_CRIT:-90}"
BACKUP_MAX_H="${HC_BACKUP_MAX_H:-26}"
CERT_MIN_DAYS="${HC_CERT_MIN_DAYS:-14}"
FAIL_THRESHOLD="${HC_FAIL_THRESHOLD:-2}"   # consecutive failing runs before the first alert
REMIND_S="${HC_REMIND_S:-21600}"           # 6h
DAILY_HOUR_UTC="${HC_DAILY_HOUR_UTC:-14}"  # 08:00 America/Costa_Rica
LOG_MAX="${HC_LOG_MAX:-1048576}"
SEND="${HC_SEND:-1}"                       # 0 = print instead of emailing
DC="${HC_DC:-$BASE/dc.sh}"

mkdir -p "$STATE" "$(dirname "$LOG")"
chmod 700 "$OPS" "$STATE" 2>/dev/null || true
exec 9>"$STATE/.lock"
flock -n 9 || exit 0

if [ -f "$LOG" ] && [ "$(stat -c %s "$LOG")" -gt "$LOG_MAX" ]; then mv -f "$LOG" "$LOG.1"; fi
log() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >>"$LOG"; }

NOW=$(date +%s)
declare -A RES # key -> "ok" | "SEV|message"
ORDER=()
DISKINFO=""
set_ok() { RES[$1]="ok"; ORDER+=("$1"); }
set_fail() { RES[$1]="$2|$3"; ORDER+=("$1"); } # key sev(WARN|CRIT) msg

http_check() { # key url
  local code
  code=$(curl -sS -o /dev/null --max-time 15 -w '%{http_code}' "$2" 2>/dev/null </dev/null) || code=000
  if [ "$code" = 200 ]; then set_ok "$1"; else set_fail "$1" CRIT "$2 returned HTTP $code"; fi
}

disk_check() { # key path
  local pct
  pct=$(df -P "$2" 2>/dev/null | awk 'NR==2{gsub("%","",$5);print $5}')
  if [ -z "$pct" ]; then
    set_fail "$1" CRIT "cannot read disk usage of $2"
  elif [ "$pct" -ge "$DISK_CRIT" ]; then
    set_fail "$1" CRIT "$2 at ${pct}% (crit >= ${DISK_CRIT}%)"
  elif [ "$pct" -ge "$DISK_WARN" ]; then
    set_fail "$1" WARN "$2 at ${pct}% (warn >= ${DISK_WARN}%)"
  else
    set_ok "$1"
  fi
  DISKINFO="$DISKINFO$2 ${pct:-?}% "
}

cert_check() { # key host
  local end days
  end=$(echo | timeout 15 openssl s_client -servername "$2" -connect "$2:443" 2>/dev/null | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)
  if [ -z "$end" ]; then
    set_fail "$1" CRIT "cannot read TLS certificate of $2"
    return
  fi
  days=$(((($(date -d "$end" +%s)) - NOW) / 86400))
  if [ "$days" -lt "$CERT_MIN_DAYS" ]; then
    set_fail "$1" CRIT "TLS cert of $2 expires in ${days}d (min ${CERT_MIN_DAYS}d)"
  else
    set_ok "$1"
  fi
}

# ---- checks -----------------------------------------------------------------
http_check app_healthz "$APP_URL$HEALTHZ_PATH"
http_check app_readyz "$APP_URL$READYZ_PATH"
http_check landing "$SITE_URL/"
http_check api_docs "$APP_URL$DOCS_PATH"

# containers (this compose project only)
PS=$("$DC" ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}' 2>/dev/null </dev/null) || PS=""
if [ -z "$PS" ]; then
  set_fail containers CRIT "cannot list mlflow-es containers"
else
  BAD=""
  while IFS='|' read -r svc st hl xc; do
    [ -z "$svc" ] && continue
    # one-shot jobs (e.g. migrate) that exited cleanly are fine
    [ "$st" = exited ] && [ "$xc" = 0 ] && [ -z "$hl" ] && continue
    if [ "$st" != running ] || { [ -n "$hl" ] && [ "$hl" != healthy ]; }; then BAD="$BAD $svc($st${hl:+/$hl})"; fi
  done <<<"$PS"
  if [ -n "$BAD" ]; then set_fail containers CRIT "not running+healthy:$BAD"; else set_ok containers; fi
fi

disk_check disk_root /
DOCKER_ROOT=$(docker info -f '{{.DockerRootDir}}' 2>/dev/null </dev/null || echo /var/lib/docker)
disk_check disk_docker "$DOCKER_ROOT"

# newest backup: younger than BACKUP_MAX_H and non-empty
NEWEST=$(find "$BASE/backups" -maxdepth 1 -type f -name 'db-*.dump' -printf '%T@ %s\n' 2>/dev/null | sort -n | tail -1)
B_AGE_H="?"
if [ -z "$NEWEST" ]; then
  set_fail backup CRIT "no db backup found in $BASE/backups"
else
  B_TS=${NEWEST%% *}
  B_TS=${B_TS%.*}
  B_SZ=${NEWEST##* }
  B_AGE_H=$(((NOW - B_TS) / 3600))
  if [ "$B_SZ" -le 0 ]; then
    set_fail backup CRIT "newest backup is empty"
  elif [ "$B_AGE_H" -ge "$BACKUP_MAX_H" ]; then
    set_fail backup CRIT "newest backup is ${B_AGE_H}h old (max ${BACKUP_MAX_H}h)"
  else
    set_ok backup
  fi
fi

cert_check cert_app "$APP_HOST"
cert_check cert_site "$SITE_HOST"

if "$DC" exec -T postgres sh -c 'pg_isready -q' </dev/null >/dev/null 2>&1; then
  set_ok postgres
else
  set_fail postgres CRIT "postgres not accepting connections"
fi

# worker heartbeat: redis answers PING and the worker container (whose healthcheck is the heartbeat) is healthy
if [ "$("$DC" exec -T redis redis-cli ping </dev/null 2>/dev/null | tr -d '\r\n')" = PONG ]; then
  set_ok redis
else
  set_fail redis CRIT "redis did not answer PING"
fi
WH=$("$DC" ps worker --format '{{.State}}|{{.Health}}' 2>/dev/null </dev/null)
if [ "$WH" = "running|healthy" ]; then set_ok worker; else set_fail worker CRIT "worker state/health: ${WH:-unknown}"; fi

# ---- state machine / alerting -----------------------------------------------
# State file per failing check: "<last-notified-epoch> <severity>". A check must fail
# FAIL_THRESHOLD runs in a row before the first mail; then one reminder per REMIND_S; then RECOVERED.
NOTES=()
UPDATES=() # "set|key|sev" or "rm|key", applied only after the mail was accepted
NFAIL=0
NNEW=0
NREC=0
for k in "${ORDER[@]}"; do
  r="${RES[$k]}"
  sf="$STATE/$k.state"
  cf="$STATE/$k.count"
  if [ "$r" = ok ]; then
    rm -f "$cf"
    if [ -f "$sf" ]; then
      NOTES+=("RECOVERED  $k")
      UPDATES+=("rm|$k")
      NREC=$((NREC + 1))
    fi
    continue
  fi
  NFAIL=$((NFAIL + 1))
  sev=${r%%|*}
  msg=${r#*|}
  log "FAIL $k [$sev] $msg"
  if [ -f "$sf" ]; then
    read -r last psev <"$sf"
    if [ "$sev" != "$psev" ]; then
      NOTES+=("$sev  $k: $msg (severity changed from $psev)")
      UPDATES+=("set|$k|$sev")
      NNEW=$((NNEW + 1))
    elif [ $((NOW - last)) -ge "$REMIND_S" ]; then
      NOTES+=("STILL FAILING [$sev]  $k: $msg")
      UPDATES+=("set|$k|$sev")
      NNEW=$((NNEW + 1))
    fi
  else
    c=$(($(cat "$cf" 2>/dev/null || echo 0) + 1))
    echo "$c" >"$cf"
    if [ "$c" -ge "$FAIL_THRESHOLD" ]; then
      NOTES+=("$sev  $k: $msg")
      UPDATES+=("set|$k|$sev")
      NNEW=$((NNEW + 1))
    fi
  fi
done
log "run done: ${#ORDER[@]} checks, $NFAIL failing, ${#NOTES[@]} notifications"

send_mail() { # $1 = subject ; body on stdin
  local body
  body=$(cat)
  if [ "$SEND" != 1 ]; then
    printf 'SUBJECT: %s\nTO: %s\n%s\n' "$1" "$ALERT_EMAIL" "$body"
    return 0
  fi
  printf '%s\n' "$body" | "$DC" exec -T api python -c '
import os, sys, smtplib
from email.message import EmailMessage
to, subj = sys.argv[1], sys.argv[2]
e = os.environ
frm = e.get("PYCARET_SMTP_FROM") or e["PYCARET_SMTP_USERNAME"]
m = EmailMessage()
m["From"] = "mlflow monitor <%s>" % frm
m["To"] = to
m["Subject"] = subj
m.set_content(sys.stdin.read())
s = smtplib.SMTP(e["PYCARET_SMTP_HOST"], int(e.get("PYCARET_SMTP_PORT", "587")), timeout=30)
if e.get("PYCARET_SMTP_USE_TLS", "true").lower() in ("1", "true", "yes"):
    s.starttls()
if e.get("PYCARET_SMTP_USERNAME"):
    s.login(e["PYCARET_SMTP_USERNAME"], e.get("PYCARET_SMTP_PASSWORD", ""))
s.send_message(m)
s.quit()
' "$ALERT_EMAIL" "$1" 2>>"$LOG"
}

if [ "${#NOTES[@]}" -gt 0 ]; then
  if [ "$NNEW" -gt 0 ] && [ "$NREC" -gt 0 ]; then
    subj="[mlflow] $NNEW alert(s), $NREC recovered"
  elif [ "$NNEW" -gt 0 ]; then
    subj="[mlflow ALERT] $NNEW issue(s) in production"
  else
    subj="[mlflow RECOVERED] $NREC check(s) back to normal"
  fi
  body=$(
    printf '%s\n' "${NOTES[@]}"
    printf '\nTime: %s UTC\nApp: %s  Site: %s\nLog: %s\n' "$(date -u +%FT%TZ)" "$APP_URL" "$SITE_URL" "$LOG"
  )
  if printf '%s\n' "$body" | send_mail "$subj"; then
    log "mail sent: $subj"
    for u in "${UPDATES[@]}"; do
      IFS='|' read -r op key sev <<<"$u"
      if [ "$op" = rm ]; then rm -f "$STATE/$key.state"; else echo "$NOW $sev" >"$STATE/$key.state"; fi
    done
  else
    log "mail FAILED (state not updated, will retry next run)"
  fi
fi

# ---- daily summary: first run at/after DAILY_HOUR_UTC each UTC day ----------
TODAY=$(date -u +%F)
HOUR=$(date -u +%-H)
if [ "$HOUR" -ge "$DAILY_HOUR_UTC" ] && [ "$(cat "$STATE/daily.last" 2>/dev/null)" != "$TODAY" ]; then
  if [ "$NFAIL" -eq 0 ]; then dsub="mlflow daily health: all OK"; else dsub="mlflow daily health: $NFAIL issues"; fi
  dbody=$(
    echo "$dsub (${#ORDER[@]} checks)"
    for k in "${ORDER[@]}"; do
      if [ "${RES[$k]}" != ok ]; then echo "- $k: ${RES[$k]#*|}"; fi
    done
    echo "Disk: ${DISKINFO}| newest backup: ${B_AGE_H}h old"
  )
  if printf '%s\n' "$dbody" | send_mail "$dsub"; then
    echo "$TODAY" >"$STATE/daily.last"
    log "daily summary sent: $dsub"
  else
    log "daily summary FAILED"
  fi
fi
exit 0
