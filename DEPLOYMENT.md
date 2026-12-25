# ESKOR — Deployment Runbook

The backend is **FastAPI + a SQLCipher file database**. It requires a
**persistent filesystem** and therefore **cannot** run on a stateless
serverless platform (Vercel functions, Lambda, Cloud Run without a volume).
Deploy the backend to Railway / Render / Fly.io / a VPS; deploy only the
static SPA in `public/` to Vercel.

---

## 0. Current deployment status (2026-12-25)

| Piece | Where | URL |
|---|---|---|
| Source | GitHub `dawitad16/Davecreadit` (private), `main` | https://github.com/dawitad16/Davecreadit |
| Backend | Railway (new service for this repo), builds from GitHub | `<BACKEND_URL>` |
| Frontend | Vercel project `davecreadit`, Root Directory `public`, production | https://davecreadit.vercel.app |
| Dev copy | Arena sandbox, uvicorn `:8000`, encrypted DB in `./data/` (temporary — dies with the session) | https://<DEMO_SANDBOX_PREVIEW_HOST> |

**The backend is live on Railway** and Vercel's `/api` rewrite points at it, so
`https://davecreadit.vercel.app/api/security/status` is the authoritative
end-to-end check. Confirm it reports `active_kid` **`k20261216-e77baa`**: a
different id (e.g. `k20261225-*`) means the host-secret variables did not land
and the app minted its own keys into an empty database — the UI looks normal and
every stored ciphertext is unreadable. If that happens, delete `db.key`,
`keys.json` and `server_hmac.key` from the volume (an on-disk key always wins
over the variable; the server warns at startup when they differ), then redeploy.

Earlier Railway projects `Stunning-Sparkle` / `eskor-backend`
(`eskor-backend-production.up.railway.app`) are **dead** — that service failed
every build because a custom Start Command handed uvicorn a literal `$PORT`.
Delete them rather than debug: the fix was to leave Start Command empty.

For any new Railway service, the three settings that matter are:

1. **Attach a Volume** — Service → Settings → **Volume** → mount path `/data`.
   Without it the encrypted DB lives only on the container's ephemeral disk.
   Never add a `VOLUME` instruction to the `Dockerfile` — Railway rejects it.
2. **Add the variables** — Service → Settings → **Variables**:
   `ESKOR_DATA_DIR=/data` plus the three secrets `ESKOR_DB_KEY`,
   `ESKOR_KEYS_JSON`, `ESKOR_SERVER_HMAC_KEY` (base64 of `data/server_hmac.key`).
   Mark the last three as *Secret*. Values: `ESKOR-railway-variables-2026-12-25.txt`
   on the owner's Google Drive, or `eskor-keys/` / the keys tarball in the workspace.
   **Add the volume before the variables** — see the on-disk-wins note above.
3. **Clear any custom Start Command** — it overrides the image `ENTRYPOINT`,
   which is what normalises the root-owned volume and drops privileges. Leave it
   empty (and `railway.json` deliberately sets no `startCommand`).

Two caveats on that pairing, both environmental:

1. **The backend host is a sandbox preview, not a permanent deployment.** The
   sandbox egress allowlist covers only `github.com`, `codeload.github.com`,
   `api.github.com`, `registry.npmjs.org`, `pypi.org` and
   `files.pythonhosted.org`. Railway/Render/Fly resolve and open TCP but their
   **TLS handshake is reset**, as are GitHub release assets (needed for the CLI
   binaries) — so the deploy could not be executed from inside this sandbox
   even with a valid `RAILWAY_TOKEN`. Run **`./scripts/deploy_railway.sh`**
   (§3) on your own machine; the key-materialization path it relies on is
   verified here, and the CLI flags were read from the CLI source, not guessed.
   `Dockerfile`, `railway.json`, `render.yaml` and `fly.toml` are committed.
   If a token was ever pasted into a chat or ticket, **rotate it** after use.
2. **Vercel Deployment Protection is on** for this project
   (`ssoProtection: all_except_custom_domains`) and the deployment reports
   `public: false`. Visits to `*.vercel.app` therefore require a Vercel login.
   To make the demo world-readable, turn off *Password Protection* / *Vercel
   Authentication* in Project → Settings → Deployment Protection.

