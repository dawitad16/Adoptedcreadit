# Rail Architecture — ESKOR v2

The consent-and-analytics rail that sits **under** the NBE's existing Public Credit Registry (PCR),
instead of competing with it.

```
  Borrower / Business (Fayda FIN is the join key)
        │  consents (signed artefact) · revokes (whole or per data class)
        ▼
  ┌───────────────────────────────────────────────────────────┐
  │  ESKOR RAIL                                               │
  │  consent artefacts  ·  inquiry ledger  ·  disputes        │
  │  give-to-get entitlements  ·  PCR relay (sealed, opaque)  │
  └───────────────────────────────────────────────────────────┘
        │  authorize_pull()  →  released classes + metered event
        ▼
  Lenders / insurers / wallets  ──►  decision, adverse-action notice, human review
        │
        └─►  NBE PCR (CRB-01-2012) via pcr_filings relay
```

## 1. The four borrowed mechanisms, and where each lives

| Source | Mechanism | Implementation |
|---|---|---|
| **Brazil** (Lei 12.414 Cadastro Positivo, CDC art. 43, LGPD art. 7-A) | opt-out **positive** default; 5-year negative-record cap; ban on non-risk inputs | `rail.STANDING_ALLOWED_PURPOSES`, `rail.STANDING_CLASSES`, `rail.NEGATIVE_RETENTION_YEARS = 5`, `rail.negative_cutoff()` |
| **India** (DPDP + RBI NBFC-AA Directions, 28 Nov 2025; AA consent artefact para 17/20/21) | data-blind rail; signed consent with purpose, types, recipients, notification URL, creation/expiry; revocation at **part** granularity; auditable | `rail.create_artefact()`, `rail.revoke(drop_classes=…)`, `rail.verify_artefact()`, `security.sign_rail_payload()` |
| **FICO** (FY25 Scores: $1,168.6 M revenue, ~88 % segment margin, stores no consumer data) | per-decision metering as the revenue primitive; asset-light | `inquiries` ledger + `rail.log_inquiry(billable=…)`, `rail.invoice_summary()` |
| **US** (FCRA adverse action, dispute governance, inquiry records) | written reasons, 30-day dispute clock, inquiry visible to the consumer | `rail.open_dispute()`, `rail.advance_dispute()` (raises `E_SLA`), `rail.record_automated_decision()`, `rail.request_human_review()` |
| **Ethiopia** (PDP 1321/2024; NBE SBB/94/2025; CRB-01-2012; Fayda) | consent not bundleable; sensitive data needs written purpose-specific consent; localisation; Art. 31 review; Art. 32 portability; relay to the state PCR rather than a rival bureau | `E_*` reason codes, `SENSITIVE_CLASSES`, `pcr_filings`, `docs/FINANCIAL-MODEL.md` §11 |

## 2. Data model (six tables, `backend/rail.py:RAIL_SCHEMA`)

| Table | Rows | Key property |
|---|---|---|
| `consent_artefacts` | one per granted consent | carries its own Ed25519 `signature` over canonical JSON; tampering is detectable, not merely logged |
| `inquiries` | one per attempted release | **one row does three jobs**: compliance evidence, the subject's who-seen list, the billable event |
| `member_terms` | one per institution | rates, filing minimum, free-through expiry, `neutrality_ack`, collection mode |
| `pcr_filings` | one per relayed record | `payload_enc` sealed by/for the filing institution — **the rail cannot read it** |
| `disputes` | one per contested line | state machine + `ack_by` / `due_by` SLA columns + `notified_institution_ids` |
| `automated_decisions` | one per scored decision | `notice_hash`, review request/outcome — Art. 31 evidence |

`db.init_db()` calls `rail.ensure_schema(conn)`. The rail's schema is additive: `SCHEMA` and
`EXTRA_SCHEMA` in `db.py` stay byte-for-byte as released, so an existing v1 database upgrades in
place without a rebuild.

## 3. The consent artefact

A signed object, not a checkbox:

```
{ id, borrower_id, fin_bi, purpose, data_classes, recipient_kind, recipient_id,
  window_start, window_end, fetch_frequency, data_life_days, notify_url,
  created, expires, revoked, revoked_classes, signature, version }
```

- **Canonical bytes.** `canonical_json()` sorts keys, drops whitespace and pins floats to 3 dp, so
  the signature means the same thing in Python 3.11 and 3.13.
