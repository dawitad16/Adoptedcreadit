# Financial Model — ESKOR Consent-and-Analytics Rail (v2)

**Status:** planning model, not guidance.
**Currency:** Ethiopian Birr (ETB). USD equivalents at **1 USD = 119 ETB**, the rate implied by
the World Bank figure used throughout the research (ETB 50 bn ≈ $421 M of digital MSME credit).
**Basis:** every number below is *my estimate on stated assumptions*, except where a benchmark is
cited from `docs/research/02-business-and-profit-models.md`, which carries its own sources.
Each assumption is a knob and §12 lists them with the test that would falsify it.

This document **supersedes** §6 of research report 02 for the v2 rail. Where the two differ,
§1.3 explains why.

---

## 1. What changed when the bureau became a rail

### 1.1 The product is no longer a score

The v1 prototype sold a score. The v2 rail sells **a lawful, metered, auditable data release**.
That is a different cost structure and a different pricing object, and it is what the code actually
implements:

| Rail product | Where it lives in code | Price object |
|---|---|---|
| Consent artefact issuance + verification | `rail.create_artefact()`, `rail.verify_artefact()` | not billed (it is the licence to bill) |
| Metered data release (the pull) | `rail.authorize_pull()` → `rail.log_inquiry(billable=…)` | **ETB 45 / 20 per honoured release** |
| Statutory subject access | `purpose="self"` short-circuit | **free** (Art. 25 — access is free of charge) |
| Who-seen ledger, disputes, human review | `/api/rail/seen`, `/api/rail/disputes`, `/api/rail/decisions/{id}/review` | free to the subject, cost to the rail |
| PCR relay filing | `pcr_filings`, `/api/rail/filings` | bundled into membership (filing is a duty, not a product) |
| Monitoring / portfolio feeds | planned (`docs/PLAN.md` P4) | **ETB 2.5 per record per month** |
| Marketplace + insurance | existing offers/insurance surface | ≤0.4 % of funded amount |

### 1.2 Why a rail is the cheaper business to run

The rail does **not** become the system of record for credit history. It holds the consent ledger,
the inquiry ledger, opaque subject tokens and sealed payloads it cannot read. That is a smaller,
cheaper, and — critically — a *less target-shaped* data estate, which is what makes in-country
hosting affordable (Art. 22 PDP; NBE SBB/94/2025 Part 5).

### 1.3 The one number that moved

Research report 02 priced every pull at ETB 45. The rail's published terms
(`/api/rail/terms`, `member_terms`) price **decision pulls at 45 and servicing pulls at 20**.
The realised average price is therefore **ETB 32.00**, not 45:

```
0.40 × 45  (origination)
0.08 × 45  (insurance)
0.52 × 20  (servicing: account management, collections, fraud, KYC)
─────────────────────────
ETB 32.00 per honoured release
```

This lowers year-1 pull revenue from ETB 4.05 M to **ETB 2.88 M** and raises the pure-pull
breakeven from 216,895 to 308,442 enquiries. §6 shows why that is the right trade, and §7 shows
the monitoring line absorbs most of it.

---

## 2. Demand model

Enquiry volume is not a function of population. It is a function of **member count squared**,
because give-to-get reciprocity (`rail.check_give_to_get`) makes every member both a supplier and
a consumer:

```
honoured releases/yr  ≈  members × active files per member × pulls per file per year
```

