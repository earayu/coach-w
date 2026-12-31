#!/usr/bin/env bash
# Read-only health check of a coach-w deployment (COCH-53). Changes nothing, prints no secret:
# from deploy/.env it reads only COACHW_DOMAIN and POSTGRES_PORT; no database URL, password,
# invite code, row of data or unknown response body is ever printed.
#
#   On the server (host + public):   ./deploy/ops-check.sh
#   From a laptop (public only):     ./deploy/ops-check.sh --public-only --domain coach.apemind.ai
#
# Host checks (the default; any missing piece is a FAIL, never a skip):
#   - docker, the compose file and the compose project are there
#   - the five containers (caddy, livekit, postgres, api, agent) are running
#   - PostgreSQL answers on POSTGRES_PORT and its schema version equals the newest migration in
#     the running API image
#   - http://127.0.0.1:8000/healthz is 200 with ok and db_ok true (internal only)
#   - the newest regular *.sql.gz file in $BACKUP_DIR (default /root/backups/pg) is younger than
#     --max-backup-age-h, non-empty and valid gzip
#   - host memory available (fails under --min-free-mb); per-container memory is reported
# Public checks: /privacy, /terms, /support, /download and LiveKit `/` are 200, and /healthz is
# LiveKit's 404, never the token API's (Caddy must not expose it). Needs a domain: --domain or
# COACHW_DOMAIN in the environment or deploy/.env; without one the run FAILs.
#
# Options: --public-only, --domain D, --compose FILE, --backup-dir DIR,
#          --max-backup-age-h H (default 26), --min-free-mb N (default 200).
# Exit status: 0 all ok, 1 any FAIL, 2 bad usage.
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
compose="$root/deploy/docker-compose.yml"
domain="${COACHW_DOMAIN:-}"
pg_port="${POSTGRES_PORT:-}"
backup_dir="${BACKUP_DIR:-/root/backups/pg}"
max_age_h=26
min_free_mb=200
public_only=0

while [ $# -gt 0 ]; do
  case "$1" in
    --public-only) public_only=1; shift ;;
    --domain) domain="$2"; shift 2 ;;
    --compose) compose="$2"; shift 2 ;;
    --backup-dir) backup_dir="$2"; shift 2 ;;
    --max-backup-age-h) max_age_h="$2"; shift 2 ;;
    --min-free-mb) min_free_mb="$2"; shift 2 ;;
    -h | --help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
for n in "$max_age_h" "$min_free_mb"; do
  [[ "$n" =~ ^[0-9]+$ ]] || { echo "not a whole number: $n" >&2; exit 2; }
done

# one named variable from deploy/.env, quotes and spaces stripped; nothing else is read
env_file="$(dirname "$compose")/.env"
env_value() {
  [ -r "$env_file" ] || return 0
  sed -n "s/^$1=//p" "$env_file" | tail -n 1 | tr -d "\"' \r"
}
[ -n "$domain" ] || domain="$(env_value COACHW_DOMAIN)"
[ -n "$pg_port" ] || pg_port="$(env_value POSTGRES_PORT)"
pg_port="${pg_port:-5432}"

fail=0
ok() { echo "ok    $*"; }
bad() { echo "FAIL  $*"; fail=1; }
info() { echo "info  $*"; }

dc() { docker compose -f "$compose" "$@"; }