- **Domain separation.** `security.sign_rail_payload()` prefixes `eskor.rail.v1\|` plus a length
  prefix. `verify_seal()` will not accept a rail signature and `verify_rail_payload()` will not
  accept an audit seal — asserted by test, because reusing one signing oracle for two meanings is
  how you build a forgeable consent log.
- **Unbundling.** A sensitive class (`fayda_profile`, `photo`, `phone`, `sms`) cannot ride along with
  ordinary credit classes in one artefact unless `purpose="kyc"`; `create_artefact()` raises, citing
  PDP Arts. 8–9. Consent inside a general "agree to terms" is void, so the API will not accept it
  either (`written_ack` required at `/api/rail/consents`).
- **Partial revocation.** `revoke(artefact_id, drop_classes=[…])` narrows a live consent; the rest
  keeps flowing. Full revocation sets `revoked`.

## 4. The gate

`rail.authorize_pull()` is the **only** place a release decision is made:

```
purpose known?  →  classes known?  →  self access? (free, Art. 25)
  →  artefact present? verify signature → recipient → purpose → expiry → revocation → scope
  →  otherwise: standing enrolment (opt-out default, ordinary classes ONLY)
  →  reciprocity (give-to-get)
  →  freshness (per-purpose data age limit)
  →  ALLOW, with released/withheld classes and a metered inquiry row
```

Every denial returns a machine-readable code, and every code has a borrower-facing sentence in
`rail_api._HUMAN`:

| Code | Meaning |
|---|---|
`E_UNKNOWN_PURPOSE` / `E_UNKNOWN_CLASS` | not in the published vocabulary |
`E_NO_CONSENT` | nothing authorises this release |
`E_SIGNATURE` | stored consent does not verify → treated as a security indicator, HTTP **451** |
`E_RECIPIENT` | consent was granted to a different institution |
`E_SUBJECT` | valid artefact, presented for someone else's file |
`E_PURPOSE` / `E_PURPOSE_STANDING` | wrong purpose / purpose that requires an artefact |
`E_EXPIRED` / `E_REVOKED` / `E_SCOPE` | lapsed / withdrawn / class never granted |
`E_SENSITIVE_ARTEFACT_REQUIRED` | Art. 9 data attempted on the standing path |
`E_NOT_MEMBER` | no membership agreement (distinct from `E_RECIPROCITY`: different remedy) |
`E_RECIPROCITY` | member files nothing, therefore reads nothing |
`E_STALE` | newest record older than the purpose's limit |

Checks run **consent → entitlement → freshness**, so a member learns about its own filing gap only
after the subject's consent question is settled.

### Two paths in, one ledger

| | signed-artefact path | standing (opt-out) path |
|---|---|---|
| Authorises | exactly the consented classes | `STANDING_CLASSES` only |
| Sensitive data | yes, with `written_ack` | **never** |
| Purposes | any published purpose | 5 decision/servicing purposes |
| Notification duty | borne by the recipient | raised: `rail.notice_required = true` |
| Billable | yes | yes |

This is the Brazil + India compromise stated plainly: opt-out breadth for ordinary credit conduct,
artefact strictness for anything sensitive, one ledger for both.

## 5. Freshness, thin files, disputes

- **Limits are market-calibrated, not aspirational:** 45 days for origination and insurance, 60
  collections, 7 fraud, 90 account management, 180 KYC, unlimited for self-access. Ethiopian banks
  report to the PCR **monthly**, so an 11-day-old file is normal. A 7-day rule (my first cut) refused
  legitimate pulls in testing and would have pushed lenders back to collecting PDFs.
- **Thin ≠ stale.** A file with no credit records is `thin_file=true`, released and reported as thin.
  Refusing it would exclude precisely the new-to-credit borrowers the rail exists to reach — and
  India's AA data shows the failure mode: the new-to-credit share of originations *fell* ~19 %→16 %
  while volumes soared.
- **Disputed lines are excluded, not deleted.** `rail.disputed_lines()` feeds the pull; the
  furnisher sees `disputed_lines_excluded` in the response. Deletion would let a "corrected" record
  silently return next month.
- **The SLA is code.** `advance_dispute()` past `due_by` raises `E_SLA`;
  `overdue_disputes()` is the regulator's report. Corrections notify the institutions that
  previously pulled the line (`notified_institution_ids`).

