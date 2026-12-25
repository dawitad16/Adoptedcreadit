"""ESKOR configuration.

Key material lives in ``data/`` and is NEVER committed to git (see .gitignore).
On hosts that surface secrets as environment variables — Railway, Render,
Fly.io, or a systemd unit — set the matching ``ESKOR_*`` variable and the file
is materialised into ``DATA_DIR`` with 0600 permissions at process start, before
any crypto module reads it. Existing on-disk copies always win, so this is a
provisioning convenience, not a rotation mechanism (use scripts/rotate_keys.py
for that).

    ESKOR_DATA_DIR            alternate data directory (e.g. /var/lib/eskor)
    ESKOR_DB_KEY              64 hex chars  -> data/db.key
    ESKOR_KEYS_JSON           JSON text     -> data/keys.json
    ESKOR_SERVER_HMAC_KEY     base64        -> data/server_hmac.key
"""
import base64
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ESKOR_DATA_DIR") or (ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "eskor.db"
KEY_PATH = DATA_DIR / "server_hmac.key"

# env var -> (filename under DATA_DIR, encoding)
_SECRET_ENV = (
    ("ESKOR_DB_KEY", "db.key", "text"),
    ("ESKOR_KEYS_JSON", "keys.json", "text"),
    ("ESKOR_SERVER_HMAC_KEY", "server_hmac.key", "base64"),
)


def _materialize_secrets_from_env() -> None:
    """Write host-provided key material into DATA_DIR (0600) if not already there."""
    for env_name, filename, encoding in _SECRET_ENV:
        value = os.environ.get(env_name)
        if not value:
            continue
        target = DATA_DIR / filename
        if target.exists() and target.stat().st_size > 0:
            # The on-disk copy wins, so a stale key left on a volume by an early
            # boot silently overrides the variable an operator just set — the
            # app then runs and every old ciphertext fails to decrypt, with no
            # hint why. Say so (names only, never values).
            on_disk = target.read_bytes()
            want = value.strip().encode() if encoding == "text" else b""
            if encoding == "text" and on_disk.strip() != want:
                print(f"ESKOR WARNING: {filename} on disk differs from ${env_name}; "
                      f"using the file. Delete it from the volume to apply the variable.",
                      flush=True)
            elif encoding != "text":
                try:
                    import base64 as _b64
                    if _b64.b64decode("".join(value.split()), validate=True) != on_disk:
                        print(f"ESKOR WARNING: {filename} on disk differs from ${env_name}; "
                              f"using the file. Delete it from the volume to apply the variable.",
                              flush=True)
                except Exception:
                    pass
            continue                                   # already provisioned on disk
        if encoding == "text":
            payload = value.strip().encode()
        else:
            # Hosts differ on whether they preserve newlines in secrets, and
            # `base64` wraps at 76 columns by default. Drop all whitespace.
            compact = "".join(value.split())
            try:
                payload = base64.b64decode(compact, validate=True)
            except Exception as exc:                    # noqa: BLE001 - clear message beats a traceback
                raise RuntimeError(f"{env_name} is not valid base64: {exc}") from exc
        if filename == "db.key" and len(payload) != 64:
            raise RuntimeError(f"{env_name} must be 64 hex chars (256-bit raw key)")
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass


_materialize_secrets_from_env()

# Comma-separated list of browser origins allowed to call /api cross-origin
# (only needed if the frontend is NOT same-origin/proxied to this backend).
# Empty = same-origin only, matching the hardened default.
CORS_ORIGINS = [o.strip() for o in os.environ.get("ESKOR_CORS_ORIGINS", "").split(",") if o.strip()]

# Token lifetime (seconds)
TOKEN_TTL = 8 * 3600

# Rate limits
GLOBAL_RATE = (600, 60)            # requests / window for any client (generous: preview proxies share an IP)
INSTITUTION_RATE = (120, 60)       # pulls / window per institution
CONSENT_FAIL_LIMIT = (5, 300)      # failed consent checks / window per actor

# Live simulator
SIM_INTERVAL_SECONDS = 1.0
PRUNE_EVERY_SECONDS = 30.0