The backend also serves `public/` itself, so
`<BACKEND_URL>` is a fully same-origin
end-to-end demo of the app (login → dashboard → insurance) that needs no
Vercel rewrite at all — useful for isolating a frontend problem from a backend
one. The sandbox copy at
`https://<DEMO_SANDBOX_PREVIEW_HOST>/` behaves the same way until this
session ends.

To confirm the Vercel → backend proxy is alive, open
`https://davecreadit.vercel.app/api/security/status` and expect the SQLCipher
JSON. If Vercel returns 404 there, `public/vercel.json` is not being read —
check that Root Directory is still `public`.

---

## 1. Secrets (one-time, do this before the first boot)

Three files live in `data/` and are **gitignored — never commit them**:

| File | What it is | How to pass it to the host |
|---|---|---|
| `data/db.key` | SQLCipher raw 256-bit key (64 hex chars) | env var `ESKOR_DB_KEY` |
| `data/keys.json` | envelope DEK registry (wrapped) | env var `ESKOR_KEYS_JSON` |
| `data/server_hmac.key` | KEK root + HMAC + Ed25519 seed (binary) | env var `ESKOR_SERVER_HMAC_KEY` (**base64**) |

`backend/config.py` materialises these into `ESKOR_DATA_DIR` with mode `0600`
at process start if the files are not already there, so no host needs secret
files mounted — plain environment secrets are enough.

```bash
export ESKOR_DB_KEY="$(cat data/db.key)"
export ESKOR_KEYS_JSON="$(tr -d '\n' < data/keys.json)"
export ESKOR_SERVER_HMAC_KEY="$(base64 -w0 data/server_hmac.key)"
```

**If these three values are lost, the database is unrecoverable — by design.**
Back them up separately from the DB (see `docs/SECURITY.md`).

> ⚠️ If you lost the original files, the app will happily mint **new** keys and
> seed a **fresh** database. That is a new tenant, not your data. Always confirm
> `GET /api/security/status` returns the expected `active_kid` after a restore.

### Fresh seed instead of restore

Delete `data/eskor.db*` (keep the keys) and restart — the app reseeds 12
borrowers, 6 businesses, 140 NBE institutions, 40 accounts, ~250 events.

---

## 2. Optional env vars

| Variable | Default | Purpose |
|---|---|---|
| `ESKOR_DATA_DIR` | `<repo>/data` | Where the DB + key files live. Point at your mounted volume. |
| `PORT` | `8000` | uvicorn bind port (Railway/Render/Fly inject this). |
| `ESKOR_CORS_ORIGINS` | *(empty)* | Comma-separated browser origins allowed to call `/api` cross-origin. Leave empty when the SPA is same-origin or proxied through Vercel rewrites. |

---

## 3. Railway — use the script

```bash
npm i -g @railway/cli
export RAILWAY_TOKEN=***        # Dashboard -> Profile -> Tokens
cd /home/user/Davecreadit              # or your clone
./scripts/deploy_railway.sh --dry-run   # review the plan first
./scripts/deploy_railway.sh --project eskor --mount /data
```

The script is non-interactive and idempotent-ish: `railway init` → `railway up
--detach -y` → discover the service → `railway volume add --mount-path /data` →
`railway variable set <KEY> --stdin --skip-deploys` for all four variables →
`railway service redeploy` → `railway domain` → verifies
`/api/security/status` + `/api/audit/verify` and prints the domain.

Flags: `--with-db` also copies the current encrypted DB into the volume (so the
deployment opens *your* data instead of a clean seed); `--service`, `--project`,
`--workspace`, `--mount`, `--no-verify`, `--token-file`.

**Key values never reach argv** — they are piped on stdin, so they do not land
in shell history or `ps`. Values are never echoed; the script prints only the
token's length.

### Deploying from GitHub instead of `railway up`

Railway is now linked to this repo, which is the better long-term path — but two
things must be true, and one of them bit us already:

1. **Railway must build a ref that contains the code.** Its first GitHub build
   was triggered on `main` at `2b10fef5`, which was still the empty starter
   commit (only `README.md`), so the status came back **“Deployment failed”**.
   Either merge PR #1 into `main`, or point the service at
   `arena/fa1c49d8-davecreadit`. This repo deploys from `main`; the code lives
   there only after the merge.
