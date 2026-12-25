# ESKOR backend — FastAPI + SQLCipher (needs a persistent filesystem: NOT serverless)
#
# Build (offline-safe: SQLCipher/Argon2 come from the vendored wheels first):
#   docker build -t eskor .
# Run with a persistent volume for the encrypted DB + key material:
#   docker run -d -p 8000:8000 -v eskor-data:/data \
#     -e ESKOR_DATA_DIR=/data \
#     -e ESKOR_DB_KEY="$(cat data/db.key)" \
#     -e ESKOR_KEYS_JSON="$(cat data/keys.json)" \
#     -e ESKOR_SERVER_HMAC_KEY="$(base64 -w0 data/server_hmac.key)" \
#     eskor
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first so the layer is cached across code changes.
COPY requirements.txt ./
COPY vendor ./vendor
RUN (pip install --no-index --find-links vendor/wheels sqlcipher3-binary argon2-cffi \
     || pip install sqlcipher3-binary argon2-cffi) \
 && pip install -r requirements.txt

# Application code. `data/` is intentionally NOT copied (see .dockerignore) —
# key material arrives via ESKOR_* env vars and is written into the mounted
# volume at boot by backend/config.py.
COPY backend ./backend
COPY public ./public
COPY scripts ./scripts
COPY docs ./docs
COPY docker ./docker
COPY README.md run.sh ./

# Persistent, encryption-at-rest home. Mount a volume here in production.
ENV ESKOR_DATA_DIR=/data \
    PORT=8000
RUN useradd --create-home --shell /usr/sbin/nologin eskor \
 && mkdir -p /data \
 && chown -R eskor:eskor /data /app \
 && chmod +x docker/entrypoint.sh
# No VOLUME instruction on purpose. Railway's Dockerfile validator rejects it
# outright ("docker VOLUME at Line 45 is not supported, use Railway Volumes")
# and the whole build fails before anything compiles. Persistence is configured
# on the platform instead: Service -> Settings -> Volume -> mount path /data.
# On plain Docker/Fly you get the same effect with `docker run -v
# eskor-data:/data` or fly.toml's [mounts] block, both of which are in this repo.

# NOTE: intentionally starts as root. Railway and Fly.io hand over a mounted
# volume owned by root; a non-root process cannot create data/db.key inside it,
# which shows up as a crash-loop that looks like a corrupt key file. The
# entrypoint chowns the volume to the unprivileged `eskor` user and drops
# privileges when it can, and only stays root if that is impossible. Override
# with ESKOR_RUN_AS_USER, or pre-own the volume and this becomes a no-op.
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,os;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/api/security/status',timeout=4)"

ENTRYPOINT ["/app/docker/entrypoint.sh"]