## 6. Neutrality, encoded

`member_terms.neutrality_ack` exists because China's pilot lesson is a governance lesson: Ant took
30–40 % of loan interest as "technology service fees" while banks bore the losses, and the PBOC then
rejected all eight private scoring pilots citing data hoarding and conflicts of interest. A rail
that originates competes with its own members, and its consent log stops being trustworthy. The
acknowledgement is a row, so it can be audited.

## 7. API surface

`backend/rail_api.py`, mounted in `server.py` **before** the SPA catch-all (deferred import: the
module imports helpers from `server.py`, so the order matters at load time).

| Borrower (`X-Auth-Token`) | Institution (`X-API-Key`) | Public |
|---|---|---|
| `GET /api/rail/summary` | `GET /api/rail/pull/borrower/{id}` | `GET /api/rail/stats` |
| `GET /api/rail/consents` | `GET /api/rail/pull/business/{id}` | `GET /api/rail/terms` |
| `POST /api/rail/consents` | `GET /api/rail/entitlements` | |
| `POST /api/rail/consents/{id}/revoke` | `GET /api/rail/invoices` | |
| `GET /api/rail/seen` | `GET/POST /api/rail/filings` | |
| `GET/POST /api/rail/disputes` | `POST /api/rail/disputes/{id}/state` | |
| `GET /api/rail/decisions` | | |
| `POST /api/rail/decisions/{id}/review` | | |
| `GET /api/rail/export.json` (Art. 32) | | |

Pulls return both scales — `score` 1–100 for the human, `score_institution_scale` 300–900 for the
policy grid (`scoring.to_institution_scale`, monotonic, exact round-trip, published cut-offs) — so no
institution can be shown a number the borrower cannot see.

## 8. What is deliberately **not** built here

| Not built | Why |
|---|---|
| A rival national bureau | The PCR already exists inside the NBE and is "not yet open for referencing". The rail relays to it (`pcr_filings`) instead of duplicating it |
| Tri-merge / parallel score vendors | Three CRA economics belong to a market 100× larger; a second score is a second argument with the regulator |
| A state-built score | Political economy, not maths: report 01 |
| Per-score royalty as the primary model | Requires a monopoly score. Adopted as metered per-decision *releases* instead (§1, FICO line) |
| Data at rest for member payloads | `payload_enc` is sealed; the rail relays and cannot read it — India's data-blindness rule (14(7)) |
| Originating credit | Neutrality covenant (§6) |
| mTLS / National PKI, HSM KEK custody, off-site encrypted backups, ECA registration | Real gaps, tracked in `docs/SECURITY.md` §7. In-country hosting (Art. 22; SBB/94/2025 Part 5) is a precondition of operating, not a nice-to-have |

## 9. Verification

| Suite | Result |
|---|---|
| `scripts/rail_test.py` — 96 invariant assertions, in-process | **96 passed, 0 failed** |
| `scripts/rail_api_test.py` — 61 assertions over live HTTP | **61 passed, 0 failed** (run twice consecutively against the same server to prove idempotency) |
| `scripts/security_test.py` (unchanged v1 suite) | **60 passed, 0 failed** |
| `scripts/ui_test.py`, `ui_test_features.py`, `ui_test_insurance.py`, `ui_test_responsive.py` | **all pass** |

Run them against a throwaway directory — never a live borrower file:

```bash
ESKOR_DATA_DIR=/tmp/rail-test python3 scripts/rail_test.py
ESKOR_DATA_DIR=/tmp/rail-live python3 -m uvicorn backend.server:app --host 127.0.0.1 --port 8013 &
ESKOR_BASE=http://127.0.0.1:8013 python3 scripts/rail_api_test.py
```

## 10. Migration from v1

Nothing in v1 is deleted. The rail is mounted alongside it:

1. `init_db()` adds the six rail tables to an existing database in place.
2. `/api/institution/*` keeps its pre-rail semantics (the `consent_score` / `consent_data_share`
   booleans) so existing integrations do not break on deploy.
3. `/api/rail/*` is the strict path; `authorize_pull()` treats the pre-rail booleans as the standing
   enrolment, which is exactly what Brazil's opt-out default is.
4. When the last v1 consumer moves, delete the legacy endpoints. `rail.notice_required` and the
   inquiry ledger are already in place to prove the swap was clean.