2. **The volume and the four secrets must exist before the app can be useful.**
   With no `ESKOR_*` variables set the backend boots happily and **mints brand
   new keys** into a fresh database — a working-looking instance that is not
   your data and cannot read your ciphertexts. `scripts/deploy_railway.sh` sets
   them; on the dashboard: *Service → Settings → Variables* (add the four keys,
   mark the three secret ones as *Secret*), *Service → Settings → Volume*
   (mount path `/data`), then redeploy.

On a GitHub-linked service, set the variables once and let pushes deploy the
code. Confirm the `active_kid` in `/api/security/status` equals the one in your
`data/keys.json` — matching means the right keys were read.

`docker/entrypoint.sh` handles the container-side gotchas: it refuses to start
if `ESKOR_DB_KEY` is not 64 hex chars, `umask 077`s everything it creates (the
SQLCipher file would otherwise be 0644), normalises ownership of a root-mounted
volume and **then** drops to the unprivileged `eskor` user — Railway and Fly.io
hand over volumes owned by root, so a non-root process cannot create
`data/db.key` inside one, which otherwise looks like a corrupt key file.

### If the Railway build fails

I cannot read Railway's build logs from this sandbox (TLS is reset to
`railway.com` / `api.railway.app` / `upload.railway.app`), so these are the two
commands that will tell us why — paste the output back and I'll fix the cause:

```bash
railway deployment list --json | head -40      # status + message per build
railway logs --json --lines 120                 # runtime log of the last boot
```

Known traps already handled in this repo, in case one regresses:

- **`railway.json` must say `"builder": "DOCKERFILE"`.** With `NIXPACKS` Railway
  silently ignores the `Dockerfile`, and the Nixpacks Python path does not use
  the vendored cp313 wheels. This was the cause of the first `main` failure.
- **No `startCommand` in `railway.json`.** It would override the image
  `ENTRYPOINT` and skip the volume-permission handling.
- **Volume mounted at `/data`** and `ESKOR_DATA_DIR=/data`, or the encrypted DB
  is thrown away on every restart.
- **`pip install -r requirements.txt` needs `pymupdf`.** It has manylinux wheels
  for CPython; if the build host is on an unusual platform it compiles from
  source and needs `gcc`/`make` (present in the `python:3.13-slim` image via
  `build-essential` only if you add it — the vendored path avoids this).

### What I verified vs. what I could not

I could not run this from the sandbox: `api.railway.app`,
`backboard.railway.app` and `upload.railway.app` all complete DNS and TCP but
have their **TLS handshake reset** by the egress allowlist, and the CLI binary
could not be fetched (GitHub releases redirect to `release-assets.githubusercontent.com`,
also reset). So the *deploy itself* is untested from here. What I did verify:

- **CLI flags are not guesses.** I read them from the source of
  `railwayapp/cli` (cloned from GitHub) — `variable set KEY --stdin`,
  `volume add --mount-path`, `volume files upload LOCAL REMOTE --volume`,
  `service list/redeploy/restart --json`, `up --detach --new --path-as-root`,
  and `RAILWAY_TOKEN` as the auth env var (`src/consts.rs`).
- **`railway up` honours `.gitignore` by default** (`src/controllers/upload.rs`
  builds the tarball with `git_ignore` enabled unless `--no-gitignore` is
  passed, plus a `.railwayignore` layer). `data/` is ignored, and I added
  `.railwayignore` so the keys stay out even with `--no-gitignore`. Hard-coded
  excludes are only `.git` and `node_modules`.
- **The host-secret path reproduces the keys exactly.** Simulated an empty
  volume (DB copy, no key files) and supplied only `ESKOR_DB_KEY`,
  `ESKOR_KEYS_JSON`, `ESKOR_SERVER_HMAC_KEY` (base64) as env vars: uvicorn
  materialised all three at `0600`, **byte-identical** (including the 97-byte
  binary root key), then opened the SQLCipher DB and reported the same
  `active_kid k20261216-e77baa`, the same master fingerprint
  `17abd74ae6d39cf8`, Argon2id login, sealed-name decryption, and a valid audit
  chain. That is the whole Railway provisioning model, proven locally.
