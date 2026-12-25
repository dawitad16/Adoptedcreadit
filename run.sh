#!/usr/bin/env bash
# ESKOR — start the app (web + API on port 8000)
set -euo pipefail
cd "$(dirname "$0")"

# Core deps
if ! python3 -c "import fastapi, uvicorn, cryptography, fpdf, PIL" 2>/dev/null; then
  echo "Installing dependencies…"
  pip install --quiet fastapi "uvicorn[standard]" cryptography fpdf2 pillow
fi

# Encryption deps (SQLCipher whole-DB encryption + Argon2id PIN hashing).
# Prefer the vendored wheels (offline-proof, versions pinned in vendor/wheels/).
if ! python3 -c "import sqlcipher3, argon2" 2>/dev/null; then
  echo "Installing encryption dependencies (SQLCipher, Argon2)…"
  pip install --quiet --no-index --find-links vendor/wheels sqlcipher3-binary argon2-cffi \
    || pip install --quiet sqlcipher3-binary argon2-cffi
fi

PORT="${PORT:-8000}"
echo "ESKOR starting on http://localhost:${PORT}"
exec python3 -m uvicorn backend.server:app --host 0.0.0.0 --port "${PORT}"
