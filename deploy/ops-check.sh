#!/usr/bin/env bash
# Read-only health check of a coach-w deployment (COCH-53). Changes nothing, prints no secret:
# no .env value except the public domain, no database URL, no invite code, no row of data.
#
#   On the server (all checks):   ./deploy/ops-check.sh
#   From any machine (public):     ./deploy/ops-check.sh --domain coach.apemind.ai
#
# Host checks (skipped where there is no compose project, e.g. a laptop):
#   - the five containers (caddy, livekit, postgres, api, agent) are running
#   - PostgreSQL answers and the schema is migrated to the newest version the API reports
#   - http://127.0.0.1:8000/healthz is 200 with ok/db_ok true (internal only)
#   - the newest backup in $BACKUP_DIR (default /root/backups/pg) is fresh, non-empty, valid gzip
#   - host memory and per-container memory (report only; fails under MIN_FREE_MB available)
# Public checks: /privacy, /terms, /support, /download are 200, LiveKit `/` is 200, and /healthz
# is not the token API's (Caddy must never expose it).
#
# Options: --domain D, --compose FILE, --backup-dir DIR, --max-backup-age-h H (default 26),
#          --min-free-mb N (default 200). Exit status: 0 all ok, 1 any FAIL.
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
compose="$root/deploy/docker-compose.yml"
domain="${COACHW_DOMAIN:-}"
backup_dir="${BACKUP_DIR:-/root/backups/pg}"
max_age_h=26
min_free_mb=200

while [ $# -gt 0 ]; do
  case "$1" in
    --domain) domain="$2"; shift 2 ;;
    --compose) compose="$2"; shift 2 ;;
    --backup-dir) backup_dir="$2"; shift 2 ;;
    --max-backup-age-h) max_age_h="$2"; shift 2 ;;
    --min-free-mb) min_free_mb="$2"; shift 2 ;;
    -h | --help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

# only COACHW_DOMAIN is read from deploy/.env; nothing else in it is touched
env_file="$(dirname "$compose")/.env"
if [ -z "$domain" ] && [ -r "$env_file" ]; then
  domain="$(sed -n 's/^COACHW_DOMAIN=//p' "$env_file" | tail -n 1 | tr -d "\"' \r")"
fi

fail=0
ok() { echo "ok    $*"; }
bad() { echo "FAIL  $*"; fail=1; }
skip() { echo "skip  $*"; }
info() { echo "info  $*"; }

dc() { docker compose -f "$compose" "$@"; }

host_checks() {
  echo "== host"
  local expected s running
  expected="caddy livekit postgres api agent"
  running="$(dc ps --status running --services 2>/dev/null)"
  for s in $expected; do
    if grep -qx "$s" <<< "$running"; then ok "container $s running"; else bad "container $s not running"; fi
  done

  if dc exec -T postgres pg_isready -h 127.0.0.1 -U coachw -d coachw >/dev/null 2>&1; then
    ok "postgres accepts connections"
  else
    bad "postgres not ready"
  fi
  local db_version want_version
  db_version="$(dc exec -T postgres psql -h 127.0.0.1 -U coachw -d coachw -tAc \
    'SELECT max(version) FROM schema_migrations' 2>/dev/null | tr -d '[:space:]')"
  # the newest migration shipped in the running API image (file names only)
  want_version="$(dc exec -T api python -c \
    'from coachw.db.database import migration_files; print(migration_files()[-1][0])' 2>/dev/null \
    | tr -d '[:space:]')"
  if [ -z "$db_version" ]; then
    bad "schema version unreadable"
  elif [ -n "$want_version" ] && [ "$db_version" != "$want_version" ]; then
    bad "schema version $db_version, the API ships $want_version"
  else
    ok "schema version $db_version${want_version:+ (API ships $want_version)}"
  fi

  local status body
  body="$(curl -s -m 5 -w '\n%{http_code}' http://127.0.0.1:8000/healthz)"
  status="${body##*$'\n'}"
  body="${body%$'\n'*}"
  # the body is counts and versions only (server/tests/test_healthz.py), safe to print
  if [ "$status" = "200" ] && grep -q '"ok":true' <<< "$body" && grep -q '"db_ok":true' <<< "$body"; then
    ok "api /healthz 200 $body"
  else
    bad "api /healthz status ${status:-none} ${body}"
  fi

  backup_check

  if [ -r /proc/meminfo ]; then
    local avail total
    avail="$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)"
    total="$(awk '/^MemTotal:/ {print int($2/1024)}' /proc/meminfo)"
    if [ "$avail" -ge "$min_free_mb" ]; then
      ok "memory ${avail} MB available of ${total} MB"
    else
      bad "memory ${avail} MB available of ${total} MB (< ${min_free_mb} MB)"
    fi
  else
    skip "host memory (no /proc/meminfo)"
  fi
  local ids
  ids="$(dc ps -q 2>/dev/null | tr '\n' ' ')"
  if [ -n "${ids// /}" ]; then
    # shellcheck disable=SC2086 # one argument per container id
    docker stats --no-stream --format '{{.Name}} {{.MemUsage}} cpu {{.CPUPerc}}' $ids 2>/dev/null \
      | while read -r line; do info "mem $line"; done
  fi
}

