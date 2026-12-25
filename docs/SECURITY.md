# ESKOR — Encryption Architecture & INSA / NBE Compliance Mapping

> **Scope.** This document describes the cryptographic hardening of the ESKOR
> credit-intelligence backend (prototype) and maps each control to the Ethiopian
> regulatory expectations that guided it:
> - **INSA Proclamation No. 1426/2026** — Critical Infrastructure Cybersecurity
>   Protection (finance is a designated critical sector; ~1-year grace period to mid-2027)
> - **NBE Information & Cybersecurity Directive (2023)** — binding standard for
>   financial institutions: *customer data encrypted at rest and in transit*, MFA for
>   privileged access, 24-hour incident reporting, annual third-party assessment
> - **Personal Data Protection Proclamation No. 1321/2024** — lawful basis, consent,
>   data-subject rights, breach notification
> - **Digital Identification Proclamation No. 1284/2023** — Fayda as the primary ID
>
> **Honest caveat — read this first.** No system is "unpenetrable". What follows is
> real, verifiable cryptography implemented in a prototype. A production deployment
> for regulated financial institutions still requires: an HSM/KMS with FIPS 140-3
> validated modules for key custody, TLS 1.3 termination with a National PKI /
> INSA-recognised CA certificate, independent penetration testing, an INSA-licensed
> cyber-audit certification, and registration with the national CERT. Those items are
> listed in §7 (gap register) — they are *management and infrastructure* controls,
> not missing code.

---

## 1. What is encrypted, and how (defence in depth)

ESKOR uses **five independent layers**. Compromise of one does not open the others.

| # | Layer | Technology | What it protects |
|---|-------|-----------|------------------|
| L1 | **Whole-database at rest** | SQLCipher 4 (AES-256-CBC + HMAC-SHA512 page MAC) | Every page of `data/eskor.db`, including indexes, WAL and temp files |
| L2 | **Field-level sealed envelopes** | AES-256-GCM (NIST SP 800-38D), 96-bit random nonce, **context-bound AAD** | PII columns even if the DB key leaks: FIN, phone, full name, DOB, TIN, licence, business name, photos, SMS bodies, notes, demo API keys |
| L3 | **Envelope key management** | HKDF-SHA256 → KEK → wraps per-generation 256-bit DEKs in `data/keys.json`; ciphertext carries its key id `e2.<kid>:…` | Key rotation without re-reading old keys: rotate the DEK, re-seal, retire old |
| L4 | **Blind indexes** | Keyed HMAC-SHA256 (`fin_bi`, `tin_bi`) | Exact-match lookups without storing plaintext; useless without the HMAC key |
| L5 | **Tamper-evident audit** | Keyed HMAC-SHA256 hash chain **+ Ed25519 signatures** on chain checkpoints (every 50 entries) | Any edit to history is detectable — even by someone with DB write access |

### 1.1 Field-level sealing (L2) — the "sealed envelope"

Ciphertext format (v2): `e2.<kid>:<base64url(nonce ‖ AES-256-GCM(plaintext, AAD))>`

The AAD binds the ciphertext to its **exact location**:

```
AAD = ("eskor.pii.v2", <table>, <column>, <natural-row-key>)
```

| Table.column | Natural row key in the AAD |
|---|---|
| `borrowers.fin_enc`, `phone_enc`, `full_name`, `date_of_birth` | `fin_bi` (keyed blind index of the FIN) |
| `businesses.name`, `tin`, `license_no` | `tin_bi` (keyed blind index of the TIN) |
| `photos.data_enc` | `owner_type:owner_id` |
| `sms_messages.body` | `borrower_id:account_id:due_ts` |
| `assessments.note`, `data_requests.note` | row `id` |
| `meta['demo_keys']` | `demo_keys` |

**Why this matters (attack it prevents):** an attacker who can write to the
database but cannot read the key can copy a valid ciphertext from row A into row B
— without AAD the API would happily decrypt it and show the wrong person's data.
With AAD, the GCM tag fails and the read is rejected. Verified in
`scripts/security_test.py` §4 (moved ciphertext → `InvalidTag`).

Pointers to notes are written in two steps (INSERT with empty note, then UPDATE
with `seal_note(note, table, id)`) because the row id is part of the AAD.

### 1.2 Whole-database encryption (L1) — SQLCipher

- Engine: **SQLCipher 4.12.0** via `sqlcipher3.dbapi2` (wheel vendored in
  `vendor/wheels/`, installed by `run.sh`).
- Key: **raw 256-bit key**, 64 hex chars in `data/db.key` (chmod 600), applied as
  `PRAGMA key = "x'…'"` — SQLCipher uses the bytes directly (no weak passphrase
  KDF in the path). `PRAGMA cipher_memory_security = ON`.
