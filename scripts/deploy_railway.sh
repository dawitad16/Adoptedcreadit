#!/usr/bin/env bash
# ESKOR -> Railway, non-interactive. Keys are delivered as secrets over stdin
# and never appear in argv, logs, or the uploaded tarball.
#
#   export RAILWAY_TOKEN=***          # or: --token-file /path/to/token
#   ./scripts/deploy_railway.sh [options]
#
# Options
#   --project NAME     Railway project name        (default: eskor)
#   --service NAME     Railway service name        (default: autodetected)
#   --workspace NAME   Workspace to create it in   (default: your only/first)
#   --mount PATH       Volume mount path           (default: /data)
#   --with-db          Also copy data/eskor.db into the volume so the deployed
#                      instance opens THIS database instead of reseeding
#   --no-verify        Skip the post-deploy HTTPS checks
#   --dry-run          Print the plan and exit
#
# Why a volume: the backend is FastAPI + SQLCipher, a file database. Without a
# persistent volume the encrypted DB is lost on every restart, and the app
# silently reseeds a fresh one — which looks like "my data disappeared".
#
# Needs the railway CLI: npm i -g @railway/cli
set -euo pipefail

PROJECT=eskor
SERVICE=""
WORKSPACE=""
MOUNT=/data
WITH_DB=0
VERIFY=1
DRY=0
TOKEN_FILE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --project)    PROJECT="$2"; shift 2 ;;
    --service)    SERVICE="$2"; shift 2 ;;
    --workspace)  WORKSPACE="$2"; shift 2 ;;
    --mount)      MOUNT="$2"; shift 2 ;;
    --with-db)    WITH_DB=1; shift ;;
    --no-verify)  VERIFY=0; shift ;;
    --dry-run)    DRY=1; shift ;;
    --token-file) TOKEN_FILE="$2"; shift 2 ;;
    -h|--help)    sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/.."
say() { printf '  %s\n' "$*"; }
first_field() {  # $1 = file, $2 = key to look for  -> first string value found
  python3 - "$1" "$2" <<'PY'
import json, sys
path, want = sys.argv[1], sys.argv[2]
try:
    d = json.load(open(path))
except Exception:
    raise SystemExit("")
def find(x):
    if isinstance(x, dict):
        if want in x and isinstance(x[want], str):
            return x[want]
        for v in x.values():
            r = find(v)
            if r: return r
    elif isinstance(x, list):
        for v in x:
            r = find(v)
            if r: return r
    return ""
print(find(d))
PY
}

echo "ESKOR → Railway deploy"

# ── 0. preflight ────────────────────────────────────────────────────────────
if command -v railway >/dev/null; then
  say "railway CLI $(railway --version 2>&1 | head -1)"
elif [[ $DRY -eq 0 ]]; then
  echo "ERROR: railway CLI not found. npm i -g @railway/cli" >&2; exit 1
else
  say "railway CLI not installed (fine for --dry-run)"
fi
command -v python3 >/dev/null || { echo "ERROR: python3 required" >&2; exit 1; }

if [[ -n "$TOKEN_FILE" && -z "${RAILWAY_TOKEN:-}" ]]; then
  RAILWAY_TOKEN="$(tr -d '\n' < "$TOKEN_FILE")"; export RAILWAY_TOKEN
fi
if [[ -z "${RAILWAY_TOKEN:-}" ]]; then
  if [[ $DRY -eq 0 ]]; then
    echo "ERROR: set RAILWAY_TOKEN (Dashboard → Profile → Tokens)." >&2; exit 1
  fi
  say "RAILWAY_TOKEN: not set (fine for --dry-run)"
else
  say "RAILWAY_TOKEN: present (${#RAILWAY_TOKEN} chars) — value not printed"
fi