- **The entrypoint was executed, not just written.** `docker/entrypoint.sh`
  booted the app against a throwaway data dir and produced a correct fresh
  install: SQLCipher `at_rest: true`, `file_is_plaintext: false`, coverage
  12/12 borrowers and 6/6 businesses, new DEK `k20261225-32d735`, `db.key` /
  `keys.json` / `server_hmac.key` all created `0600`. It also correctly refused
  to start when given `ESKOR_DB_KEY=abc123` (exit 1, no damage).
- **A typo'd secret fails safe.** With a syntactically valid but wrong
  `ESKOR_DB_KEY`, startup aborts with `file is not a database` and the DB file
  is left **byte-for-byte unchanged** — no silent reseed, no overwrite.

Not verified from here: the actual Railway build/boot on their runners
(no Docker in this sandbox either). The first `railway logs --json --lines 100`
on a real deploy is still worth watching.

<details>
<summary>Manual equivalent, if you prefer the dashboard</summary>

```bash
railway init --name eskor
railway up --detach --json -y
railway volume add --mount-path /data --json
railway variable set ESKOR_DATA_DIR --stdin --skip-deploys <<< "/data"
cat data/db.key | railway variable set ESKOR_DB_KEY --stdin --skip-deploys
cat data/keys.json | railway variable set ESKOR_KEYS_JSON --stdin --skip-deploys
base64 data/server_hmac.key | railway variable set ESKOR_SERVER_HMAC_KEY --stdin --skip-deploys
railway service redeploy --json
railway domain
```

Then, to deploy from GitHub on every push instead of uploading from your laptop:

```bash
railway service source connect --repo dawitad16/Davecreadit --branch main --service <svc>
```
(Still upload the four secrets once — Railway does not read them from git.)
</details>


## 4. Render

```bash
render/blueprint render.yaml          # dashboard: New → Blueprint → point at the repo
```
`render.yaml` already declares a 1 GB disk mounted at `/var/data`. **Disks
require a paid instance type** — on a free instance the filesystem is ephemeral
and the encrypted DB is lost on every restart.

## 5. Fly.io

```bash
fly launch --no-deploy -c fly.toml
fly volumes create eskor_data --size 1 --region fra
fly secrets set ESKOR_DB_KEY="$ESKOR_DB_KEY" \
                ESKOR_KEYS_JSON="$ESKOR_KEYS_JSON" \
                ESKOR_SERVER_HMAC_KEY="$ESKOR_SERVER_HMAC_KEY"
fly deploy
```

## 5b. Production topology must be in-country

The Railway + Vercel pairing in §3–§8 is a **development and demonstration** topology. It
hosts in `iad1` (Virginia). Two rules make that unacceptable for a live rail:

- **Proclamation 1321/2024 Art. 22** — personal data is processed in Ethiopia; prior approval
  is required for cross-border transfer of sensitive personal data.
- **NBE Directive SBB/94/2025 Part 5** — all customer and core-banking data, **primary and
  backup**, is stored and processed in Ethiopia; cross-border transfer needs prior NBE approval.

So before any institution's real records enter the system, deploy with
`docker/docker-compose.incountry.yml` + `docker/nginx.incountry.conf` on a host physically in
Ethiopia, and treat the foreign topology as a staging environment only. The compose file keeps
every byte on the origin: no CDN, no third-party analytics, no cross-region replication,
read-only container root, `cap_drop: ALL`, loopback-only backend, and API access logs disabled
because query strings can carry a session or API-key fallback.

Two things this does **not** solve, both already listed as gaps: HSM/KMS custody of the KEK
(gap G1) and an Ethiopian National PKI TLS chain plus mTLS for member endpoints (gap G2).

## 6. VPS (Docker)

```bash
docker build -t eskor .
docker run -d --name eskor --restart unless-stopped \
  -p 8000:8000 -v eskor-data:/data \
  -e ESKOR_DATA_DIR=/data \
  -e ESKOR_DB_KEY="$ESKOR_DB_KEY" \
  -e ESKOR_KEYS_JSON="$ESKOR_KEYS_JSON" \
  -e ESKOR_SERVER_HMAC_KEY="$ESKOR_SERVER_HMAC_KEY" \
  eskor
```

## 7. Bare VPS (no Docker)