# "key=value ..." for the known /healthz keys only: never echo a body we did not expect
healthz_summary() {
  local key out=""
  for key in ok db_ok schema_version users_count workouts_count active_sessions uptime_s; do
    if [[ "$1" =~ \"$key\":(true|false|null|[0-9]+) ]]; then out+="$key=${BASH_REMATCH[1]} "; fi
  done
  echo "${out% }"
}

compose_checks() {
  if ! command -v docker >/dev/null 2>&1; then
    bad "docker not found: containers and postgres unchecked (use --public-only off the server)"
    return
  fi
  if [ ! -r "$compose" ]; then
    bad "compose file $compose not found"
    return
  fi
  local ids
  if ! ids="$(dc ps -q 2>/dev/null)" || [ -z "$ids" ]; then
    bad "no running compose project at $compose"
    return
  fi

  local s running
  running="$(dc ps --status running --services 2>/dev/null)"
  for s in caddy livekit postgres api agent; do
    if grep -qx "$s" <<< "$running"; then ok "container $s running"; else bad "container $s not running"; fi
  done

  if [[ ! "$pg_port" =~ ^[0-9]+$ ]]; then
    bad "POSTGRES_PORT is not a port number"
  elif dc exec -T postgres pg_isready -h 127.0.0.1 -p "$pg_port" -U coachw -d coachw >/dev/null 2>&1; then
    ok "postgres accepts connections on port $pg_port"
  else
    bad "postgres not ready on port $pg_port"
  fi

  local db_version want_version
  db_version="$(dc exec -T postgres psql -h 127.0.0.1 -p "$pg_port" -U coachw -d coachw -tAc \
    'SELECT max(version) FROM schema_migrations' 2>/dev/null | tr -d '[:space:]')"
  # the newest migration shipped in the running API image (file names only)
  want_version="$(dc exec -T api python -c \
    'from coachw.db.database import migration_files; print(migration_files()[-1][0])' 2>/dev/null \
    | tr -d '[:space:]')"
  if [[ ! "$db_version" =~ ^[0-9]+$ ]]; then
    bad "database schema version unreadable"
  elif [[ ! "$want_version" =~ ^[0-9]+$ ]]; then
    bad "newest migration in the API image unreadable"
  elif [ "$db_version" != "$want_version" ]; then
    bad "schema version $db_version, the API ships $want_version"
  else
    ok "schema version $db_version (API ships $want_version)"
  fi

  # shellcheck disable=SC2086 # one argument per container id
  docker stats --no-stream --format '{{.Name}} {{.MemUsage}} cpu {{.CPUPerc}}' $ids 2>/dev/null \
    | while read -r line; do info "mem $line"; done
}

healthz_check() {
  local out rc status body
  out="$(curl -s -m 5 -w '\n%{http_code}' http://127.0.0.1:8000/healthz)"
  rc=$?
  status="${out##*$'\n'}"
  body="${out%$'\n'*}"
  if [ "$rc" -ne 0 ]; then
    bad "api /healthz unreachable (curl exit $rc)"
  elif [ "$status" = "200" ] && grep -q '"ok":true' <<< "$body" && grep -q '"db_ok":true' <<< "$body"; then
    ok "api /healthz 200 $(healthz_summary "$body")"
  else
    # only the status and the known keys: an unexpected error page or trace stays out of the log
    bad "api /healthz status $status $(healthz_summary "$body")"
  fi
}

backup_check() {
  if [ ! -d "$backup_dir" ]; then
    bad "backup dir $backup_dir missing"
    return
  fi
  # regular *.sql.gz files only: a subdirectory, a log or a partial file never counts
  local f m newest="" newest_m=0
  while IFS= read -r -d '' f; do
    m="$(stat -c %Y "$f" 2>/dev/null || stat -f %m "$f")"
    if [ "$m" -gt "$newest_m" ]; then newest="$f"; newest_m="$m"; fi
  done < <(find "$backup_dir" -maxdepth 1 -type f -name '*.sql.gz' -print0 2>/dev/null)
  if [ -z "$newest" ]; then
    bad "no *.sql.gz backup in $backup_dir"
    return
  fi
  local name size age_s max_age_s
  name="$(basename "$newest")"
  size="$(stat -c %s "$newest" 2>/dev/null || stat -f %z "$newest")"
  age_s=$(($(date +%s) - newest_m))
  max_age_s=$((max_age_h * 3600))
  if [ "${size:-0}" -le 0 ]; then
    bad "backup $name is empty"
  elif [ "$age_s" -gt "$max_age_s" ]; then
    bad "backup $name is $((age_s / 3600)) h $((age_s % 3600 / 60)) min old (> ${max_age_h} h)"
  elif ! gzip -t "$newest" 2>/dev/null; then
    bad "backup $name is not valid gzip"
  else
    ok "backup $name ${size} bytes, $((age_s / 3600)) h $((age_s % 3600 / 60)) min old, valid gzip"
  fi
}

memory_check() {
  if [ ! -r /proc/meminfo ]; then
    bad "host memory unreadable (no /proc/meminfo)"
    return
  fi
  local avail total
  avail="$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)"
  total="$(awk '/^MemTotal:/ {print int($2/1024)}' /proc/meminfo)"
  if [ "$avail" -ge "$min_free_mb" ]; then
    ok "memory ${avail} MB available of ${total} MB"
  else
    bad "memory ${avail} MB available of ${total} MB (< ${min_free_mb} MB)"
  fi
}

public_check() { # path, expected status, [text the body must contain]
  local out rc status
  out="$(curl -s -m 10 -w '\n%{http_code}' "https://$domain$1")"
  rc=$?
  status="${out##*$'\n'}"
  if [ "$rc" -ne 0 ]; then
    bad "https://$domain$1 unreachable (curl exit $rc)"
  elif [ "$status" != "$2" ] || { [ -n "${3:-}" ] && ! grep -Fq -- "$3" <<< "$out"; }; then
    bad "https://$domain$1 → $status, want $2${3:+ with \"$3\"}"
  else
    ok "https://$domain$1 → $status"
  fi
}

public_healthz_check() {
  local out rc status body
  out="$(curl -s -m 10 -w '\n%{http_code}' "https://$domain/healthz")"
  rc=$?
  status="${out##*$'\n'}"
  body="${out%$'\n'*}"
  if [ "$rc" -ne 0 ] || [ "$status" = "000" ]; then
    bad "https://$domain/healthz unreachable (curl exit $rc): exposure unknown"
  elif grep -Eq '"(db_ok|schema_version)"' <<< "$body"; then
    bad "https://$domain/healthz reaches the token API: it must stay internal"
  elif [ "$status" != "404" ]; then
    bad "https://$domain/healthz → $status, want LiveKit's 404"
  else
    ok "https://$domain/healthz → 404 (not exposed)"
  fi
}

public_checks() {
  echo "== public"
  if [ -z "$domain" ]; then
    bad "no domain: pass --domain or set COACHW_DOMAIN (environment or $env_file)"
    return
  fi
  public_check /privacy 200 '<div id="app">'
  public_check /terms 200 '<div id="app">'
  public_check /support 200 '<div id="app">'
  public_check /download 200 'og:title'
  public_check / 200 # LiveKit answers "OK"
  public_healthz_check
}

if [ "$public_only" -eq 0 ]; then
  echo "== host"
  compose_checks
  healthz_check
  backup_check
  memory_check
fi
public_checks

if [ "$fail" -eq 0 ]; then echo "== all ok"; else echo "== FAILED"; fi
exit "$fail"
