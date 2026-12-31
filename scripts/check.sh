#!/usr/bin/env bash
# Every check that must pass before a commit. CI runs the same steps.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"

echo "==> server: ruff + pytest"
cd "$root/server"
uv sync --locked --quiet
uv run ruff check .
uv run ruff format --check .
if [ -z "${COACHW_TEST_DATABASE_URL:-}" ]; then
  echo "    note: COACHW_TEST_DATABASE_URL unset, PostgreSQL tests are skipped (CI runs them)"
fi
uv run pytest -q

if command -v npm >/dev/null 2>&1; then
  echo "==> web: lint + typecheck + unit tests + build"
  cd "$root/web"
  [ -d node_modules ] || npm ci --no-audit --no-fund
  npm run check
  if node -e "const {chromium}=require('playwright');process.exit(require('fs').existsSync(chromium.executablePath())?0:1)" 2>/dev/null; then
    echo "==> web: headless browser smoke (390x844 + 1280x800)"
    npm run smoke
  else
    echo "==> web: smoke skipped (run: cd web && npx playwright install chromium)"
  fi
else
  echo "==> web: skipped (npm not found)"
fi

if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  echo "==> deploy: Caddy image + routes"
  docker build -q -t coachw-caddy:local "$root/web" >/dev/null
  "$root/deploy/check-caddy.sh" coachw-caddy:local
else
  echo "==> deploy: Caddy check skipped (needs docker; CI runs it)"
fi

if command -v swift >/dev/null 2>&1; then
  echo "==> apple/CoachKit: swift test"
  cd "$root/apple/CoachKit"
  swift test --quiet
else
  echo "==> apple/CoachKit: skipped (swift not found)"
fi

if command -v xcodegen >/dev/null 2>&1 && command -v xcodebuild >/dev/null 2>&1; then
  echo "==> apple apps: simulator build"
  "$root/scripts/build-apple.sh"
else
  echo "==> apple apps: skipped (needs xcodegen and xcodebuild)"
fi
