#!/bin/sh
# ESKOR container entrypoint.
#
# Why this exists: the backend must write data/db.key, data/keys.json and
# data/server_hmac.key into $ESKOR_DATA_DIR on first boot, and a mounted volume
# arrives owned by root on Railway and Fly.io. If the container runs as a
# non-root user, that write fails and the service crash-loops with a permission
# error that looks like a corrupt key file.
#
# So: normalise ownership of the data directory first, then drop privileges if
# we can, otherwise stay root rather than fail to boot.
set -eu

# Everything this process creates — the SQLCipher DB, its -wal/-shm siblings and
# the materialised key files — should be owner-only from the moment it exists.
# Without this, SQLCipher's db file lands 0644 on the volume even though it is
# encrypted at rest.
umask 077

DATA="${ESKOR_DATA_DIR:-/data}"
RUN_AS="${ESKOR_RUN_AS_USER:-eskor}"
PORT_="${PORT:-8000}"

# Locate the app instead of assuming /app, so the same script works in the
# image (WORKDIR /app) and when run straight from a checkout.
APP_DIR="${ESKOR_APP_DIR:-}"
if [ -z "$APP_DIR" ]; then
  here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
  for cand in "$here/.." /app "$PWD"; do
    if [ -f "$cand/backend/server.py" ]; then APP_DIR="$cand"; break; fi
  done
fi
APP_DIR="${APP_DIR:-/app}"

# Railway passes a service's custom Start Command verbatim, so a start command
# written as `python -m uvicorn ... --port $PORT` can arrive with the literal
# four-character string "$PORT" instead of a number, and uvicorn then dies on an
# invalid port. Recover instead of crash-looping over something cosmetic.
is_port() { case "$1" in ''|*[!0-9]*) return 1 ;; *) [ "$1" -ge 1 ] && [ "$1" -le 65535 ] ;; esac; }
if ! is_port "$PORT_"; then
  if is_port "${PORT:-}"; then
    echo "ESKOR: start command left \$PORT unexpanded ('$PORT_'); using env PORT=$PORT" >&2
    PORT_="$PORT"
  else
    echo "ESKOR: no usable port (got '$PORT_'); falling back to 8000" >&2
    PORT_=8000
  fi
fi

mkdir -p "$DATA" 2>/dev/null || true
chmod 700 "$DATA" 2>/dev/null || true

if [ -n "${ESKOR_DB_KEY:-}" ] && [ "$(printf '%s' "$ESKOR_DB_KEY" | wc -c)" -ne 64 ]; then
  echo "ESKOR: refusing to start — ESKOR_DB_KEY must be 64 hex chars (got $(printf '%s' "$ESKOR_DB_KEY" | wc -c))." >&2
  echo "ESKOR: a wrong key does not fail gently: the DB is unreadable by design." >&2
  exit 1
fi

# Try to hand the volume to the unprivileged user, then verify it is writable.
if command -v chown >/dev/null 2>&1 && id "$RUN_AS" >/dev/null 2>&1; then
  chown -R "$RUN_AS":"$RUN_AS" "$DATA" 2>/dev/null || true
fi
if [ -w "$DATA" ] && command -v su >/dev/null 2>&1 && id "$RUN_AS" >/dev/null 2>&1; then
  if su -s /bin/sh "$RUN_AS" -c "test -w $DATA" 2>/dev/null; then
    echo "ESKOR: data dir $DATA writable by '$RUN_AS' — dropping privileges"
    exec su -s /bin/sh "$RUN_AS" -c "cd '$APP_DIR' && exec python -m uvicorn backend.server:app --host 0.0.0.0 --port $PORT_"
  fi
fi

echo "ESKOR: $DATA not delegable to '$RUN_AS' (volume is root-owned); running as root." >&2
echo "ESKOR: for a hardened deploy chown the volume, or set ESKOR_RUN_AS_USER to a uid that owns it." >&2
cd "$APP_DIR"
exec python -m uvicorn backend.server:app --host 0.0.0.0 --port "$PORT_"