missing=()
for k in db.key keys.json server_hmac.key; do [[ -f "data/$k" ]] || missing+=("data/$k"); done
if [[ ${#missing[@]} -gt 0 ]]; then
  echo "ERROR: missing key material: ${missing[*]}" >&2
  echo "Restore it from your offline backup. There is no recovery path without it." >&2
  exit 1
fi
[[ -f Dockerfile ]] || { echo "ERROR: Dockerfile not found" >&2; exit 1; }
say "keys found: db.key ($(wc -c < data/db.key | tr -d ' ') chars), keys.json, server_hmac.key"
say "exclusions: .gitignore + .railwayignore keep data/ out of 'railway up'"

if [[ $DRY -eq 1 ]]; then
  echo; echo "DRY RUN — plan:"
  say "1. railway init --name $PROJECT --json"
  say "2. railway up --detach --json -y             (code only; data/ excluded)"
  say "3. railway service list --json               (discover service name)"
  say "4. printf 'eskor-data' | railway volume add --mount-path $MOUNT --service <svc> --json"
  say "5. railway variable set <KEY> --stdin --skip-deploys  x4 (values via stdin)"
  say "6. railway service redeploy --service <svc>  (build with secrets present)"
  say "7. railway domain --json                     (public https URL)"
  if [[ $WITH_DB -eq 1 ]]; then say "8. railway volume files upload data/eskor.db /eskor.db + service restart"; fi
  if [[ $VERIFY -eq 1 ]]; then say "9. curl <domain>/api/security/status and /api/audit/verify"; fi
  exit 0
fi

# ── 1. project ──────────────────────────────────────────────────────────────
echo; echo "[1/8] project '$PROJECT'"
if railway init --name "$PROJECT" ${WORKSPACE:+--workspace "$WORKSPACE"} --json > /tmp/eskor_init.json 2>&1; then
  say "created/linked"
else
  say "init returned non-zero (project may already exist) — linking"
  railway link --project "$PROJECT" >/dev/null 2>&1 || railway link >/dev/null 2>&1 || true
fi

# ── 2. upload the code ──────────────────────────────────────────────────────
echo "[2/8] upload code"
railway up --detach --json -y > /tmp/eskor_up.json 2>&1 || {
  echo "ERROR: upload failed:"; tail -15 /tmp/eskor_up.json >&2; exit 1; }
say "uploaded (secrets excluded by ignore rules)"

# ── 3. discover the service ────────────────────────────────────────────────
echo "[3/8] service"
if [[ -z "$SERVICE" ]]; then
  railway service list --json > /tmp/eskor_svc.json 2>&1 || true
  SERVICE=$(first_field /tmp/eskor_svc.json name)
fi
[[ -n "$SERVICE" ]] || { echo "ERROR: could not determine service name — pass --service NAME" >&2; exit 1; }
say "service: $SERVICE"

# ── 4. persistent volume ───────────────────────────────────────────────────
echo "[4/8] volume at $MOUNT"
printf 'eskor-data\n' | railway volume add --mount-path "$MOUNT" --service "$SERVICE" --json > /tmp/eskor_vol.json 2>&1 \
  || say "volume add non-zero (it may already exist) — continuing"
railway volume list --json > /tmp/eskor_vols.json 2>&1 || true
VOL=$(first_field /tmp/eskor_vols.json name)
say "volume: ${VOL:-undetermined — verify in the dashboard that $MOUNT is mounted}"

# ── 5. secrets (stdin only) ────────────────────────────────────────────────
echo "[5/8] secrets"
set_secret() {  # $1 = KEY ; stdin = value
  if railway variable set "$1" --stdin --service "$SERVICE" --skip-deploys --json >/dev/null 2>/tmp/eskor_v_err; then
    say "$1: set"
  else
    say "$1: FAILED — $(head -c 200 /tmp/eskor_v_err | tr '\n' ' ')"; return 1
  fi
}
set_secret ESKOR_DB_KEY          < data/db.key
set_secret ESKOR_KEYS_JSON       < <(python3 -c "import json;import sys;sys.stdout.write(json.dumps(json.load(open('data/keys.json')),separators=(',',':')))")
set_secret ESKOR_SERVER_HMAC_KEY < <(base64 data/server_hmac.key)
set_secret ESKOR_DATA_DIR        < <(printf '%s' "$MOUNT")

# ── 6. rebuild with secrets present ────────────────────────────────────────
echo "[6/8] redeploy (so the container starts with keys available)"
railway service redeploy --service "$SERVICE" --json > /tmp/eskor_redeploy.json 2>&1 || {
  echo "ERROR: redeploy failed:"; tail -10 /tmp/eskor_redeploy.json >&2; exit 1; }
say "triggered — poll with: railway deployment list --json"

# ── 7. domain ──────────────────────────────────────────────────────────────
echo "[7/8] domain"
railway domain --json > /tmp/eskor_domain.json 2>&1 || railway domain list --json > /tmp/eskor_domain.json 2>&1 || true
DOMAIN=$(python3 - <<'PY'
import json, re
try:
    d = json.load(open("/tmp/eskor_domain.json"))
except Exception:
    d = None
def find(x):
    if isinstance(x, str):
        m = re.search(r"([\w.-]+\.up\.railway\.app)", x)
        return m.group(1) if m else ""
    if isinstance(x, dict):
        for v in x.values():
            r = find(v)
            if r: return r
    if isinstance(x, list):
        for v in x:
            r = find(v)
            if r: return r
    return ""
print(find(d))
PY
)
[[ -n "$DOMAIN" ]] && say "https://$DOMAIN" || say "no domain yet — run: railway domain"

# ── 8. optional: carry the existing encrypted database ────────────────────
if [[ $WITH_DB -eq 1 ]]; then
  echo "[8/8] copying the encrypted DB into the volume"
  python3 - <<'PY' || say "(checkpoint unavailable — make sure the local server is stopped first)"
import sys
sys.path.insert(0, ".")
try:
    from backend import db
    c = db.get_conn(); c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.commit()
    print("  WAL checkpointed into data/eskor.db")
except Exception as e:
    print(f"  checkpoint skipped: {e}")
PY
  if [[ -n "$VOL" ]]; then
    railway volume files upload data/eskor.db /eskor.db --volume "$VOL" --json >/dev/null 2>&1 \
      && say "uploaded data/eskor.db -> $MOUNT/eskor.db" \
      || say "upload failed — retry: railway volume files upload data/eskor.db /eskor.db --volume $VOL"
  else
    say "skipped (volume name unknown)"
  fi
  railway service restart --service "$SERVICE" --json >/dev/null 2>&1 && say "restarted to open the copied DB" || true
else
  echo "[8/8] no DB copy — the deployed app builds a FRESH SQLCipher database"
  say "under the SAME keys (clean encrypted seed: 12 borrowers, 140 institutions)."
  say "Use --with-db to carry the current data over instead."
fi

# ── verify ─────────────────────────────────────────────────────────────────
if [[ $VERIFY -eq 1 && -n "$DOMAIN" ]]; then
  echo; echo "verifying…"
  code=000
  for _ in $(seq 1 30); do
    code=$(curl -s -o /tmp/eskor_status.json -w "%{http_code}" -m 10 "https://$DOMAIN/api/security/status" || echo 000)
    if [[ "$code" == "200" ]]; then break; fi
    sleep 10
  done
  if [[ "$code" == "200" ]]; then
    python3 - <<'PY'
import json
d = json.load(open("/tmp/eskor_status.json"))
a, fc, k = d["at_rest"], d["field_coverage"], d["keys"]
print("  engine     :", a["engine"], a["cipher_version"])
print("  at_rest    :", a["at_rest"], "| plaintext file:", a["file_is_plaintext"])
print("  coverage   : borrowers %s/%s  businesses %s/%s" % (
    fc["borrowers_sealed"], fc["borrowers_total"], fc["businesses_sealed"], fc["businesses_total"]))
print("  active DEK :", k["active_kid"])
PY
    curl -s -m 10 "https://$DOMAIN/api/audit/verify" \
      | python3 -c "import json,sys;d=json.load(sys.stdin);print('  audit      :',d['entries'],'entries valid =',d['valid'],'| seals',d['seals'],'valid =',d['seals_valid'])"
    echo
    say "Confirm the DEK matches your local data/keys.json — if it does not, the"
    say "wrong keys were read and existing ciphertexts will not decrypt."
    echo
    echo "NEXT: repoint the frontend — edit public/vercel.json so both rewrites"
    echo "      target https://$DOMAIN, then commit + push and redeploy Vercel."
  else
    say "not answering yet (HTTP $code) — check: railway logs --service $SERVICE --json --lines 100"
  fi
fi

echo
echo "done. Secrets live only in Railway variables; the DB lives on ${MOUNT}."
echo "Rotate the RAILWAY_TOKEN afterwards if it was ever pasted into a chat or ticket."
