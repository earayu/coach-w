#!/usr/bin/env bash
# Check deploy/Caddyfile in the Caddy image built from web/Dockerfile: validate it, then serve it
# over plain HTTP and check every route. The running pages must not take anything from LiveKit.
#   ./deploy/check-caddy.sh [image]      (default coachw-caddy:local; needs docker and curl)
set -euo pipefail

image="${1:-coachw-caddy:local}"
root="$(cd "$(dirname "$0")/.." && pwd)"
caddyfile="$root/deploy/Caddyfile"
port=18080

docker run --rm -e COACHW_DOMAIN=coach.example.com -v "$caddyfile:/etc/caddy/Caddyfile:ro" \
  "$image" caddy validate --adapter caddyfile --config /etc/caddy/Caddyfile

# ":18080" makes the same site block plain HTTP for any host; the upstreams are absent (502)
cid="$(docker run -d -e COACHW_DOMAIN=":$port" -p "127.0.0.1:$port:$port" \
  -v "$caddyfile:/etc/caddy/Caddyfile:ro" "$image")"
trap 'docker rm -f "$cid" >/dev/null' EXIT
base="http://127.0.0.1:$port"
for _ in $(seq 1 50); do
  curl -s -o /dev/null "$base/u/x" && break
  sleep 0.2
done

fail=0
# Responses are read from here-strings, never piped: a pipe into `head` or `grep -q` stops reading
# early, and under pipefail the writer's SIGPIPE on a body over 64 KB (the JS bundle) fails the check.
# `check_head` asks for headers only (HEAD), for large files whose body does not matter.
check() { # path, expected status, [text the body or headers must contain], [curl flag]
  local out status
  out="$(curl -s "${4:--i}" "$base$1")"
  read -r _ status _ <<< "$out"
  if [ "$status" != "$2" ] || { [ -n "${3:-}" ] && ! grep -Fiq -- "$3" <<< "$out"; }; then
    echo "FAIL $1: status $status, want $2${3:+ with \"$3\"}"
    fail=1
  else
    echo "ok   $1 → $status"
  fi
}

check /u/demo 200 '<div id="app">'
check /u/demo?year=2025 200 'cache-control: no-cache'
check /app/dashboard 200 '<div id="app">'
check /privacy 200 '<div id="app">'   # App Store privacy policy (COCH-42)
check /terms 200 '<div id="app">'     # App Store terms of service (COCH-49)
check /support 200 '<div id="app">'   # App Store support URL (COCH-49)
check /download 200 'og:title'        # landing page with its share meta (COCH-49)
check /terms?lang=en 200 'cache-control: no-cache'
page="$(curl -s "$base/u/demo")"
asset="$(grep -o '/web-assets/assets/[^"]*\.js' <<< "$page" | sed -n '1p')"
check "$asset" 200 'immutable' -I   # headers only: the bundle is over 64 KB
check /web-assets/assets/missing.js 404
check /v1/me/dashboard 502   # → token API (127.0.0.1:8000)
check /healthz 502           # → LiveKit, never the token API's internal /healthz (COCH-53)
check /livekit/webhook 502   # likewise internal
check / 502                  # → LiveKit (127.0.0.1:7880)
check /rtc 502
check /twirp/livekit.RoomService/ListRooms 502
check /u 502                 # only /u/* is the web; the bare path stays with LiveKit
check /privacy/x 502         # only the exact /privacy page
check /terms/foo 502         # likewise /terms, /support and /download
check /support/x 502
check /download/ios 502
check /downloads 502
check /TERMS 502               # matching is case-sensitive: index.html would say "page not found"
check /Privacy 502
check /U/demo 502
exit "$fail"