- Posture check: the file no longer starts with `SQLite format 3\0`, raw bytes do
  not contain `Abebe`, `Kebede`, `esk_live_`, etc. (`security_test.py` §1).
- A **wrong key cannot open the file** (`security_test.py` §2).
- **Migration:** an existing plaintext DB is converted automatically at boot
  (`db._migrate_plaintext_to_encrypted()`): schema + rows are copied into a fresh
  SQLCipher file, row counts verified, then atomically swapped in.
- **Fallback:** if `sqlcipher3` is unavailable the app still runs on plain
  SQLite — and `/api/security/status` reports `at_rest: false` rather than lying.

### 1.3 Key management (L3)

`data/master.key` (chmod 600, 97 bytes) holds three independent 32-byte secrets:

| Bytes | Purpose |
|---|---|
| `[0:32]` | KEK material — HKDF-SHA256 input for wrapping data keys |
| `[32:64]` | HMAC key — blind indexes, audit chain, session tokens |
| `[64:96]` | Ed25519 seed — audit-chain seals |
| `[96]` | format byte `0x02` |

- Files written by the previous release (64 bytes) are **upgraded in place**: the
  two new fields are *appended*, so the old key halves (and every ciphertext /
  blind index produced before) stay valid.
- **Data keys (DEKs)** are 32 random bytes generated once, wrapped with
  AES-256-GCM under `HKDF(KEK, info="eskor.kek.v1|"+kid)` and stored in
  `data/keys.json` (chmod 600). The active key id is in the registry.
- **Rotation** — `python3 scripts/rotate_keys.py`:
  1. mints a new active DEK;
  2. re-encrypts every sealed field (`pii.reseal_all()`), verifying each value;
  3. logs a `crypto.keys_rotated` audit entry.
  `--kek` additionally rolls the root KEK and re-wraps all DEKs (ciphertext stays
  valid — only the envelope changes). Verified live during this build: all 55
  fields were re-sealed under `k20261216-e77baa`, old `k20261216-c53b37` retained
  for reading any unrotated rows.
- **Production substitution:** the same envelope scheme maps 1:1 onto AWS KMS /
  Azure Key Vault / a PKCS#11 HSM: replace `_kek_for()`/`_wrap_dek()` with a KMS
  `Encrypt`/`Decrypt` call; the DEKs never leave the HSM in plaintext.

### 1.4 Hashing and MACs

| Use | Primitive | Parameters |
|---|---|---|
| Field encryption | AES-256-GCM | 96-bit random nonce per value, 128-bit tag |
| DB pages | SQLCipher 4 | AES-256-CBC + HMAC-SHA512, 256 000-iteration PBKDF2 skipped (raw key) |
| Key wrapping | AES-256-GCM under HKDF-SHA256 KEK | AAD `eskor.dek.v1|<kid>` |
| Blind indexes | HMAC-SHA256 | domain-separated (`eskor.fin.v1`, `eskor.tin.v1`) |
| Audit chain | HMAC-SHA256 | `audit_hash = HMAC(hmac_key, "eskor.audit.v1", prev, seq, ts, actor, action, payload)` |
| Audit seals | **Ed25519** | checkpoint message `eskor.audit.seal.v1|seq|ts|hash|prev` |
| Session tokens | HMAC-SHA256 | `eskor.token.v1` + JSON, 8 h expiry, jti revocation |
| PIN | **Argon2id** (RFC 9106) | m=64 MiB, t=3, p=4, 16-byte salt, 32-byte tag |
| Legacy PIN | PBKDF2-SHA256 120 000 | still verifies; re-hashed to Argon2id on next login |

**PIN upgrade:** `security.hash_pin` now emits `$argon2id$…`; `verify_pin`
accepts both formats; `server.login` calls `pin_needs_upgrade()` and re-hashes the
stored PIN with Argon2id right after a successful legacy verification. The seed
PIN (`1234`) and every migrated PIN were upgraded during testing (verified in
`security_test.py` §8–§9).

### 1.5 Tamper-evident audit (L5)

- `audit_log` remains a **keyed HMAC chain**: each row commits to the previous
  hash, and rows can only be produced by a holder of the HMAC key.
- **New:** every 50th entry (and the chain tip at boot) is **Ed25519-signed**
  (`audit_seals` table). Ed25519 is asymmetric: an external auditor with only the
  *public* key (`/api/security/status` → `keys.seal_key`; pubkey via
  `security.ed_public_key_hex()`) can verify the checkpoint offline — the
  non-repudiation property INSA's National PKI plan expects for financial records.
- `/api/audit/verify` now returns `{entries, valid, tampered_seq, seals,
  seals_valid, bad_seals}`; a tampered copy is detected (`security_test.py` §7).

