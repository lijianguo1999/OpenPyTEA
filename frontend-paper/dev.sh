#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
export PYTHONPATH="../src:../backend-paper:../backend${PYTHONPATH:+:$PYTHONPATH}"
export MPLCONFIGDIR="${MPLCONFIGDIR:-$PWD/node_modules/.cache/mpl}"
if [[ ! -d node_modules ]]; then npm ci; fi
PAPER_API_PORT=$("${PYTHON:-python}" - <<'PYTHON'
import socket
with socket.socket() as sock:
    try:
        sock.bind(("127.0.0.1", 8031))
    except OSError:
        sock.bind(("127.0.0.1", 0))
    print(sock.getsockname()[1])
PYTHON
)
export PAPER_API_PORT
health="http://127.0.0.1:$PAPER_API_PORT/api/health"
"${PYTHON:-python}" -m uvicorn workbench:app --host 127.0.0.1 --port "$PAPER_API_PORT" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
for ((i=0; i<120; i++)); do
  kill -0 "$pid" 2>/dev/null || exit 1
  if curl --silent --fail "$health" >/dev/null; then break; fi
  sleep 0.5
done
curl --silent --fail "$health" >/dev/null
npm run dev -- --port "${PAPER_FRONTEND_PORT:-5191}" --strictPort
