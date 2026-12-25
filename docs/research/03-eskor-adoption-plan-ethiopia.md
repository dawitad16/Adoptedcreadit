# 3 · ESKOR Adoption Plan — Building for the Ethiopian Case

**ESKOR research report 3 of 3** · compiled 2026-12-25 · findings of reports 1-2 applied to this repository
Companion reports: [`01-global-credit-scoring-architecture.md`](01-global-credit-scoring-architecture.md) · [`02-business-and-profit-models.md`](02-business-and-profit-models.md)

---

## 0. Verdict: what ESKOR is, and what it is not

ESKOR today is **an excellent single-lender risk engine wrapped around a best-in-class sealed PII
vault**. It is not yet a credit information system. Those are different products, and the delta is
mostly *workflow and governance*, not cryptography.

| Plane (report 1 §2) | Score | Evidence in this repo | Verdict |
|---|---|---|---|
| Storage & custody | **A** | SQLCipher 4 whole-DB encryption, field-level sealing with context-bound AAD, Ed25519 audit seals, Argon2id PINs, 60/0 security suite | Already stronger than most real bureaus |
| Explainability | **A−** | `scoring.py` returns `points` / `max_points` per factor; `/api/scoring/whatif`; protected attributes explicitly excluded (Art. 9) | Right primitive; needs to become a legal notice |
| Identity | **B+** | Fayda-native 12-digit FIN with checksum, `/api/borrower/photo/fayda`, business TIN + licence | Great key; **no multi-source resolution or merge/split** |
| Data capture | **D** | `/api/ingest/account`, `/api/ingest/payment` with `institutions.api_key_hash`; ~250 seeded signals, "generates simulated bank signals every second" | A pipe with nothing connected |
| **Consent** | **F** | `consents(id, borrower_id, scope, granted, version, ts)` — a boolean | **Fails PDP Art. 8 as written** |
| **Governance** | **F** | `data_requests(kind, status)` only; **no inquiry ledger**, no dispute SLA, no adverse-action record | Blocks Art. 31 and any licence |
| Business model | n/a | `offers`, `/api/institution/referrals`, 18-insurer `insurance_requests` | Marketplace built, monetisation not |
| **Deployment sovereignty** | **F** | Railway (`<BACKEND_URL>`) + Vercel, both `iad1` | **Blocks operating on real data at all** |

Four things must be true before ESKOR touches a single real borrower record: **the data must live
in Ethiopia**, **consent must be a signed artefact with purpose and recipient**, **every pull must
be logged as a permissible-purpose inquiry**, and **a dispute must have a clock and a route to the
furnisher**. Everything else is product.

---

## 1. The Ethiopian legal floor (what the app must satisfy, article by article)