```bash
git clone <this repo> && cd eskor
python3.13 -m venv .venv && . .venv/bin/activate
pip install --no-index --find-links vendor/wheels sqlcipher3-binary argon2-cffi \
  || pip install sqlcipher3-binary argon2-cffi
pip install -r requirements.txt
export ESKOR_DB_KEY=... ESKOR_KEYS_JSON=... ESKOR_SERVER_HMAC_KEY=...
./run.sh
```
The vendored wheels in `vendor/wheels/` are **cp313 manylinux** — they install
offline on Python 3.13 x86-64. On another Python version pip falls back to PyPI.

---

## 8. Frontend (Vercel)

`public/` is a static SPA with no build step. Deploy it with
**Root Directory = `public`** so `public/vercel.json` is picked up.

Two mechanisms are in place, and either alone is enough:

1. **`vercel.json` rewrites (preferred).** The SPA stays same-origin, so no CORS
   and no preflight, and the backend's `connect-src 'self'` CSP still applies:

   ```json
   { "rewrites": [
       { "source": "/api/(.*)",    "destination": "https://YOUR_BACKEND_HOST/api/$1" },
       { "source": "/assets/(.*)", "destination": "https://YOUR_BACKEND_HOST/assets/$1" } ] }
   ```

   **Replace `YOUR_BACKEND_HOST` after Step 3–6 and redeploy.** Until then it
   points at the sandbox preview host used during this handoff deployment.

2. **`assets/config.js` origin shim (fallback).** `public/assets/config.js`
   resolves where `/api` and `/assets` live and is loaded by `index.html`
   instead of the app bundles directly; it then injects `i18n.js` and `app.js`
   in dependency order and patches `fetch` so every relative `/api/...` call is
   rewritten to the backend origin. Leave `BACKEND = ""` when the backend serves
   the SPA itself (the default — `./run.sh`, Docker, Fly). Set it to the
   deployed https URL (never `localhost`) when the folder is hosted apart from
   the API on a host that cannot proxy. You can also set it at runtime with
   `window.ESKOR_BACKEND = "https://…"` before `config.js` runs.

   This is deliberately an **external** file: the backend's CSP is
   `script-src 'self'`, which would block an inline bootstrap on the
   same-origin path.

### First-time Vercel setup

Vercel must be allowed to read this GitHub repository before it can deploy it.
If a deploy fails with *“You need to add a Login Connection to your GitHub
account first”*, open Vercel → **Account Settings → Authentication → Login
Connections → GitHub → Connect/Install** and grant access to the repo. After
that, `Root Directory = public` + a production deploy is all that is needed.

✅ Done for this handoff: project `davecreadit` is linked to
`dawitad16/Davecreadit` with **Root Directory = `public`**, and production is
deployed from commit `01951b1`. Vercel published only the 6 files under
`public/` (verified from the build log + the git tree at that SHA) — no backend
source, no keys, no database.

**Root Directory must stay `public`.** With the repo root as the publish
directory Vercel would serve `backend/*.py` as static files.

To redeploy after a merge to `main`: Vercel → project `davecreadit` → Deployments
→ **Promote** the new build, or re-run a production deploy against `main`.

If you use the shim to call the backend cross-origin, set
`ESKOR_CORS_ORIGINS=https://your-app.vercel.app` on the backend — it then emits
the CORS headers itself (`Authorization`, `X-API-Key`, `X-Auth-Token`,
`Content-Type`, and `Content-Disposition` for PDF downloads).


---

## 9. Post-deploy verification

```bash
B=https://YOUR_BACKEND_HOST
curl -s $B/api/security/status   # engine=SQLCipher, at_rest=true, coverage 100%
curl -s $B/api/audit/verify      # valid=true, seals_valid=true
```

Then the five suites (they honour `ESKOR_BASE`):

```bash
export ESKOR_BASE=$B
python3 scripts/security_test.py
python3 scripts/ui_test.py
python3 scripts/ui_test_features.py
python3 scripts/ui_test_insurance.py
python3 scripts/ui_test_responsive.py
```

---

## 10. Production hardening still outstanding

`docs/SECURITY.md` §7 keeps an honest gap register. Before real financial
traffic: HSM/KMS custody for the KEK, National PKI TLS + mTLS for institution
endpoints, tested encrypted backups + DR, INSA 1426/2026 cyber-audit, 48h CERT
runbook, privileged-access MFA, DPIA/DPO under PDP 1321/2024.
