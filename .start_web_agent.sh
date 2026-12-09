#!/usr/bin/env bash
# ZF3D Agent - POSIX launcher (Linux/macOS). Semantic counterpart of .start_web_agent.bat
# Requirements: Python >= 3.11 (aligned with server/doctor.py MIN_PY)
set -u

cd "$(dirname "$0")" || exit 1

# ===== UTF-8 environment (aligns with .bat PYTHONUTF8/PYTHONIOENCODING) =====
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8

# ===== Egress broker (REQUIRED mode since 2026-12-05 soak): gate+network in separate process =====
# server process no longer fetches directly; broker missing = feature fetches fail-closed.
# engine model calls are NOT broker-transported (gate-only pre-check).
export ZF_EGRESS_BROKER=required

# ===== Interpreter selection: ZF_PYTHON override > python3.11 > python3 > python =====
if [ -n "${ZF_PYTHON:-}" ]; then
  PY_CANDIDATES="$ZF_PYTHON"
else
  PY_CANDIDATES="python3.11 python3 python"
fi
PY=""
for C in $PY_CANDIDATES; do
  if command -v "$C" >/dev/null 2>&1; then PY="$C"; break; fi
done
if [ -z "$PY" ]; then
  echo "[ERROR] No python interpreter found. Set ZF_PYTHON=/path/to/python3.11" >&2
  exit 1
fi

# ===== Version gate: Python >= 3.11 (must match server/doctor.py MIN_PY) =====
VER=$("$PY" -c 'import sys; print("%d %d" % sys.version_info[:2])')
MAJ=${VER%% *}
MIN=${VER##* }
if [ "$MAJ" -lt 3 ] || { [ "$MAJ" -eq 3 ] && [ "$MIN" -lt 11 ]; }; then
  echo "[ERROR] Python >= 3.11 required, got $($PY -V 2>&1). Set ZF_PYTHON to override." >&2
  exit 1
fi

# ===== Read port from private/port.json (must match server/config.py) =====
PORT=$("$PY" -c 'import json; print(json.load(open("private/port.json")).get("api_port", 8630))' 2>/dev/null || echo 8630)

# server.py resolves port conflicts itself; do NOT kill stale processes by pid here
# (a stale pid may point to an unrelated process). Same policy as the .bat.

# ===== Pre-flight: import-check all server code before launching =====
while true; do
  if "$PY" -c "import sys; sys.path.insert(0, 'server'); import handler_routes" >/dev/null 2>&1; then
    break
  fi
  echo "[PreFlight] Server code cannot be loaded yet - AI may still be editing. Retry in 10s..."
  sleep 10
done

echo "[Start] Python : $($PY -V 2>&1)"
echo "[Start] Port   : $PORT"
echo "[Start] URL    : http://127.0.0.1:$PORT/"
echo "[Start] Ctrl+C stops (exec passes signals straight to the server)."

# Foreground exec: signals (INT/TERM) go directly to the server process.
exec "$PY" server/server.py
