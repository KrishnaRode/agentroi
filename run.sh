#!/usr/bin/env bash
# AgentROI launcher for macOS and Linux.
#   ./run.sh          start the workbench
#   ./run.sh cli ...  run the command line only, for example: ./run.sh cli demo
set -euo pipefail
cd "$(dirname "$0")"

info() { printf "\033[36m›\033[0m %s\n" "$1"; }
ok()   { printf "\033[32m✓\033[0m %s\n" "$1"; }
die()  { printf "\033[31m✗ %s\033[0m\n" "$1" >&2; exit 1; }

if [ -f .env ]; then set -a; . ./.env; set +a; fi
export BACKEND_PORT="${BACKEND_PORT:-8000}" FRONTEND_PORT="${FRONTEND_PORT:-3000}"
export NEXT_PUBLIC_API_URL="http://127.0.0.1:${BACKEND_PORT}" NEXT_TELEMETRY_DISABLED=1
OLLAMA_URL="${OLLAMA_BASE_URL:-http://127.0.0.1:11434}"

# --- backend dependencies (network needed the first time only)
if command -v uv >/dev/null 2>&1; then
  (cd backend && uv sync --quiet --frozen)
else
  PY=""
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then PY="$c"; break; fi
  done
  [ -n "$PY" ] || die "Python 3.11 or newer is required. Get it from https://www.python.org/downloads/"
  if [ ! -x backend/.venv/bin/agentroi ]; then
    info "Installing backend dependencies"
    "$PY" -m venv backend/.venv
    backend/.venv/bin/pip install --quiet -e backend
  fi
fi
ok "Backend ready"

# --- Ollama
if ! curl -fsS -m 3 "$OLLAMA_URL/api/version" >/dev/null 2>&1; then
  command -v ollama >/dev/null 2>&1 || die "Ollama is not installed. Get it from https://ollama.com/download"
  info "Starting Ollama"
  nohup ollama serve >/dev/null 2>&1 &
  for _ in $(seq 1 30); do curl -fsS -m 2 "$OLLAMA_URL/api/version" >/dev/null 2>&1 && break; sleep 1; done
  curl -fsS -m 3 "$OLLAMA_URL/api/version" >/dev/null 2>&1 || die "Ollama did not start. Run 'ollama serve' in another terminal to see why."
fi
ok "Ollama is running"

for model in "${AGENTROI_SMALL_MODEL:-qwen3:4b-instruct}" "${AGENTROI_STRONG_MODEL:-qwen3:8b}"; do
  if curl -fsS "$OLLAMA_URL/api/tags" | grep -qF "\"$model\""; then
    ok "Model $model"
  else
    printf "Model %s is not installed. Download it now? This can be several GB. [y/N] " "$model"
    read -r answer </dev/tty 2>/dev/null || answer=n
    case "$answer" in
      y|Y) ollama pull "$model" ;;
      *) info "Skipped. Install it later with: ollama pull $model" ;;
    esac
  fi
done

if [ "${1:-}" = "cli" ]; then
  shift
  exec backend/.venv/bin/agentroi "$@"
fi

# --- frontend
command -v npm >/dev/null 2>&1 || die "Node.js 20 or newer is required for the workbench. Get it from https://nodejs.org or use: ./run.sh cli demo"
if [ ! -d frontend/node_modules ]; then
  info "Installing frontend dependencies"
  (cd frontend && npm ci --no-audit --no-fund)
fi

port_free() { ! (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
port_free "$BACKEND_PORT" || die "Port $BACKEND_PORT is in use. Try: BACKEND_PORT=8010 ./run.sh"
port_free "$FRONTEND_PORT" || die "Port $FRONTEND_PORT is in use. Try: FRONTEND_PORT=3010 ./run.sh"

# The API address is compiled into the page, so a build is reused only for the same address and sources.
stamp="$NEXT_PUBLIC_API_URL"
if [ "$(cat frontend/.next/agentroi-stamp 2>/dev/null)" != "$stamp" ] ||
   [ -n "$(find frontend/app frontend/components frontend/lib frontend/app.config.ts -newer frontend/.next/agentroi-stamp 2>/dev/null)" ]; then
  info "Building the workbench"
  (cd frontend && npm run --silent build >/dev/null) || die "The build failed. Run 'npm run build' in frontend/ to see why."
  echo "$stamp" > frontend/.next/agentroi-stamp
fi

backend/.venv/bin/agentroi serve --port "$BACKEND_PORT" & BACK=$!
(cd frontend && exec node_modules/.bin/next start -H 127.0.0.1 -p "$FRONTEND_PORT" >/dev/null) & FRONT=$!
stop() { trap - INT TERM EXIT; kill "$BACK" "$FRONT" 2>/dev/null || true; wait "$BACK" "$FRONT" 2>/dev/null || true; }
trap 'stop; exit 0' INT TERM
trap stop EXIT

for _ in $(seq 1 60); do
  kill -0 "$BACK" 2>/dev/null || die "The backend stopped during startup."
  kill -0 "$FRONT" 2>/dev/null || die "The workbench stopped during startup."
  if curl -fsS -m 2 "$NEXT_PUBLIC_API_URL/api/health" >/dev/null 2>&1 && curl -fsS -m 2 "http://127.0.0.1:$FRONTEND_PORT" >/dev/null 2>&1; then break; fi
  sleep 0.5
done
ok "AgentROI is ready: http://localhost:$FRONTEND_PORT   (API docs: $NEXT_PUBLIC_API_URL/docs)"
info "Press Ctrl+C to stop. Everything runs offline from here."
# Stop both if either one dies. 'wait -n' is missing from the bash that ships with macOS.
while kill -0 "$BACK" 2>/dev/null && kill -0 "$FRONT" 2>/dev/null; do sleep 1; done
die "A server stopped unexpectedly."