| Variable | Y1 | Y2 | Y3 | Basis |
|---|---|---|---|---|
| Reporting institutions | 8 | 18 | 30 | 140 NBE-registered institutions in the registry; realistic first-year conversion is single digits (Kenya's CIS started with banks; India needed a mandate for all four CICs) |
| Files under the rail | 60,000 | 240,000 | 620,000 | Brazil's opt-out default seeds the base without per-query consent; Fayda FIN is the join key |
| **Honoured releases** | **90,000** | **420,000** | **1,150,000** | ≈1.5 pulls per file per year in Y1, rising to 1.9 as servicing feeds turn on |
| Refused releases (not billed) | 2,300 | 12,600 | 41,000 | ~2.5 % of attempted pulls, gate-raised; `inquiries.billable=0` |
| Statutory free reads (Art. 25) | 40,000 | 180,000 | 460,000 | one per file per institution per year, India's rule |

**Sanity check on the denominator.** Digital MSME credit alone passed ETB 50 bn (~$421 M) in 2.5
years across Michu, Efoyta, Abol, Lewedaje, Malefiya, Ansar and telebirr Mela. At an average
facility of ETB 45,000 that is roughly 1.1 M originations in 2.5 years — the 1.15 M *rail
releases* assumed for Y3 is consistent with those originations plus servicing and KYC reads, and
does not require the whole credit population to be onboarded.

---

## 3. Price architecture

Published at `GET /api/rail/terms` and stored per member in `member_terms`:

| Purpose | Class | ETB | Rationale |
|---|---|---|---|
| `origination` | decision | **45** | anchored to avoided loss: a 100,000-ETB loan at 5 % loss-avoided is worth ETB 5,000 to the lender |
| `insurance` | decision | **45** | underwriting decision, same value density |
| `account_management`, `collections`, `fraud`, `kyc` | servicing | **20** | must be cheap enough that lenders monitor *continuously*; monitoring is where the margin actually is (§6) |
| `self` | statutory | **0** | Art. 25: access is free |
| Monitoring feed | recurring | **2.5 / record / month** | batch, scheduled, sold annually — highest margin line |
| Marketplace / insurance binding | outcome | **≤0.4 % of funded amount** (0.25 % modelled) | kept below origination fees so the rail never lives in the spread |
| Membership fee | — | **0** | deliberate: India's RBI-capped membership fees mean CICs live entirely on queries. Charging to join caps the network |

**Give-to-get is a commercial term, not a moral one.** An institution that files nothing pulls
nothing (`E_NOT_MEMBER`, `E_RECIPROCITY`). The pilot tier's free-through window
(`member_terms.free_through`) is the customer-acquisition budget, and it expires on a date in the
database rather than in a PDF.

---

## 4. Unit economics, per honoured release

| | ETB |
|---|---|
| Realised price (mix-weighted, §1.3) | 32.00 |
| Variable infrastructure cost | −1.20 |
| Borrower notification (55 % standing path × 0.35) | −0.19 |
| **Contribution per release** | **30.61** |

Contribution margin per release: **95.7 %**. The variable cost is nearly nil because a release is
one SQLCipher read plus an Ed25519 signature check (~10 ms); the real cost of this business is
fixed (§5), which is exactly FICO's shape — FICO stores no consumer data at all and FY25 Scores
revenue of $1,168.6 M carried $1,026.2 M of segment operating income (≈88 %).

**The rail's unit economics are not the constraint. Volume is.**

---

## 5. Cost structure

| Line | Y1 | Y2 | Y3 | Notes |
|---|---|---|---|---|
| Fixed base (people, in-country hosting, compliance, sales) | 9.5 M | 14.0 M | 20.0 M | 6–8 FTE → 14 FTE; the single-file backend and static SPA mean no microservice estate to feed |
| Variable (releases × 1.20) | 0.108 M | 0.504 M | 1.380 M | |
| Notification delivery | 0.017 M | 0.081 M | 0.221 M | SMS/push per standing-path release |
| **Total cost** | **9.625 M** | **14.585 M** | **21.601 M** | |

Fixed-cost content the rail carries that a normal SaaS does not: ECA registration and the processing
register (PDP Arts. 33–38, **before** processing starts), a DPO (Art. 40), DPIAs, an annual
independence audit of the consent ledger, and 72-hour breach-notice readiness (Arts. 43–44). Those
are in the 9.5 M line; if the ECA's registration channel lands with a fee, it is a one-off and a
rounding error at this scale.

---

## 6. Three-year forecast

| | **Year 1** | **Year 2** | **Year 3** |
|---|---|---|---|
| Reporting institutions | 8 | 18 | 30 |
| Honoured releases | 90,000 | 420,000 | 1,150,000 |
| Pull revenue | 2.88 M | 13.44 M | 36.80 M |
| Monitoring + membership | 1.20 M | 5.50 M | 14.00 M |
| Marketplace + insurance | 0.40 M | 3.10 M | 9.50 M |
| **Revenue** | **4.48 M** | **22.04 M** | **60.30 M** |
| Fixed cost | (9.50 M) | (14.00 M) | (20.00 M) |
| Variable + delivery | (0.125 M) | (0.585 M) | (1.601 M) |
| **Contribution (EBITDA-equivalent)** | **(5.15 M)** | **+7.46 M** | **+38.70 M** |
| Contribution margin | −114.9 % | 33.8 % | 64.2 % |
| Contribution, USD | −$43,238 | +$62,648 | +$325,199 |
| **Cumulative contribution** | (5.15 M) | **+2.31 M** | **+41.01 M** |

Profit bridge to a statutory-style bottom line (Year 3, illustrative — no tax advice):

```
contribution                     ETB 38.70 M
depreciation & amortisation      ( 3.00 M)   15% of the fixed base
─────────────────────────────────────────
EBT                              ETB 35.70 M
Ethiopian corporate tax, 30%     (10.71 M)
─────────────────────────────────────────
NET PROFIT                       ETB 24.99 M   =  $209,992   (41.4% net margin)
```

**Read this against the benchmarks, not against FICO.** CIBIL — a bureau with 2.5 bn records,
7,000+ members and a legal mandate to be queried — reported FY26 revenue of ₹2,246 Cr and PAT of
₹716 Cr, a **31.9 % net margin**. The model's Y3 net margin of 41.4 % is *above* CIBIL's because the
rail's data estate is thinner and it carries no scoring-model monopoly royalty. A rail that starts
assuming FICO-like 88 % margins will price itself out of the market it needs to create.

**Break-even is crossed inside Year 2** on a cumulative basis, and the single-year crossing happens
at ~271,000 releases (§7).

---

## 7. Breakeven algebra

Required honoured releases to cover the fixed base, after monitoring contribution:

```
breakeven = (fixed − monitoring_contribution) / (32.00 − 1.20)
```

| | Y1 cost base | Y2 | Y3 |
|---|---|---|---|
| With the monitoring line | **271,039** | 283,117 | 212,987 |
| Pulls alone, no monitoring | 308,442 | 454,545 | 649,351 |
| Reference: single ETB 45 price (report 02) | 216,895 | — | — |

Three conclusions the arithmetic forces:

1. **The two-tier price costs 91,547 releases a year of headroom** (308,442 − 216,895, at the Y1
   cost base). The monitoring line buys that back and more (308,442 → 271,039), so **monitoring is
   not an extra product — it is the collateral for the ETB 20 servicing price.** Ship it, or price
   at 45 flat.
2. **Y1 is structurally loss-making and should stay that way.** 90,000 releases × ETB 32 = ETB 2.88 M
   against a ETB 9.5 M base. No price at 45 fixes Y1; only cost discipline and a bigger member base
   do. Hence year-one free access is worth more than year-one revenue.
3. **Servicing volume is the growth engine, not origination.** At 52 % of releases and ETB 20,
   servicing is 40 % of pull revenue — and it is the only line that recurs without a new loan being
   written.

---

## 8. Sensitivity

Year-2 contribution (ETB M), price × volume, all else held:

| price stance | 50 % vol | 75 % vol | base vol | 125 % vol | 150 % vol |
|---|---|---|---|---|---|
| servicing halved (20→10) | −3.51 | −1.01 | +1.49 | +3.98 | +6.48 |
| 25 % cut across the board | −2.01 | +1.23 | +4.47 | +7.71 | +10.96 |
| **base 45 / 20** | **−0.52** | **+3.47** | **+7.46** | **+11.44** | **+15.43** |
| 25 % rise | +1.16 | +5.99 | +10.82 | +15.64 | +20.47 |

**Volume is the fragile variable; price is the lever you control.** A 25 % price cut costs ETB 3.0 M
of Year-2 contribution; a 50 % volume shortfall costs ETB 7.98 M — and volume shortfall is not
within our control, being a function of how fast 140 licensed institutions decide to file. The
response is not price defence, it is **anchor members**: three or four banks and two wallets on
give-to-get terms carry the base, and the free-through window is what buys them.

Second-order risks worth naming:

- **Reporting cadence.** The freshness gate (`rail.FRESHNESS_MAX_DAYS`) is set to 45 days for
  origination because banks report to the NBE's PCR monthly. If monthly cadence slips to quarterly,
  data ages past the limit, *refusals rise*, and revenue falls without any customer leaving. This is
  the single most important operational KPI: `median_data_age_days` in `/api/rail/stats`.
- **Enforcement asymmetry.** Proclamation 1321/2024 has no implementing directives, no registration
  channel and no enforcement track record as of late 2026. The rail is built to be compliant on day
  one; it cannot assume the regulator will discipline free-riders on our timescale.
- **Marketplace re-characterisation.** If the NBE reads the ≤0.4 % take as intermediation, that line
  (ETB 9.5 M in Y3, 16 % of revenue) disappears. It stays separately contracted and optional.

---

## 9. Forecast gain — what the system gets

Revenue is our gain; the *market's* gain is the reason lenders pay it. Modelled for Year 3:

| Assumption | Value |
|---|---|
| Origination releases | 0.40 × 1,150,000 = **460,000** |
| Average exposure decided | ETB 60,000 |
| Loss-rate improvement from thin-file visibility | **0.8 pp** |
| **Losses avoided** | 460,000 × 60,000 × 0.008 = **ETB 220.8 M** |
| Rail revenue in the same year | ETB 60.3 M |
| **Value ratio to the market** | **3.7 : 1** |

0.8 pp is deliberately modest. The defensible mechanism is not "better scores" — it is that
**ETB 50 bn of digital MSME credit has been written against a PCR that is not yet open for
referencing**, i.e. lenders are underwriting digital loans with no bureau input at all. Moving from
*no* visibility to *some* visibility is where the gain is, and Brazil's Cadastro Positivo is the
existence proof that opt-out positive data is what produces it.

**Inclusion gain, measured rather than claimed.** Report 02 records that India's AA rail grew fast
while its *new-to-credit* share of originations **fell from ~19 % to ~16 %**. A rail tuned only for
the already-scoreed monetises the file and misses the unfiled. The rail therefore publishes:

| KPI | Target |
|---|---|
| Share of releases on `thin_file=true` subjects | ≥20 % by Y3 |
| Files first-visible in the year (no prior record) | tracked per member |
| Median `data_age_days` | ≤30 |
| Disputes resolved inside the 30-day SLA | ≥95 % |
| Consent refusals as a share of attempted pulls | ≤5 %, all reasons disclosed |

---

## 10. Capital requirement

| | ETB | USD |
|---|---|---|
| Peak cumulative deficit (end Y1) | 5.15 M | $43,238 |
| Working-capital and contingency buffer (~35 % of a fixed year) | 3.33 M | $27,965 |
| **Funding to reach cash-flow positivity in Y2** | **8.5 M** | **$71,179** |

Use of funds, in order: engineering to production (in-country hosting, National PKI TLS, mTLS, HSM
custody for the KEK), the compliance estate the law actually requires (ECA registration, DPIA, DPO,
annual ledger audit), and anchor-member acquisition. Not: data purchase. The rail's data comes from
members under give-to-get, which is the whole point of the model.

---

## 11. Benchmarks the model is calibrated against

| Model | Observed | What we took | What we refused |
|---|---|---|---|
| **FICO** | FY25 Scores $1,168.6 M revenue / $1,026.2 M segment operating income (≈88 %); FY26 total $2,534.9 M; capex $8.9 M; stores no consumer data; mortgage royalty $4.95 → ~$10 | per-decision metering as the billing primitive; asset-light cost shape | a per-score royalty as the *primary* model — it requires a monopoly score, which the NBE will not grant a private party |
| **CIBIL / India CICs** | FY26 revenue ₹2,246 Cr, PAT ₹716 Cr (31.9 % net, ~46 % EBITDA, ~94 % ROCE); 2.5 bn records; 7,000+ members; membership fees RBI-capped so all revenue is queries | query-only revenue; capped membership fees; one free statutory report per person per CIC per year | four parallel bureaus + tri-merge — that is a solution to a market 100× larger |
| **India AA** | 2.61 bn accounts, 252.9 M users, ~180 FIPs, ~750 FIUs, 285.5 M consents, ₹1.67 lakh Cr across 18.9 M loans; NBFCs ~60 % of AA lending, PSBs <1 % | the consent artefact as a signed, revocable, auditable object; data-blindness (no data at rest, no other business) | — the new-to-credit regression is a warning, not a model (§9) |
| **Brazil** | Cadastro Positivo is **opt-out** (Lei 12.414): gestor may add payment data without consent if it notifies within 30 days and allows cancellation; 154 M+ active Open Finance consents | the standing-enrolment default (`rail.STANDING_*`) that makes the book deep enough to score | bundling sensitive data into the default — Art. 9 forbids it, so `E_SENSITIVE_ARTEFACT_REQUIRED` |
| **China** | PBOC rejected all 8 private scoring pilots; Ant took 30–40 % of loan interest as "technology service fees" and banks bore the losses | — | originate-and-score. The neutrality covenant in `member_terms.neutrality_ack` exists specifically to make that unownable |
| **Kenya** | CBK withdrew submission rights from 337 unregulated DCPs (2020) → book fell KSh 4 bn → 2 bn; LN 225/2021 froze negative listing <KSh 5 M | dispute-first governance, listing discipline | punitive listing before consumer protection exists |
| **US price war** | FHFA approved VantageScore 4.0 (Jul 2025); Experian made scores free, TU $4.00, EFX $4.50; bureaus raised file prices 40–50 % for 2026 | — | pricing that leaves room to be undercut. ETB 45 ≈ $0.38 is already below the US floor |

---

## 12. Assumption register

Each knob, what we believe, and the test that kills it. Update this table or the model is theatre.

| # | Assumption | Value | Falsification test |
|---|---|---|---|
| A1 | Institutions converting in Y1 | 8 | Pilot LOIs signed by month 3; zero LOIs ⇒ fixed base must drop to ~6 M |
| A2 | Releases per file per year | 1.5 → 1.9 | Measured directly from `inquiries`; if <1.0, the monitoring pitch is wrong |
| A3 | Realised price mix 40/8/52 | ETB 32.00 | `/api/rail/invoices` line split; a decision-pull share <30 % collapses revenue faster than volume loss |
| A4 | Variable cost per release | ETB 1.20 | Load test at 20 releases/s; hosting bill per 100k releases |
| A5 | Monitoring lands at 1.2 / 5.5 / 14.0 M | yes | If Y1 monitoring is zero, contribution is −6.35 M and breakeven is 308,442 — **the plan fails without this line** |
| A6 | Marketplace funded volume Y3 | ETB 3.80 bn | Actual bookings; verify ≤0.4 % stays contractually separate from credit decisions |
| A7 | Notification cost | ETB 0.35 | Carrier quote; if it is 1.5, the standing path costs 2× modelled and opt-out economics tighten |
| A8 | Loss-rate improvement 0.8 pp | — | A/B on the pilot members' own approval books; this is the *whole* sales argument |
| A9 | FX | 119 | It is a reporting convention only; costs and revenue are both ETB |
| A10 | Monthly reporting cadence holds | 45-day limit | `median_data_age_days` in `/api/rail/stats`; >45 days ⇒ refusals spike silently |

---

## 13. What this model says to do next

1. **Sell monitoring before selling scores.** It is the collateral for the ETB 20 servicing price
   and the only line that recurs without new loan origination.
2. **Buy the first 8 members with the free-through window, then let it expire on a date in the
   database.** `member_terms.free_through` already implements this; do not negotiate it away in a
   term sheet.
3. **Instrument A2, A3, A10 as first-class metrics in `/api/rail/stats`** — they already exist or are
   one query away. A rail that cannot report its own refusals cannot defend its consent model.
4. **Keep capital ask at ETB 8.5 M ($71 k) to cash-flow positivity.** The model's own logic —
   near-zero marginal cost, fixed base 9.5 M — means more money does not buy faster compliance or
   faster member conversion; anchor members do.