backup_check() {
  if [ ! -d "$backup_dir" ]; then
    bad "backup dir $backup_dir missing"
    return
  fi
  local newest
  newest="$(ls -1t "$backup_dir" 2>/dev/null | head -n 1)"
  if [ -z "$newest" ]; then
    bad "no backup in $backup_dir"
    return
  fi
  local path="$backup_dir/$newest" size mtime now age_h
  size="$(stat -c %s "$path" 2>/dev/null || stat -f %z "$path")"
  mtime="$(stat -c %Y "$path" 2>/dev/null || stat -f %m "$path")"
  now="$(date +%s)"
  age_h=$(((now - mtime) / 3600))
  if [ "${size:-0}" -le 0 ]; then
    bad "backup $newest is empty"
  elif [ "$age_h" -gt "$max_age_h" ]; then
    bad "backup $newest is ${age_h} h old (> ${max_age_h} h)"
  else
    ok "backup $newest ${size} bytes, ${age_h} h old"
  fi
  case "$newest" in
    *.gz)
      if gzip -t "$path" 2>/dev/null; then ok "backup $newest is valid gzip"; else bad "backup $newest is not valid gzip"; fi
      ;;
  esac
}

public_check() { # path, expected status, [text the body must contain]
  local out status
  out="$(curl -s -m 10 -w '\n%{http_code}' "https://$domain$1")"
  status="${out##*$'\n'}"
  if [ "$status" != "$2" ] || { [ -n "${3:-}" ] && ! grep -Fq -- "$3" <<< "$out"; }; then
    bad "https://$domain$1 → ${status:-none}, want $2${3:+ with \"$3\"}"
  else
    ok "https://$domain$1 → $status"
  fi
}

public_checks() {
  echo "== public"
  if [ -z "$domain" ]; then
    skip "public URLs (no --domain and no COACHW_DOMAIN in $env_file)"
    return
  fi
  public_check /privacy 200 '<div id="app">'
  public_check /terms 200 '<div id="app">'
  public_check /support 200 '<div id="app">'
  public_check /download 200 'og:title'
  public_check / 200 # LiveKit answers "OK"
  local out
  out="$(curl -s -m 10 "https://$domain/healthz")"
  if grep -q '"db_ok"' <<< "$out"; then
    bad "https://$domain/healthz reaches the token API: it must stay internal"
  else
    ok "https://$domain/healthz not exposed"
  fi
}

if command -v docker >/dev/null 2>&1 && [ -r "$compose" ] && dc ps -q >/dev/null 2>&1 \
  && [ -n "$(dc ps -q 2>/dev/null)" ]; then
  host_checks
else
  echo "== host"
  skip "containers, postgres, /healthz, backups, memory (no running compose project at $compose)"
fi
public_checks

if [ "$fail" -eq 0 ]; then echo "== all ok"; else echo "== FAILED"; fi
exit "$fail"