### 1.6 In transit

The FastAPI app sets `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and a strict CSP on every
response, and requires JSON for state-changing calls (CSRF hardening). TLS is
terminated by the reverse proxy in front of uvicorn — **TLS 1.2 minimum, 1.3
preferred, no SSLv3/early TLS** (NBE directive wording). The prototype's preview
proxy provides HTTPS in front of the sandbox; the production checklist (§7)
requires a certificate from a CA recognised under INSA's National PKI programme.

### 1.7 Application-layer controls retained / added

- Rate limiting (global 600/60 s, per-institution 120/60 s, consent-fail lockout
  5/300 s, login 10/300 s per borrower).
- Login telemetry (`login_events`: ok/failed, IP, hashed UA) — feeds the 24-hour
  incident-reporting obligation.
- `/api/security/status` — public, no-secret transparency endpoint: engine,
  ciphertext coverage %, key registry (ids only), standards list.
- `/api/borrower/export` (data portability, Art. 32) unchanged — it reads through
  the sealing helpers, so the export is plaintext only to the data subject.

---

## 2. Data-flow summary (what reaches disk)

```
register ──► validate ──► blind_index(fin) ──► fin_bi (HMAC, searchable)
                       └─► seal(fin, "borrowers.fin_enc", fin_bi) ──► e2.kid:…
                       └─► seal(name/dob/phone, …)                   ──► e2.kid:…
                       
API read ──► open_X(ciphertext, …context…) ──► plaintext in RAM only
                                          └─► GCM tag verifies AAD; mismatch → 500/reject