**Personal Data Protection Proclamation No. 1321/2024**, Federal Negarit Gazette No. 35, published
and **in force 24 July 2024** (Art. 70). Regulator: the **Ethiopian Communications Authority**
(Arts. 2(36), 5); policy at the Ministry of Innovation and Technology (Art. 4). Full text:
[metaappz](https://www.metaappz.com/References/ethiopian_laws/federal/pr_1321_2024/en/txt);
analysis: [Kiya & Associates](https://kiyalaw.com/insights/data-protection-proclamation-1321-2024-legal-update/),
[Law Lab Africa](https://www.lawlab.africa/analysis/ethiopia-enforcement-gap.html).

| Article | Obligation | ESKOR status | Action |
|---|---|---|---|
| **6** | lawful, fair, transparent, purpose-limited, adequate, accurate, storage-limited, secure, **data sovereignty** | partial | purpose limitation needs the consent artefact |
| **7(2)** | lawful grounds: consent, contract, legal obligation, vital interests, public health, public authority, legitimate interests | consent-only design | add "legal obligation" for mandated CRB reporting |
| **8** | consent **free, informed, specific, active**; **cannot be bundled**; controller bears the burden of proof | ❌ boolean | **P1** |
| **9** | **processing of sensitive personal data is prohibited** unless an exception (e.g. written, purpose-specific consent). Sensitive includes **biometric data** and **communications content/metadata** | ❌ photos endpoint has no purpose-specific written consent flow | **P1 + P0b** |
| **11** | minors <16: parental consent, age verification, **no marketing, profiling or profile merging** | ❌ no age gate on registration | **P1** |
| **18-21** | cross-border transfer only to adequate jurisdictions, or with explicit informed consent / prior Authority approval | ❌ data currently in `iad1` | **P0** |
| **22** | **locally collected data must be stored on a server or data centre in Ethiopia**; the Authority may designate **critical personal data** processable only in Ethiopia; sensitive-data transfer needs prior approval | ❌ | **P0** |
| **24-32** | rights: informed, **access (free of charge)**, rectification, erasure, objection, restriction, **not subject to a decision based solely on automated processing + human intervention**, portability in machine-readable form | ✅ mostly: `/api/borrower/export`, `data_requests`, `/api/scoring/whatif`; ❌ Art. 31 review workflow | **P3, P9** |
| **33-38** | **register with the Authority as controller/processor *before* processing**; certificate 2 years; cancellation after 21-day show-cause | ❌ not filed | **P0c** |
| **40** | DPO required where core activities involve **large-scale regular monitoring** or large-scale sensitive data | ❌ none appointed — a bureau is the textbook case | **P0c** |
| **43-44** | **72-hour** breach notification to the Authority *and* to affected individuals, "unless exceptions apply, **such as encryption**" | ✅ strong asset: SQLCipher + sealed fields make the encryption exception arguable; ❌ no runbook | **P0d** |
| **59-60** | administrative fines up to **4% of turnover** (institutions, sensitive/children's data); re-identification, sale or unlawful transfer: **ETB 200,000-600,000 and 5-10 years**; breach-notification failure **1-3 years** | — | board-level risk |

**Critical context — the enforcement gap.** As of October 2026 reporting, the ECA had issued
**none of the four implementing directives** (registration, breach notification, impact assessments,
cross-border transfers), had **opened no registration channel**, and had **taken no enforcement
action**; a portal is under development with Huawei as technical partner
([Law Lab Africa](https://www.lawlab.africa/analysis/ethiopia-enforcement-gap.html)). This cuts two
ways: ESKOR cannot currently *complete* registration, and early compliance is a durable
differentiator. Safaricom Ethiopia appointed a DPO and embedded impact assessments *before* any
directive required it — that is the behaviour to copy.

**Banking-sector overlay — the harder constraint.** NBE **Directive SBB/94/2025** (Licensing and
Renewal of Banking Business and Representative Office), Part 5, mandates that banks store and
process **customer data, account information, transaction records and other core banking data
exclusively within Ethiopia, primary and backup alike**; cross-border movement of anything else
needs prior written NBE approval, disclosure of destinations, demonstrated adequacy and SLAs
covering confidentiality, encryption, audit and access control
([Haymanot & Advocates](https://www.haymanotbelay.com/banking-on-data-regulatory-expectations-for-data-storage-protection-and-localization-in-ethiopias-financial-sector/)).
Any Ethiopian bank that connects to ESKOR must be able to tell its supervisor the data never left.
**This is not a compliance detail; it is the sales gate.**

**Credit-specific.** NBE **Directive CRB-01-2012** requires banks to report and check borrower
history through the central Credit Reference Bureau before disbursing — `scoring.py` already cites
it as the reason `payment_history` carries weight 0.35. Reporting of digital loans to the CRB is
**mandatory**, the NBE waived fees on tickets **below 100,000 ETB**, and yet "the credit bureau
operated by the NBE is **not yet open for referencing** to enable digital loans"
([DFI](https://digitalfrontiersinstitute.org/ethiopias-uncollateralised-digital-credit-revolution/)).
The README's own status note is correct: operating as an actual credit bureau would require an NBE
licence.

---

## 2. P0 — Sovereignty: move the data into Ethiopia (blocks everything else)

**What is deployed now.** Frontend on Vercel (`<VERCEL_PROJECT_ID>`, `iad1`), backend
on Railway (service `<BACKEND_URL>`, `iad1`), with the encrypted DB and keys in a
Railway volume at `/data`. Built and verified this session: SQLCipher live, `active_kid`
`k20261216-e77baa`, 15/15 sealed, five suites green.

**Why that is a demo and not a production topology.** Art. 22 requires local storage; SBB/94/2025
Part 5 requires it for anything a bank touches. Both hosts are US regions.

**The precise, non-obvious split.** *Static assets are not personal data.* So:

```
  KEEP                          MUST MOVE
  ─────────────────────────     ─────────────────────────────────────────
  public/ SPA on Vercel         backend + SQLCipher DB + keys + logs
  (no PII in the bundle)        → an Ethiopian data centre
  CSS/JS/i18n/PDF templates     → photos, accounts, payment_events,
  (PDF *output* is generated     consents, inquiries, audit_log,
   client-side or in-country)    assessments, sms_messages
```

**Recommended target:** Ethio Telecom / national data centre, or an in-country VPS with a second
in-country replica for backup (Art. 22 covers *backup* too, per SBB/94/2025). Everything already
works: `Dockerfile` + `docker/entrypoint.sh` + the `ESKOR_DB_KEY` / `ESKOR_KEYS_JSON` /
`ESKOR_SERVER_HMAC_KEY` host-secret path are portable to any Linux host with persistent disk.
`render.yaml` and `fly.toml` remain valid for the demo tier only.

**Concrete steps.**
1. `public/vercel.json` → rewrite `/api/(.*)` at the in-country host (one-line change; the
   interpolation experiment showed `$VAR` is parsed as a capture group, so it must be a literal host).
2. `ESKOR_CORS_ORIGINS` in `backend/config.py` → the Vercel origin, since the API becomes
   cross-origin once the proxy hop is removed — or keep the Vercel rewrite and stay same-origin.
3. **TLS**: `docs/SECURITY.md` §7 already lists National PKI TLS + mTLS as an open gap. In-country
   hosting without a trusted certificate chain is worse than Railway with one; sequence them together.
4. **Key custody**: with real data, `data/db.key` and `keys.json` must not sit in a
   `*.up.railway.app` variable store either. Move to the in-country secret store and rotate
   (`security.rotate_kek()` exists at `backend/security.py:187`).
5. Until step 1-4 are done, **the demo dataset must stay synthetic** and the README status line
   ("not connected to real banks… would require an NBE licence") stays on the landing page.

---

## 3. The ten adoptions, in build order

Each is stated as: source system → what to build → where it lands in this repo → acceptance test.

### P1 — Signed consent artefact (India AA, para 17 · PDP Arts. 8-9, 11)

Replace `consents.granted BOOLEAN` with the Indian seven-attribute object, adapted to Art. 8's
unbundling rule. India's artefact records *"customer identity; nature of the financial information
requested; purpose of collection; identity of the recipients; a URL or other address to be notified
every time the artefact is used; consent creation date, expiry date and the identity and digital
signature of the AA"* — is revocable at part granularity, and must be "loggable, auditable and
verifiable" ([Veritect](https://veritect.ai/digital-data-ai-law/rbi-account-aggregator-directions-2025)).

```sql
CREATE TABLE consent_artefacts (
  id TEXT PRIMARY KEY,            -- ULID
  borrower_id INTEGER NOT NULL,
  purpose TEXT NOT NULL,          -- 'origination'|'account_management'|'collections'|'insurance'|'kyc'
  data_classes TEXT NOT NULL,     -- JSON array: accounts, payments, income, photos, fayda_profile
  recipient_kind TEXT,            -- 'institution'|'insurer'|'self'
  recipient_id INTEGER,
  window_start REAL, window_end REAL,
  fetch_frequency TEXT,           -- 'once'|'daily'|'on_application'
  data_life_days INTEGER NOT NULL DEFAULT 90,
  notify_url TEXT NOT NULL,
  created REAL NOT NULL, expires REAL NOT NULL,
  signature TEXT NOT NULL,        -- Ed25519; reuse backend/security.py signing keys
  revoked REAL,                   -- part-granularity revocation
  scope_granularity TEXT          -- JSON: which classes remain valid after partial revoke
);
```

Acceptance: (a) an institution pull with no valid artefact returns **423/403 with a machine-readable
reason**; (b) revoking one data class stops that class flowing while others continue;
(c) expiry auto-enforces and the erasure job proves deletion (Art. 28); (d) the photo/Fayda-profile
flow requires a **separate, written, purpose-specific** artefact because Art. 9 prohibits biometric
processing otherwise; (e) registration refuses any borrower whose Fayda-derived age is under 16
without a guardian artefact (Art. 11). Effort: **M** (schema + one endpoint + UI consent wizard
already 3-step).

### P2 — Inquiry ledger and permissible purpose (US FCRA · India · the billing backbone)

**ESKOR has no record of who looked at whom.** That is simultaneously a compliance failure, a lost
billable event and a lost product ("who saw my credit file?" is the single most-requested consumer
feature in mature markets).

```sql
CREATE TABLE inquiries (
  id INTEGER PRIMARY KEY, borrower_id INTEGER, business_id INTEGER,
  institution_id INTEGER NOT NULL, purpose TEXT NOT NULL,
  artefact_id TEXT,                     -- FK → consent_artefacts; NULL ⇒ reject
  response_fields TEXT,                 -- what was actually released
  latency_ms INTEGER, ts REAL NOT NULL,
  billable INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX ix_inquiries_subj ON inquiries(borrower_id, ts);
CREATE INDEX ix_inquiries_inst ON inquiries(institution_id, ts);   -- entitlement + invoice
```

Acceptance: `/api/borrower/summary` gains a **"Recent access"** list; `/api/institution/*` refuses
without `purpose` ∈ an enumerated permissible set; monthly invoice derivable from `inquiries` alone;
every inquiry row lands in the sealed audit chain (already available via `audit_seals`). Effort: **S**.
**This is the highest ROI item in the entire report — it is compliance, product and revenue in one table.**

### P3 — Dispute workflow with a clock (FCRA 30 days · India 30 days · PDP Arts. 27, 31)

`data_requests(kind='correction')` is a mailbox today. It needs to become a routed state machine with
the furnisher:

```
received → acknowledged(≤2d) → sent_to_furnisher(≤3d) → verifying
        → corrected_and_rescored | upheld(reason_codes) → notified_to_subject
             SLA: 30 days total, 45 with an extension notice
```

On correction: **suspend the disputed line in scoring**, re-emit the score, notify every institution
that pulled that record in the last 90 days (this is the piece everyone skips and every regulator
asks for). ESKOR's Ed25519 audit seals and hash chain are a genuine differentiator here — a bureau
that can *cryptographically prove* a record was not retro-edited is a bureau that settles disputes
in hours. Effort: **M**.

### P4 — Portfolio monitoring and batch scoring (report 2 §6.3: the 70%-margin product)

Nothing in ESKOR is batch. Add:
- `POST /api/institution/batch/score` (upload a list of FINs, get scores + reason codes; asynchronous with a webhook).
- **Early-warning triggers**: DPD migration, utilisation spike, new inquiry velocity at *other*
  members, arrears appearing elsewhere. Reuse `payment_events` + `rate_hits`.
- `GET /api/institution/portfolio/summary` with a cohort report.
- A **monthly file** to each member (the anchor of an annual contract).

Acceptance: a member can produce a dated portfolio-risk report from ESKOR data alone; batch of
100k records < 10 minutes; alert delivered within one day of the trigger. Effort: **L**.
This converts ESKOR from an origination lookup into a **servicing dependency** — which is what
retention actually means.

### P5 — Score range, reason codes, trended data and model monitoring

1. **Dual-emit.** Keep 1-100 for the borrower app; add **300-900** in the institution API, so a
   bank's existing policy engine (already tuned to CIBIL/FICO-class numbers) can ingest it without
   re-baselining. Map monotonically, publish the mapping table, never change it silently.
2. **Reason-code catalogue.** `scoring.py` already computes `points` and `max_points` per factor;
   derive a stable code list (`PH-02 delinquency_30_89dpd`, `UT-01 utilisation_gt_70`, …) with Amharic
   and Afaan Oromoo strings — `assets/i18n.js` already ships trilingual.
3. **Trended features.** `payment_events` and `score_history` make 6/12/24-month balance and DPD
   trajectories computable. This is FICO 10 T's entire edge and VantageScore 4's, and ESKOR already
   has the raw rows. Weight `utilization` (0.15) → a trajectory, not a snapshot.
4. **Monitoring harness.** PSI on score distribution monthly; a champion/challenger flag on
   `WEIGHTS`; and — the number that sells — **default-rate lift versus each lender's own baseline**.
5. **Stability contract**: document the score's meaning and freeze the band edges across versions;
   publish version in every response (`meta.scoring_version`). Effort: **M** (2,3) / **M** (4).

### P6 — Identity resolution and the match-rate metric (every system in report 1)

Fayda FIN is the deterministic key; the problem is the **99% of Ethiopian records that do not yet
carry it** (legacy bank files, TIN-only SMEs, SACCO members). Build the resolution layer now:
`identity_candidates(fayda_fin, tin, full_name_am, full_name_la, phone, dob, region, woreda,
confidence, decision, reviewed_by)` with deterministic match on FIN/TIN, then probabilistic scoring
on name+phone+DOB, an **auto-merge threshold**, a manual-review queue below it, and reversible
merge/split. Publish **match rate** as a first-class dashboard number — no bureau in the world
does, and it is the actual quality signal lenders care about. Effort: **L**.

### P7 — Opt-out positive registry for members (Brazil Cadastro Positivo)

The decisive coverage choice, and the one to get right legally. Design: **collection on an opt-out
basis for members under their reporting contract; use requiring purpose and notice**; cancel-on-notice
within 30 days; **5-year cap on negative records** with automatic expiry; prohibited inputs
enumerated in code as a hard blocklist (already true: `scoring.py` excludes ethnicity, religion,
health, political opinion, gender, age).

Ethiopian adjustment: Art. 9's prohibition on sensitive data means Brazil's *unconditional* opt-out
is **not** available for sensitive classes; the lawful shape is opt-out for **credit-conduct data
processed under the lender's legal obligation** (Art. 7(2)(c)) with notice, and **written
purpose-specific consent** for anything sensitive. Add `data_age_days` per institution and reject
stale files: **freshness ≤7 days for origination, ≤30 days for monitoring.** Effort: **M**.

### P8 — Thin-file and new-to-credit tier (India UPI/GST · Kenya telco · telebirr)

ESKOR's separate "Thin file" band is the right instinct. Make it a product: score from wallet
history, airtime top-up regularity, utility payments, merchant receipts, and (later) tax/TIN
filings — the Ethiopian equivalents of UPI and GST. Available rails: **telebirr Mela/Sanduk**
(scoring today on telecom usage plus wallet history, 1-10% facilitation fee),
**EthSwitch**, **Michu/Efoyta/Abol/Lewedaje/Malefiya/Ansar** transaction streams, and the
>ETB 50bn MSME digital book.

**Carry the honest caveat from India:** better rails did not automatically increase inclusion —
CIBIL's new-to-credit share of originations *fell* from ~19% to ~16% (2023→2025), with NTC
consumption loans down ~21% YoY after the unsecured-credit stress
([Dealplexus](https://www.dealplexus.com/blog/ai-loan-underwriting-credit-scoring-india)). So:
weight **income regularity and transaction stability over raw volume**, reserve the fastest
approval tiers for unusually clean signals, and report NTC share as a monitored KPI rather than a
launch promise. Effort: **M**.

### P9 — Adverse-action notice and human review (PDP Art. 31 · Brazil art. 5 IV/VI)

Art. 31 gives every Ethiopian the right **not to be subject to a decision based solely on automated
processing**, with human intervention. Build:
- `POST /api/borrower/decisions/{id}/review` → queues a named human, records the outcome and the
  reviewer, feeds back into the dispute path.
- The notice itself, generated from the reason codes in P5 + P1: **main criteria considered**, the
  data source that produced them, the furnisher's identity, and how to dispute — as a PDF via the
  existing `fpdf2` report path, in the borrower's chosen language (Art. 24 transparency; the Eighth
  Schedule-analogue in India's DPDP is the precedent for language choice).
- Persist the notice hash in `audit_log` so the response to an ECA complaint is a query, not an
  archaeology project. Effort: **S/M**.

### P10 — Give-to-get membership, entitlements and tariffs (report 2 §5)

Encode the commercial contract in the schema, not in a PDF: `memberships(institution_id, tier,
filed_rows_90d, pull_quota, rate_etb, monitoring_contract, effective_from, neutrality_ack)`.
Enforce at `/api/institution/*`: **pull entitlement is a function of filing volume** (India's
mandated-membership logic, delivered by contract instead of statute). Publish the tariff with a
CPI+3% escalation cap, announced two quarters ahead. Effort: **S**.

---

## 4. What not to copy

| Reject | From | Why, in Ethiopia |
|---|---|---|
| Per-score royalty as the primary model | FICO | Requires a mandated standard; ESKOR has no protected position and the US showed a mandate can vanish in 12 months |
| Three parallel national bureaus + tri-merge | USA | A ~8-30-lender market cannot support three custodians; it would fragment the only asset (coverage) |
| State-built national scoring | China | No equivalent data capacity; and the NBE's PCR already exists and is the thing to interoperate with, not compete with |
| Punitive listing before consumer protection | Kenya 2019-21 | Produced 4.6M listings, a presidential freeze, and a 50% collapse in lending |
| Vertical integration: lend + score + hold the data | Ant Group | Invites the licence regime; also makes every prospect a competitor. **Put neutrality in the membership agreement.** |
| Microservice rewrite / lakehouse | Silicon Valley instinct | A single-file SQLCipher monolith is the *correct* architecture at 90k enquiries/yr; the cost discipline in report 2 §6.3 depends on it |

---

## 5. Roadmap

### Months 0-1 — the compliance floor (no new features)
P0 in-country hosting + TLS chain + `vercel.json` repoint · P0c appoint a DPO, prepare the ECA
registration pack and a DPIA · P0d write the 72-hour breach runbook in `docs/SECURITY.md` §7 style ·
**P2 inquiry ledger** · **P1 consent artefact** · age gate · README status line kept honest.
*Exit test:* a bank's own compliance function signs off on the architecture at `GET /api/security/status` +
a printed DPIA.

### Months 2-3 — trust and correctness
P3 dispute state machine with 30-day SLA · P5 reason codes + dual 300-900 emit + `scoring_version`
· P7 negative-record expiry (5 years) and freshness SLA · P9 adverse-action notice + human review ·
P10 membership/entitlement enforcement.
*Exit test:* `ui_test_governance.py` (new) proves a pull without an artefact fails, a partial
revocation works, a dispute re-scores and notifies prior pullers.

### Months 4-6 — the product that sells
P4 batch + portfolio monitoring + velocity alerts · P5 trended features and PSI harness ·
P6 identity resolution with a published match rate · P8 thin-file alternative-data tier (start with
one wallet partner).
*Exit test:* first **annual** monitoring contract signed; measured lift versus a lender's own
baseline on ≥1,000 loans.

### Months 7-12 — scale the network
Sign 3 anchor banks + 2 MFIs/SACCOs + 1 wallet under year-one free access · utility/telecom feed
negotiations · insurance and marketplace at ≤0.4% of funded amount · open the borrower app to
non-demo traffic in-country · prepare the NBE bureau-licence submission.
*Exit test:* ≥4M credit-visible individuals resolvable, median data age ≤5 days, ≥250k paid
enquiries.

---

## 6. Metrics (the dashboard ESKOR does not have yet)

| Metric | Target y1 | Target y3 | Why it is on the list |
|---|---|---|---|
| **Coverage**: credit-visible adults | 500k | 4M | the only number that determines whether the score is worth buying |
| **Median data age** (days) | ≤7 | ≤1 | freshness *is* the product (report 1 §5.8) |
| **Identity match rate** | ≥97% | ≥99.5% | nobody publishes it; publish it and win |
| **Dispute cycle time** (days, p95) | ≤30 | ≤10 | the regulatory trust test |
| **Enquiries per reporting institution / month** | 300 | 4,000 | revenue denominator (report 2 §6) |
| **Contribution per enquiry** | − | ≥70% | the margin ladder |
| **New-to-credit share of scored originations** | 15% | 30% | inclusion, measured not promised (§P8 caveat) |
| **Scored-vs-defaulted lift vs lender baseline** | +10% b-revenue | +25% | the only number a credit committee buys |
| **NRR across members** | — | ≥110% | proves monitoring, not lookups |
| **PSI (population stability)** | <0.1 | <0.1 | a score that drifts is a score that is distrusted |

---

## 7. Data-supply playbook

Sequenced by who has the most to gain from joining first:

1. **Digital-native lenders** — the Michu/Efoyta/Abol/Lewedaje/Malefiya/Ansar cohort. They are
   scoring on private data today, they cannot see cross-lender exposure, and India's AA experience
   says the data-starved segment adopts first (**NBFCs ~60% of AA lending; public-sector banks
   <1%**). Pitch: *"you are underwriting against an empty denominator; file 90 days of history and
   get shared exposure plus fraud velocity back."*
2. **One cooperative bank with a national branch network** — the political anchor; SACCO adjacency.
3. **The NBE/PCR itself**, as an interoperating party rather than a competitor: the state register
   already has the mandate to require reporting. ESKOR's credible pitch is that it is the layer that
   makes digital lenders *reportable*, which is already mandatory and currently not operational.
4. **telebirr / wallets** — the largest single alternative-data source in the country.
5. **SACCOs and MFIs as full subscribers, not just furnishing sources** — Kenya's most consequential
   2020 reform, and Ethiopia's SACCO sector is where MSME credit actually lives.
6. **Utilities, revenue/tax, courts, insurers** — the enrichment tier (report 1 §1 recommendations).

Contract shape for all of them: give-to-get 1:1, written neutrality covenant (ESKOR never lends,
never resells identity data, never prices its own credit), published tariff, dispute SLA,
5-year negative-record cap, in-country processing representation, and a data-portability exit
clause — the last one being what makes a small market comfortable depending on a single vendor.

---

## 8. Risk register

| Risk | L | I | Mitigation |
|---|---|---|---|
| PDP directives land with a different reading of opt-out collection | M | H | Build consent-artefact-first; make opt-out a *module* behind the artefact layer, not the foundation |
| SBB/94/2025 blocks a foreign-hosted vendor outright | **H** | **H** | **P0 in-country hosting; do not onboard a bank before it** |
| NBE licences a competing public/private bureau | M | M | Interoperate, publish portability, own the identity + consent rails rather than the rows |
| Political backlash against listing (Kenya pattern) | M | H | Never ship a "blacklist"; small-ticket listing floor; publish dispute SLAs; free annual report |
| Model underperforms at real volumes | M | M | Champion/challenger, PSI, per-lender lift measurement before any pricing claim |
| Single-vendor fragility in a 20-lender market | M | H | Documented restore drill (already done 2026-12-25), RPO/RTO commitments, exit portability |
| Key custody in a foreign secret store | M | **H** | Rotate after migration (`security.py:187`); move off Railway variables; consider HSM/KMS per `docs/SECURITY.md` §7 |
| Biometric/photo processing without an Art. 9 exception | M | **H** | Separate written purpose-specific artefact; consider dropping Fayda photo storage entirely — it buys little and costs a lot of liability |

---

## 9. The next five changes in this repo

1. **`backend/db.py`** — add `inquiries` and `consent_artefacts` (§3 P1, P2). Everything downstream depends on these two tables.
2. **`backend/server.py`** — gate `/api/institution/borrower/{id}` and `/api/institution/business/{id}`
   on `purpose` + valid `artefact_id`; write the inquiry row inside the existing audit chain.
3. **`backend/scoring.py`** — emit `{score_100, score_900, reason_codes[], version}`; convert
   `utilization` to a trended feature from `payment_events`.
4. **`public/vercel.json` + `DEPLOYMENT.md`** — repoint at the in-country host when it exists; mark
   Railway/Vercel explicitly as the **demo tier for synthetic data only**.
5. **`scripts/ui_test_governance.py`** (new) — assert no-artefact pull is refused, partial revocation
   takes effect within one request, a dispute re-scores and notifies prior pullers, and an under-16
   registration is blocked without a guardian artefact. Run it with `ESKOR_BASE` like the other five.

---

## 10. Open questions I cannot answer from research

1. **Does ESKOR intend to be a licensed credit bureau, or the consent/analytics rail under the NBE's
   PCR?** Report 1 §1.6 favours the rail; §P0's licensing cost favours whichever path the NBE will
   actually permit. This decides whether to build give-to-get membership (private bureau) or FIP/FIU
   style data-blind transit (rail).
2. **Which entity signs the first bank?** A bank-owned structure (Brazil's Quod) gets data fastest
   and trust slowest; a neutral vendor is the reverse. Kenya's and Ant's lessons both favour neutrality.
3. **Is the NBE willing to grant a sandbox/reference exemption** for digital lenders who cannot
   currently reference the PCR? If yes, that is the wedge: ESKOR becomes the interim reference source.
4. **What is the appetite for biometric data at all?** Dropping `photos` and the Fayda-profile
   endpoint would remove the largest slice of Art. 9 exposure for near-zero product loss.
5. **Do you want me to start on P1/P2 (consent artefact + inquiry ledger) now?** They are the
   smallest changes with the largest compliance and revenue consequence, and both are additive —
   nothing in the current app breaks.

---

*Method note: claims about other countries come from the sources listed in reports 1-2, read
2026-12-25; the Ethiopian legal reading is based on the Proclamation's published text and three
secondary legal analyses, and is not legal advice — engage Ethiopian counsel before filing anything
with the ECA or the NBE. Statements about this repository's code are verified directly against the
files named, at commit `f997623` / `main` `20a369b`.*
