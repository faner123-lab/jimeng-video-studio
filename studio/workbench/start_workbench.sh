#!/usr/bin/env bash
set -euo pipefail

OPEN_BROWSER=0
for arg in "$@"; do
  if [ "$arg" = "--open-browser" ] || [ "$arg" = "-OpenBrowser" ]; then
    OPEN_BROWSER=1
  fi
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
STUDIO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PORT="${JIMENG_WB_PORT:-8777}"
WORKBENCH_URL="http://127.0.0.1:${PORT}"
HEALTH_URL="${WORKBENCH_URL}/api/health"
RUNTIME_DIR="${STUDIO_ROOT}/runtime"
STDOUT_LOG="${RUNTIME_DIR}/workbench_stdout.log"
STDERR_LOG="${RUNTIME_DIR}/workbench.log"

mkdir -p "$RUNTIME_DIR"

is_healthy() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1
  else
    python3 -c "import urllib.request, sys; urllib.request.urlopen('$HEALTH_URL', timeout=2); sys.exit(0)" >/dev/null 2>&1
  fi
}

if ! is_healthy; then
  PY_EXE="$(command -v python3 || command -v python || true)"
  if [ -z "$PY_EXE" ]; then
    echo "ERROR: python3 not found in PATH" >&2
    exit 1
  fi
  JIMENG_STUDIO_ROOT="$STUDIO_ROOT" JIMENG_WB_PORT="$PORT" \
    nohup "$PY_EXE" "$SCRIPT_DIR/server.py" >"$STDOUT_LOG" 2>"$STDERR_LOG" &
  for _ in $(seq 1 24); do
    sleep 0.25
    if is_healthy; then
      break
    fi
  done
fi

if ! is_healthy; then
  echo "ERROR: Failed to start Jimeng Studio Workbench on ${WORKBENCH_URL}. Check ${STDERR_LOG}" >&2
  exit 1
fi

echo "Jimeng Studio Workbench is running at ${WORKBENCH_URL}"
if [ "$OPEN_BROWSER" -eq 1 ]; then
  if [ "$(uname -s)" = "Darwin" ]; then
    open "$WORKBENCH_URL" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$WORKBENCH_URL" >/dev/null 2>&1 || true
  fi
fi