disk                  ──► SQLCipher-encrypted pages (no readable strings at all)
key file + keys.json  ──► KEK/DEKs (0600); HSM replaces these in production
```

**At rest on disk:** encrypted DB pages; the key file; the wrapped-DEK registry.
**Never on disk in plaintext:** FIN, phone, full name, DOB, TIN, licence number,
business name, SMS bodies, notes, photos, demo API keys, PINs.

---

## 3. Verification evidence (run `python3 scripts/security_test.py`)

60 checks, all passing on the live server after the upgrade:

- L1: file magic absent; probe strings absent; `PRAGMA cipher_version` = 4.12.0.
- L1: wrong key → connection refused.
- L2: 100 % field coverage (12→13 borrowers, 6→7 businesses, 18→19 photos, 13 SMS,
  demo keys, notes); every value starts `e2.`; round-trip via API helpers.
- L2: ciphertext moved across rows **and** across columns fails to decrypt; all
  ciphertexts unique (random nonces).
- L3: registry lists the active kid; rotation re-sealed 55 fields and the app
  kept serving the same data (tested live, then KEK rotation on a copy).
- L4: blind indexes present and deterministic.
- L5: chain valid; seals count = N; all seals verify; a forged seal rejected; a
  tampered copy detected; live DB unaffected.
- PIN: all stored hashes `$argon2id$`; legacy PBKDF2 verifies + flagged; argon2
  not flagged; wrong PIN rejected; after login the hash is Argon2id.
- App: demo fins (140 institution keys decrypted from sealed meta), login,
  summary (decrypted names visible), businesses (names + licence decrypted),
  reminders (SMS bodies decrypted), offers, assessments, insurance quotes, PDF
  report downloaded — all from the encrypted store.

All four pre-existing E2E suites pass unchanged on the encrypted backend:
`ui_test.py`, `ui_test_features.py`, `ui_test_insurance.py`,
`ui_test_responsive.py`.

---

## 4. Mapping to INSA Proclamation 1426/2026

| Obligation (1426/2026, summary) | ESKOR status | Where |
|---|---|---|
| Cyber-security strategy & governance for critical infrastructure | Documented architecture; single documented control set | this doc |
| Risk assessment | Threat model implied by layers L1–L5 (DB theft, copy-paste attack, insider edit, key leak) | §1 |
| Cyber-security audit certification (INSA-licensed firms) | **Gap** — requires external audit | §7 |
| Security Operations Centre (SOC) monitoring | Partial: audit log, login events, `/api/audit/verify`; no 24/7 SOC | §7 |
| Supply-chain risk management | Dependencies vendored & pinned (`vendor/wheels/`, `requirements.txt`) | §1.2 |
| Certified cyber-security staff | **Gap** — org/HR control | §7 |
| **Incident reporting to national CERT within 48 h** | Partial: full audit trail + login telemetry make reporting feasible; runbook not written | §7 |
| Registration with INSA as critical infrastructure operator | **Gap** — operator duty at go-live | §7 |
| Critical Infrastructure Cybersecurity Fund levy | **Gap** — commercial/legal | §7 |
| Use of INSA-licensed cyber service providers | **Gap** — procurement | §7 |

## 5. Mapping to the NBE Information & Cybersecurity Directive (2023)

| NBE requirement | ESKOR status |
|---|---|
| Information-security function | Prototype has a single security module (`backend/security.py`, `pii.py`); org function is a gap |
| **Encryption of customer data at rest** | **Implemented** — SQLCipher whole-DB + AES-256-GCM field-level with AAD |
| **Encryption of customer data in transit** | **Proxy-level + ready** — HTTPS via reverse proxy; TLS 1.2+ mandatory; production CA per National PKI |
| **MFA for privileged access** | **Partial** — borrower sessions: FIN+PIN (Argon2id) + HttpOnly cookie; institution access: API key (keyed hash); admin/MFA (TOTP) is a gap |
| 24-hour incident detection & reporting | Partial — telemetry exists, reporting process is a gap |
| Annual independent (third-party) security assessment | **Gap** — external |
| Tested disaster recovery | **Gap** — backup/restore drill recommended; encrypted backup script not written |
| Data minimisation / retention | Masked FIN/TIN exposed via API; full values only to the data subject; retention policy is a gap |

## 6. Mapping to Personal Data Protection Proclamation 1321/2024

- **Lawful basis / consent:** consent scopes (score, offers, data-share) are
  required before sharing; consent-gated pulls return 403 `consent_required`.
- **Data-subject rights:** `/api/borrower/export` (portability, Art. 32), data
  requests (`data_requests`), consent revocation.
- **Security of processing (Art. 29–31):** this document.
- **Breach notification:** incident telemetry + audit chain; formal notification
  workflow is a gap.

## 7. Gap register — production hardening still required

1. **HSM / KMS** (FIPS 140-3) for KEK and DEK custody instead of `data/*.key`
   files on the application host; formal key ceremony and dual control.
2. **TLS certificate** from a CA recognised under INSA's National PKI programme;
   enforce TLS 1.3; HSTS.
3. **Privileged-access MFA** (TOTP/WebAuthn) for any admin or operator console;
   the prototype has no admin console, so this lands with one.
4. **Independent penetration test + INSA-licensed cyber-audit**; publish the
   certification; register as a critical-infrastructure operator with INSA.
5. **National CERT incident-reporting runbook** (48 h) wired to the audit log.
6. **Backups** — encrypted backups of the SQLCipher file + key registry, tested
   restore drill (DR).
7. **Key ceremony & rotation schedule** — e.g. KEK annually, DEKs quarterly via
   `scripts/rotate_keys.py`; documented custodians.
8. **DPIA** (data protection impact assessment) and retention schedule.
9. **eKYC via NIDP** (real Fayda API) instead of the simulated portrait, plus a
   production-grade PIN + OTP (or passkey) login.
10. **Replay protection / idempotency** on institution ingest endpoints is
    partially covered by rate limits; add signed, time-boxed institution tokens.

---

*This mapping is a technical aid, not legal advice. Confirm the current text of
Proclamation 1426/2026 and the NBE directive with counsel before go-live.*

## 7b. Rail-layer specifics (v2)

The consent-and-analytics rail adds surfaces that the v1 threat model did not have:

| Concern | Where it is handled | Still open |
|---|---|---|
| Consent log integrity | each artefact carries its own Ed25519 signature over canonical JSON; a silently edited row fails `verify_artefact()` and the release gate returns `E_SIGNATURE` (HTTP 451) | signature covers stored fields only — a full row substitution is still detectable only because `id` is inside the signed bytes; add a Merkle tree over artefacts per day |
| Oracle reuse | `sign_rail_payload()` and `sign_seal()` are domain-separated and length-prefixed; asserted by test in both directions | — |
| Key custody | rail artefacts sign with the same KEK-adjacent Ed25519 key as audit seals | **G1 still applies**: one key does both jobs; split the rail signing key into its own HSM slot before go-live |
| Refusal observability | `inquiries` stores refused reads with the reason code; `/api/rail/seen` exposes them to the subject | refusals are not yet alarmed; a spike in `E_SIGNATURE` is a breach indicator and must page |
| Notice integrity | `automated_decisions.notice_hash` binds the rendered adverse-action notice; `GET .../notice` re-renders from frozen columns and reports `X-Notice-Digest-Matches` | notices are not stored, only hashed — fine for integrity, but a subject-facing archive should keep the bytes |
| Reciprocity gaming | `E_NOT_MEMBER` / `E_RECIPROCITY`; filings counted from `pcr_filings` | a member could file junk rows to earn entitlement — needs a data-quality gate before a filing counts |
| Data blindness | `pcr_filings.payload_enc` is sealed; the rail relays and cannot read | `seal_note` uses the same DEK — the filing institution should hold its own key so the rail is blind even to metadata |
