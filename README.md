# ESKOR Rail — consent-and-analytics infrastructure for Ethiopian credit (v2)

A **rail**, not a bureau. ESKOR v2 sits under the National Bank of Ethiopia's existing Public Credit
Registry (PCR, CRB-01-2012) and does the thing the PCR does not yet do: it lets a bank, MFI, wallet
or insurer see enough credit behaviour to decide, **with a signed and revocable consent behind every
single read, and a ledger that proves it.**

```
Borrower / business (Fayda FIN) ──consents──►  ESKOR RAIL  ──metered release──►  Lender decides
                                                     │
                                                     └──PCR relay──► NBE Public Credit Registry
```

The design is four borrowed mechanisms, not an invention:

| | taken from | why |
|---|---|---|
| Opt-out **positive** default, 5-year negative cap | **Brazil** (Lei 12.414, CDC art. 43) | it is what makes a credit book deep enough to score |
| Signed, revocable, **data-blind** consent artefact | **India** AA + RBI NBFC-AA Directions (28 Nov 2025) | it is what makes the depth lawful and auditable |
| Per-decision metering, asset-light economics | **FICO** (FY25: ~88 % segment margin, stores no consumer data) | it is what makes it a business |
| Adverse-action notice, 30-day dispute clock, inquiry records | **US** FCRA practice | it is what makes it defensible to a regulator and a borrower |

Implemented on **Fayda / VeriFayda 2** as the identity layer, and constrained by **Proclamation
1321/2024** (personal data) and **NBE SBB/94/2025 Part 5** (data stays in Ethiopia).

> **Status:** working prototype. Not connected to real banks, the National ID Program or any live
> registry. Operating for real requires an NBE licence, ECA processing registration **before**
> processing starts (PDP Arts. 33–38), and in-country hosting. Nothing here is unpenetrable — the
> honest gap list is in [docs/SECURITY.md](docs/SECURITY.md).

---

## Read these first

| Document | Contents |
|---|---|
| **[docs/RAIL-ARCHITECTURE.md](docs/RAIL-ARCHITECTURE.md)** | the model in full: six tables, the gate, every `E_*` refusal code, what is deliberately not built, v1→v2 migration |
| **[docs/FINANCIAL-MODEL.md](docs/FINANCIAL-MODEL.md)** | price architecture, unit economics, **three-year forecast with revenue, contribution and profit**, breakeven algebra, sensitivity grids, forecast gain to the system, capital requirement, assumption register |
| [docs/research/01..03](docs/research/) | the comparative research (worldwide architectures, business/profit models, the Ethiopia adoption plan) with sources |
| [DEPLOYMENT.md](DEPLOYMENT.md) | keys, hosts, env vars, verification — **§5b: production must be in-country** |
| [docker/docker-compose.incountry.yml](docker/docker-compose.incountry.yml) | the topology Art. 22 and SBB/94/2025 actually require |
| [docs/SECURITY.md](docs/SECURITY.md) | crypto design and the gap list |

## Run it

```bash
pip install fastapi "uvicorn[standard]" cryptography fpdf2 pillow
# optional at-rest encryption (SQLCipher); falls back to plain SQLite if absent
pip install -r vendor/requirements-encrypted.txt

ESKOR_DATA_DIR=/tmp/eskor-rail python3 -m uvicorn backend.server:app --host 0.0.0.0 --port 8000
```

Open <http://localhost:8000>. The app seeds 12 borrowers and 6 businesses on first boot, mints its
own keys, seals every sensitive field, and starts with a verified audit chain. Demo login:
`GET /api/demo/fins` returns FINs, and borrower 1 uses PIN `1234`.

### Verify

```bash
# everything at once: one freshly-seeded server per suite (needs playwright)
./scripts/ci_all.sh

# or individually
ESKOR_DATA_DIR=/tmp/rail python3 scripts/rail_test.py             # 96 rail invariants (in-process)
ESKOR_DATA_DIR=/tmp/rail-live python3 -m uvicorn backend.server:app --port 8013 &
ESKOR_BASE=http://127.0.0.1:8013 python3 scripts/rail_api_test.py   # 79 assertions over HTTP
ESKOR_BASE=http://127.0.0.1:8013 python3 scripts/security_test.py   # 60 crypto checks (v1 suite)
ESKOR_BASE=http://127.0.0.1:8013 python3 scripts/ui_test.py         # E2E
ESKOR_BASE=http://127.0.0.1:8013 python3 scripts/ui_test_rail.py    # 37 browser checks on #/rail
curl -s localhost:8013/api/rail/stats
curl -s localhost:8013/api/audit/verify
```

Current: **all 8 suites green** — rail 96/96 · rail API 79/79 · security 60/60 · four browser
suites incl. the rail page (37 checks). Run tests against a throwaway `ESKOR_DATA_DIR`, never a
live borrower file.

## The 30-second tour

