#!/usr/bin/env bash
# Start the Ticketboard (:8502) and the Standup Copilot (:8501) together, using the project's .venv
# (so it works whatever conda/venv is active in the terminal). Both listen on localhost only.
# Usage: npm run dev   (or: bash scripts/dev.sh). Ctrl+C stops both.
set -u
cd "$(dirname "$0")/.."

PY=.venv/bin/python
if [ ! -x "$PY" ]; then
  echo "No .venv found. Create it once with:"
  echo "  python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

export PYTHONUNBUFFERED=1
pids=()

stop() {
  trap - INT TERM EXIT
  echo
  echo "Stopping..."
  [ ${#pids[@]} -gt 0 ] && kill -TERM "${pids[@]}" 2>/dev/null
  wait 2>/dev/null
  exit 0
}
trap stop INT TERM EXIT

port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
prefix() { awk -v p="$1" '{ print p " " $0; fflush() }'; }

if port_busy 8502; then
  echo "[board]   already running on :8502, leaving it as is"
else
  "$PY" board_app/server.py > >(prefix "[board]  ") 2>&1 &
  pids+=($!)
fi

if port_busy 8501; then
  echo "[copilot] already running on :8501, leaving it as is"
else
  "$PY" -m streamlit run app.py --server.port 8501 --server.address localhost --server.headless true \
    > >(prefix "[copilot]") 2>&1 &
  pids+=($!)
fi

# Open both in the browser once they answer.
for _ in $(seq 1 40); do
  curl -s -o /dev/null http://localhost:8502/ && curl -s -o /dev/null http://localhost:8501/ && break
  sleep 0.5
done
echo
echo "  Copilot:     http://localhost:8501"
echo "  Ticketboard: http://localhost:8502"
echo "  Press Ctrl+C to stop both."
echo
[ -z "${NO_OPEN:-}" ] && command -v open >/dev/null && open http://localhost:8501 http://localhost:8502

# Exit (and stop the other app) as soon as either one dies, e.g. a crash on startup.
while [ ${#pids[@]} -gt 0 ]; do
  for p in "${pids[@]}"; do kill -0 "$p" 2>/dev/null || { echo "An app exited; stopping the other."; stop; }; done
  sleep 1
done
wait