```bash
# 1. borrower logs in
FIN=$(curl -s localhost:8013/api/demo/fins | jq -r '.borrowers[0].fin')
TOK=$(curl -s -X POST localhost:8013/api/borrowers/login -H 'Content-Type: application/json' \
      -d "{\"fayda_fin\":\"$FIN\",\"pin\":\"1234\"}" | jq -r .token)

# 2. an institution registers (prototype helper; production = licence + mTLS)
KEY=$(curl -s -X POST localhost:8013/api/institutions/register \
      -H 'Content-Type: application/json' -d '{"name":"Demo Bank","lender_type":"commercial_bank"}' | jq -r .api_key)
IID=$(curl -s localhost:8013/api/institutions | jq -r '.institutions[-1].id')

# 3. the borrower grants a signed, scoped, expiring consent
curl -s -X POST localhost:8013/api/rail/consents -H "X-Auth-Token: $TOK" \
  -H 'Content-Type: application/json' \
  -d "{\"institution_id\":$IID,\"purpose\":\"origination\",\"data_classes\":[\"credit_conduct\"],\"window_days\":180}" | jq

# 4. the lender pulls — metered, and refused on any consent defect
curl -s "localhost:8013/api/rail/pull/borrower/1?purpose=origination&artefact=<id>" -H "X-API-Key: $KEY" | jq .rail

# 5. the borrower sees exactly who looked, including the refusals
curl -s localhost:8013/api/rail/seen -H "X-Auth-Token: $TOK" | jq '.seen[:3]'
```

Try step 4 with `purpose=fraud` and you get `E_PURPOSE`; with another lender's key, `E_RECIPIENT`;
after a revocation, `E_REVOKED`. **Those refusals are the product.** They are also why every denial
returns a named reason instead of a 403.

## Repository layout

```
backend/
  rail.py          consent artefacts, the release gate, inquiry ledger, disputes,
                   Art. 31 review, entitlements, freshness, stats   ← the v2 core
  rail_api.py      /api/rail/* endpoints (borrower, institution, public), including
                   adverse-action notice rendering and Art. 31 review entry points
  server.py        v1 API (unchanged semantics) + rail router mounted before the SPA catch-all
  security.py      field encryption, blind index, HMAC audit chain, Ed25519 seals,
                   domain-separated rail signatures
  pii.py           per-field sealing (fin, phone, name, dob, tin, photo, sms, …)
  db.py            SQLCipher-backed schema; init_db() mounts the rail schema additively
  scoring.py       transparent 1–100 model + 300–900 institutional emission + what-if
  service.py       audit chain writer, consent scopes, scoring orchestration
public/            static trilingual SPA (EN · አማርኛ · Afaan Oromo), Ethiopian flag palette
scripts/           test suites (rail, rail_api, security, four UI) + the demo simulator
docs/              architecture, financial model, security, research reports
docker/ Dockerfile fly.toml railway.json render.yaml   deployment (see DEPLOYMENT.md)
```

## Non-negotiable design rules

1. **Fail closed.** If consent cannot be verified, the data does not flow. There is no
   "log a warning and serve it" branch, and no endpoint may decide for itself whether consent exists.
2. **One signing oracle, one meaning.** Consent signatures and audit seals are domain-separated.
3. **Sensitive data is never bundled.** Biometric/identity/photo/phone/SMS need separate written,
   purpose-specific consent (PDP Art. 9). Enforced in `create_artefact()`, not in the T&Cs.
4. **Refusals are disclosed** — to the institution as a code, to the subject in the who-seen ledger,
   to the regulator in `/api/rail/stats`.
5. **The rail cannot read what it relays.** PCR payloads are sealed; `data_blindness` is a schema
   property, not a policy statement.
6. **Give-to-get is code.** `member_terms` + `pcr_filings` decide entitlement. A member that files
   nothing reads nothing, and the free-through grant expires on a date in the database.
7. **No origination, no scoring-for-profit conflict.** `neutrality_ack` exists because China's
   originate-and-score model was rejected by its own regulator.

## Security model (summary)

AES-256-GCM per-field sealing through a KEK hierarchy with rotation and re-sealing; keyed HMAC chain
over the audit log with Ed25519-sealed checkpoints; Argon2id PIN hashing; blind indexes for lookup
without decryption; secrets supplied as env vars and never committed. Details and the **open gap
list** (HSM/KMS custody, National PKI TLS + mTLS, off-site encrypted backups, INSA 1426/2026 audit,
72-hour breach runbook, privileged MFA, DPIA/DPO + ECA registration) in
[docs/SECURITY.md](docs/SECURITY.md).

`data/`, `*.key`, `keys.json`, `*.db`, `.env` and archives are gitignored by design; a pre-commit
gate is documented in DEPLOYMENT.md. **Never commit key material.**

## Licence / provenance

Prototype by Dawit Adane. v1 was a Fayda-native credit bureau; v2 re-architected it as the rail
described in `docs/research/03-eskor-adoption-plan-ethiopia.md` after choosing the
**consent-and-analytics rail under the existing PCR** over building a competing bureau.
