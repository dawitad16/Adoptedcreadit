# 1 · How the World Scores Credit — Systems, Architectures and Workflows

**ESKOR research report 1 of 3** · compiled 2026-12-25 · comparative architecture and workflow analysis
Companion reports: [`02-business-and-profit-models.md`](02-business-and-profit-models.md) · [`03-eskor-adoption-plan-ethiopia.md`](03-eskor-adoption-plan-ethiopia.md)

---

## 0. Executive summary

There is no single "best" credit scoring system in the world. There are **six distinct
architectural species**, each optimised for a different constraint, and the countries that
score the most people most profitably have each made **one decisive design choice** that the
others did not:

| # | System | The decisive choice | Result |
|---|---|---|---|
| 1 | **USA** | Separate the *data utility* from the *model IP* — two independent layers, both regulated | FICO ~$2.53B revenue at ~88-91% segment margins without ever storing a consumer record |
| 2 | **China** | Compulsory central-bank register with universal coverage | PBOC Credit Reference Center held **1 billion individuals and 28.3M enterprises by end-2019** |
| 3 | **India** | Mandate that **every lender joins every bureau** and compete on analytics, not data access | TransUnion CIBIL ₹2,246 Cr revenue, ₹716 Cr PAT, ROCE ~94% |
| 4 | **Brazil** | Make the positive registry **opt-out, not opt-in** | Payment histories captured on people "who never asked to be included"; 154M open-finance consents |
| 5 | **Kenya** | Telco-led data with fast, cheap distribution | Digital credit at scale — then a governance collapse that destroyed the market's usefulness |
| 6 | **Ethiopia** | None yet — a public registry limited to banks, not integrated with digital lenders | World Bank depth-of-credit-information rating: "weak or almost non-existent" |

**The verdict, stated up front.** If ESKOR wants the most effective adopted model for the
Ethiopian case, it should not copy any one country. The composite winner is:

> **Brazil's opt-out positive registry** (for coverage) + **India's Account Aggregator consent
> rail** (for legality and thin-file data) + **FICO's per-decision licensing economics** (for
> profit) + **the US dispute/adverse-action governance stack** (for trust) — implemented on
> **Fayda**, which gives Ethiopia an identity-resolution head start that no country in this
> comparison had at its stage of development.

That combination is discussed in §8 and turned into code-level work in report 3.

### Reading this report

Claims sourced from web research carry an inline link; figures are stated with their period
and flagged where single-source. My knowledge cutoff and the research dates differ, so I have
marked the as-of date on every number. Sections 2-4 are the architecture; 5-6 the workflows;
7 the case studies; 8 the synthesis.

---

## 1. The six architectural species

### 1.1 Public credit register (central-bank owned)

**Instances:** Ethiopia PCR (NBE, since 2012), Brazil SCR (Banco Central), China PBOC CRC,
Eurosystem CENTRALE, most French-speaking African states (BCEAO/BEAC systems).

```
lenders ──(mandatory filing)──► [ Central bank register ] ──(query)──► lenders
                                      │
                                      └──► supervisor / financial stability
```

* **Incentive design:** participation is *compulsory and legislated*, not negotiated. Jappelli
  and Pagano (2006), as cited in the [MSE credit-information study on Ethiopia](https://api.preciseethiopia.com/uploads/Access_to_Credit_for_MS_Es_and_Credit_Information_System_in_Ethiopia_324dda4528.pdf),
  note two consequences: coverage is wide because reporting is enforced at intervals, but the
  *content* tends to collapse to total exposure per borrower rather than loan-level behaviour.
* **Strengths:** near-zero data-acquisition cost, complete-ish denominator, no duplication,
  credibility with regulators, works where private capital is scarce.
* **Weaknesses:** no product innovation, stale data, negative-only bias (defaults but not
  good payment behaviour), and the operator has no commercial reason to make lenders' lives
  easier. Ethiopia's is the textbook example: it exists, and the
  [consensus among Ethiopian fintech operators](https://digitalfrontiersinstitute.org/ethiopias-uncollateralised-digital-credit-revolution/)
  is that "the credit bureau operated by the NBE is not yet open for referencing to enable
  digital loans."
* **Design lesson:** a public register solves *coverage* and solves nothing else. It is a
  substrate, not a service.

### 1.2 Private bureau oligopoly + independent score vendor (USA)

```
 4,000+ data furnishers ──► [ Experian | TransUnion | Equifax ]   ← data layer (regulated: FCRA)
                                    │
                          ┌─────────┴──────────┐
                          ▼                    ▼
                    [ FICO Score ]      [ VantageScore ]           ← model layer (IP, unregulated)
                    (independent co.)   (JV *owned by all three*)
                          │                    │
                          └────────┬───────────┘
                                   ▼
                    tri-merge resellers (Xactus etc., ~75%+ of mortgage flow)
                                   ▼
                               lenders
```

The defining feature is the **clean separation between who holds the data and who owns the
model.** FICO's own [FY2025 annual report](https://investors.fico.com/static-files/4dd43bd8-b07f-472c-9e53-5cb224ec9acd)
states it plainly: *"Except for product development using de-personalized data, FICO does not
collect or store the consumer credit data used in the calculation of our scores, and in most
cases, we do not sell our scores directly to lenders or other end-users."* Users pay the bureau
per score; the bureau pays FICO a royalty. Consequences:

* FICO carries **no data-breach liability** for the consumer file (equity value of not owning
  the honeypot — see the 2017 Equifax breach, which cost that company billions and forced a
  consent-decree remediation programme).
* The model vendor's marginal cost per decision is effectively zero; FICO's fiscal-2025
  **capital expenditure was about $8.9M on ~$2B of revenue**
  ([analysis of the 10-K](https://stockresearch-app.azurewebsites.net/analysis/FICO/detailed/business-model)).
* Because no one owns the whole stack, **the score itself becomes the standard**, and standards
  are worth more than databases. 90% of top US lenders use the FICO Score; it is embedded in
  mortgage pricing, investor credit-risk models, capital requirements, agency ratings and
  mortgage-backed-securities pricing.

**The structural flaw, visible in 2025-26:** the two layers are co-dependent and adversarial at
once. The bureaus jointly own VantageScore, the only competitor to FICO
([VantageScore is "an independent joint venture company owned by Equifax, Experian and
TransUnion"](https://www.prnewswire.com/news-releases/vantagescore-adoption-surges-lenders-flock-to-superior-predictive-capabilities-powered-by-trended-alternative-data-302588469.html)).
Once FICO's mortgage pricing rose hard, the bureaus had both the motive and the means to fund a
substitute — see §7.1.

### 1.3 Licensed multi-bureau with mandated membership (India)

Under the [Credit Information Companies (Regulation) Act, 2005](https://biznewsbyjay.substack.com/p/147-why-does-cibil-make-2246-crore),
there are four RBI-registered CICs (TransUnion CIBIL, Experian, Equifax, CRIF High Mark), and
**every commercial bank must be a member of all four and must report its borrowers to each of
them.** This is the single most consequential architectural decision in emerging-market credit
information:

* The state guarantees the *data supply*; competition happens entirely *above* the data, on
  score quality, report latency, fraud tooling and analytics.
* Because files are not perfect mirrors of each other, lenders **stack bureaus** — pulling two
  or three on one application. Bureau stacking is the reason a four-bureau market is not a
  four-way price war; each additional pull is an extra billable event rather than a substitute
  that kills the incumbent's price.
* Consumer protection is written in as a distribution mechanism: each person gets **one free
  full report and score per calendar year from each CIC**, with dispute and correction
  processes mandated by the directions.

### 1.4 Opt-out positive registry (Brazil)

Brazil's `Cadastro Positivo` (Lei 12.414, as amended by Lei 13.874/2019) flips the default. Per
a [practitioner comparison of the bureaus](https://decisimo.com/articles/credit-bureaus-brazil):

> "A *gestor* may add payment data **without the person's consent**, provided it notifies them
> within 30 days and gives them a way to cancel."

Four private gestores (Serasa/Experian, Boa Vista/Equifax 80%, Quod/owned by Banco do Brasil,
Bradesco, Caixa, Itaú, Santander + LexisNexis, SPC Brasil/retail confederation CNDL) plus the
BCB's public SCR run in parallel. Consent is required for *use* and for *detailed history*, not
for *collection*: "a score may be shown without consent, but detailed credit history requires
the person's specific prior authorisation."

This is the answer to the problem every emerging market has — **you cannot score people who
have never borrowed**, and opt-in consent guarantees that the file only ever contains people
who already participated. Brazil solved coverage by legislating the default and protecting
people at the point of *decision* instead of the point of *collection*. It also legislated
prohibited inputs directly into the scoring rules: *"data unrelated to credit risk and data
about social or ethnic origin, health, genetics, sex, beliefs or the exercise of rights"*
(art. 7-A), plus the right to be told the main criteria and to demand review of a fully
automated decision (art. 5 IV/VI), with negative records expunged after 5 years and written
notice when opened (CDC art. 43).

### 1.5 Data-blind consent rail (India Account Aggregator; EU/Brazil open finance)

The most important architecture to emerge in the last five years, and the one ESKOR should study
hardest. An AA is an RBI-licensed NBFC that is a **conduit, not a custodian**:

```
 Borrower ──► AA app: "Bank X, 12 months of statements, for a loan, expires 2026-03-01"
    │ consent artefact (digitally signed JSON, 7 mandatory attributes)
    ▼
   AA ──► FIP (bank/GSTN/insurer) ── validates artefact ──► fetches ──► encrypts to FIU public key
    │                                                                        │
    └──────────── encrypted payload passes through, AA never decrypts ◄──────┘
    ▼
 FIU (lender) decrypts locally ── use bounded by artefact ──► delete or re-consent
```

The [RBI (NBFC-AA) Directions, 28 November 2025](https://veritect.ai/digital-data-ai-law/rbi-account-aggregator-directions-2025)
codify six prohibitions — **no data at rest** (para 14(7)), **no customer credentials**
(14(9)/30(2)), **no third-party service provider** for the AA business itself (14(8)), **no
transactions** (14(3)), **no other business** beyond investing surplus (14(6)), **nothing leaves
without explicit consent** (14(10)) backed by a Citizen's Charter. Paragraph 17 fixes the
consent artefact's seven attributes: customer identity; nature of information requested;
purpose; recipient identity; **a URL notified every time the artefact is used**; creation and
expiry dates plus the AA's identity and signature; and anything else RBI prescribes. Consent is
**revocable at part-granularity** (para 20) and the whole flow must be "loggable, auditable and
verifiable" (para 21). FIPs *digitally sign* the data they release, which kills the tampered-PDF
problem entirely.

Adoption, at the framework's fifth year:
[16-17 operational AAs, ~180 FIPs, ~750 FIUs](https://cdn.finarkein.com/reports/aa-ecosystem/20251009/aa-in-action.pdf);
[2.61 billion accounts enabled, 252.9M users with linked accounts, 285.5M cumulative fulfilled
consents, ₹1.67 lakh crore disbursed across 18.9 million loans in H2 FY25](https://hyperverge.co/blog/account-aggregator-framework-rbi/).
Lending is ~65% of successful consents — credit assessment is the killer use case. NBFCs drove
~60% of AA lending while public sector banks contributed **under 1%**: the rail is adopted first
by the lenders who are starved of data, not by the incumbents who have it.

*Note the honesty of the counter-evidence:* [TransUnion CIBIL's Credit Market Indicator](https://www.dealplexus.com/blog/ai-loan-underwriting-credit-scoring-india)
shows the new-to-credit share of originations **fell** from ~19% (early 2023) to ~16% (March
2025), with NTC consumption loans down ~21% YoY versus only ~2% for seasoned borrowers. Better
rails did not automatically increase inclusion; after the 2023-24 unsecured-credit stress,
lenders pulled back on the least-visible segment. Where alternative data *did* work is a narrow,
identifiable cohort: Gen Z is ~34% of India's credit-eligible population, only ~16% penetrated,
yet **41% of first-time borrowers** in the latest reading.

### 1.6 Embedded "datatech" platform (the destination state)

[Serasa Experian](https://www.embeddedfinanceindex.com/companies/serasa-experian) shows where a
successful bureau ends up: founded 1968 as Brazil's dominant bureau, acquired by Experian 2007,
now running **MOVA (Credit-as-a-Service, 2023)** so non-banks can offer BNPL and
receivables-backed credit, moving money over **Pix**, acquiring the payment institution
**PagueVeloz (2021)** to power a digital wallet, owning its KYC (ClearSale), operating its own
Open Finance participation, and shipping an **AI agent on WhatsApp** (2025) that analyses credit,
recommends instalment sales and initiates Pix payments — plus a ChatGPT app (2026). Consumer
surface: free score checks since 2017, `Limpa Nome` debt negotiation, a credit marketplace.

FICO is converging on the same shape from the opposite direction: **FICO Platform** ARR ~$303M
growing 33%, 150+ customers, "nearly half still early in expanding beyond their initial use
case," alongside a FICO Marketplace. The end state in both cases is *decisioning infrastructure
embedded in the lender's own workflow*, not a report somebody downloads.

---

## 2. Reference architecture, decomposed

Any working system in §1 is seven planes. ESKOR's current coverage of each is assessed here and
the gap closed in report 3.

| Plane | The job | Best-in-class implementation | ESKOR today |
|---|---|---|---|
| **1. Identity & resolution** | Turn many partial records into one entity; never merge two people | Fayda/Aadhaar-anchored deterministic match + probabilistic fallback, with merge/split workflow and audit | FIN is the key (checksum-validated), 12-digit Fayda-native; no multi-source match engine |
| **2. Data capture** | Get lender + alternative feeds in, structured, signed | India FIP-signed payloads; Brazil opt-out collection; CIBIL mandated 4-way membership | `/api/ingest/account`, `/api/ingest/payment` with institution API keys; seeded demo only |
| **3. Storage & custody** | Store with confidentiality, retention, erasure | CIBIL/EQB-class; India AA holds *nothing* | SQLCipher 4 file DB, field-level sealing, Ed25519 audit seals — **strongest plane ESKOR has** |
| **4. Model layer** | Score + explain + monitor stability/predictiveness | FICO 10T trended data; VS4 ML on post-pandemic data; Serasa/Boa Vista 0-1000 | `backend/scoring.py`: 5 weighted factors, deterministic, explainable, protected-attribute-free |
| **5. Decision layer** | Turn score into approve/price/refer with rules | FICO Platform/TRIAD; rules + strategy + champion/challenger | `/api/borrower/offers`, `/api/scoring/whatif`; no rules engine, no strategy versioning |
| **6. Distribution** | Get the answer into the lender's system of record in <300 ms | Resellers/APIs, tri-merge, embedded SDKs, WhatsApp agent | Vercel SPA + REST; no batch, no webhook, no reseller tier |
| **7. Governance** | Dispute, adverse action, purpose limitation, breach, audit | FCRA 30-45 day disputes; India 30-day correction; Brazil art.5 criteria + review | `data_requests` (access/correction/erasure/export), audit chain; **no inquiry ledger, no dispute SLA** |

### The two planes that decide whether the system works

Everything else is engineering. **Plane 1 and plane 7 are what make a bureau trustworthy.**

Identity resolution is the difference between a credit bureau and a database of names. Ethiopia's
accidental gift is that it is building the bureau *after* the national ID. The NBE directed in
December 2025 that **all active bank accounts be harmonised with Fayda between 1 December 2025
and 30 March 2026**, that new accounts open via **VeriFayda 2 eKYC through EthSwitch**, replacing
VeriFayda 1, with **2,000 biometric kits** distributed to banks
([Biometric Update](https://www.biometricupdate.com/202512/ethiopia-banks-harmonize-customer-account-information-with-fayda-digital-id)).
The US bureaus spent decades and untold millions on fuzzy matching on names, addresses and SSNs;
Brazil still reconciles CPF records; India still leaks on Aadhaar. **A bureau whose primary key
is a state-issued, biometrically-bound, bank-harmonised identifier has skipped its hardest
problem** — and ESKOR is already Fayda-native. That is a genuine competitive asset and the
foundation of the recommendation in §8.

Governance is the difference between a bureau that survives and one that gets switched off.
Kenya (§7.5) is the proof: the data plumbing worked, the consumer-protection layer did not, and
the state pulled the plug on the lenders' access — collapsing digital lending from **KSh 4 billion
to KSh 2 billion** and causing Tala, Branch and Okolea to **stop lending to new customers
entirely** ([Tuko, Dec 2021](https://www.tuko.co.ke/business-economy/money/436956-majority-loan-defaulters-spared-crb-blacklist-following-uhurus-order/);
[Newsday, Feb 2021](https://newsday.co.ke/digital-lenersding-apps-suffer-blow-in-listing-default/)).

---

## 3. Workflow comparison — the same job, five ways

### 3.1 Origination (the moment money is decided)

| Step | US mortgage | India AA | Brazil | Ethiopia today | ESKOR today |
|---|---|---|---|---|---|
| Identity | name/SSN fuzzy match | Aadhaar/MIN + AA handle | CPF | manual KYC at branch | **Fayda FIN + photo** |
| Data pull | tri-merge report (3 bureaus) | bureau file **+** AA consent for 6-12 months of statements | SCR query + one or more gestores | PCR (banks only) | own `accounts` rows |
| Score | FICO or VantageScore on the pulled file | CIBIL 300-900 + internal model | Serasa/Boa Vista 0-1000 | none (collateral) | **1-100 live** |
| Decision | automated, 20-min pre-approval common | "a few seconds" once data lands (Lendingkart: ~5,000 features from GST+banking+bureau) | automated | days-weeks | offer indications |
| Adverse action | notice with top factors (§1681m) | bureau criteria + review | art.5 IV/VI right to criteria and review | nothing formal | whatif simulator only |

The Indian flow is the only one where the applicant's **own cash-flow evidence arrives signed by
the bank** rather than uploaded by the applicant. That single property is what removes the
largest fraud class in thin-file lending (fabricated statements) and it should be ESKOR's target
state for `payment_events`.

### 3.2 The dispute loop — where credibility is earned

Universal shape, with hard clocks:

```
consumer disputes ──► bureau logs & acknowledges ──► routes to the furnisher who reported it
        ▲                                                        │
        │                                          furnisher verifies at source
        └──── re-score + notify + corrected file ──◄── accepts / rejects within SLA
```

* **US (FCRA):** 30 days, extendable to 45; block the item if unverified; adverse-action notice
  names the criteria used.
* **India:** bureau must get the furnisher to verify within **30 days**, free annual report,
  complaint-compensation obligations enforced — in **August 2026 the RBI fined all four CICs**
  (CIBIL ₹26.8 lakh, CRIF ₹6.9 lakh, Equifax ₹1.2 lakh) for failing to credit compensation to
  eligible complainants within the prescribed period
  ([source](https://preipo.substack.com/p/experian-india-the-profitable-credit)).
* **Brazil:** written notice when a negative record opens; maximum 5-year retention; prohibited
  inputs enumerated in statute.
* **Kenya:** first CRB clearance certificate free; negative listing floor of KSh 1,000
  ([CBK, April 2020](https://www.centralbank.go.ke/uploads/press_releases/850440997_Press%20Release%20-%20Credit%20Reference%20Bureau%20Regulations%20-%20April%202020.pdf)).

**The pattern worth stealing:** every mature system gives the consumer a *free, periodic,
self-service view* of the file and a *time-bounded, routed-to-source correction path*. Not out of
generosity — because a dispute that surfaces a wrong file is free data-quality assurance supplied
by the population, and because the alternative is regulatory intervention.

### 3.3 Consent

| Property | PDP 1321/2024 (Ethiopia) | India AA para 17 | ESKOR `consents` table |
|---|---|---|---|
| Free, informed, specific, active | **Art. 8** — must not be bundled; controller bears burden of proof | yes | partially (a `scope` string) |
| Purpose recorded | Art. 6 purpose limitation | yes | **no** |
| Recipient identity recorded | implied | yes | **no** |
| Time window / expiry | "kept no longer than necessary" (Art. 6) | yes (start/end dates) | **no** |
| Fetch frequency | — | yes | **no** |
| Data life after fetch | erasure (Art. 28) | yes | **no** |
| Notification on every use | — | **URL notified every time the artefact is used** | **no** |
| Revocable at partial granularity | objection (Art. 29) | **yes** (para 20) | **no** (boolean flip) |
| Signed / machine-verifiable | — | digitally signed JSON | **no** |
| Full audit trail | Arts. 43-44 breach, registration Arts. 33-38 | **yes** (para 21) | audit chain exists |

The `granted INTEGER` boolean in ESKOR's schema is the 1990s version of consent. Report 3 §3.2
specifies the replacement.

### 3.4 Data supply — the give-to-get contract

No bureau in this comparison got data by asking. Each used one of three mechanisms:
**legislation** (India's mandated membership, China's compulsory reporting, Brazil's opt-out),
**reciprocity** (give-to-get: you may pull only if you file — the standard private-bureau
contract everywhere), or **payment** (buying feeds from utilities, telcos, courts). ESKOR has no
supply mechanism at all yet — its `institutions` table with `api_key_hash` is a pipe with nothing
connected. This is the #1 business-model question, not an architecture question, and report 2
addresses it directly.

---

## 4. Score design conventions

| System | Range | Bands | Notes |
|---|---|---|---|
| FICO Score | **300-850** | lender-defined cuts | the US statutory default for decades; Score 10 T approved by FHFA/HUD (April 2023) |
| VantageScore | 300-850 | — | VS4 ML, trended + alternative data; claims **33 million more consumers** scored than traditional scores |
| CIBIL / India | **300-900** | — | the number Indians use as shorthand for their credit history |
| Serasa / Boa Vista | **0-1000** | — | free to view since 2017; higher = lower default risk |
| **ESKOR** | **1-100** | excellent 80-100, good 65-79, fair 50-64, elevated 35-49, high 1-34 | fully explained, five named factors with points and max points |

Three universal conventions ESKOR already respects, and two it does not:

* ✅ **Explainability** — reason codes / factor contributions are mandatory in every mature market
  (US adverse-action notices, Brazil art. 5 IV, PDP Art. 31 review rights). ESKOR's `points` /
  `max_points` per factor is exactly the right primitive.
* ✅ **Protected-attribute exclusion** — Brazil's art. 7-A and ESKOR's own docstring
  ("no ethnicity, religion, health, political opinion, or even gender/age is scored") converge.
* ❌ **Range familiarity.** 1-100 is unusual for *lenders* but excellent for *consumers* —
  it reads like a percentage. The pragmatic answer is dual-emit: keep 1-100 in the borrower app,
  publish 300-900 (or 0-1000) in the institution API so it is comparable to anything a bank's
  existing policy engine already ingests.
* ❌ **Trended data.** FICO 10 T's entire predictive gain comes from scoring the *trajectory* of
  balances over 24-36 months rather than a point-in-time utilisation ratio. VantageScore's ML
  models use the same trended files. ESKOR stores `payment_events` and `score_history`, so the
  raw material exists — but `utilization` (weight 0.15) is computed as a state, not a series.
* ❌ **Stability and reject-infference monitoring.** Mature vendors publish population stability
  index and measure score migration monthly, because a bureau's product is *comparability over
  time*. Nothing in ESKOR does this.

---

## 5. What made the effective systems effective

Ten drivers, each with its evidence. These are the causal claims this report is actually making.

1. **Mandated or defaulted data supply beats negotiated supply.** India's four-bureau mandate and
   Brazil's opt-out produced coverage; Ethiopia's voluntary, bank-only PCR produced a World Bank
   rating of "weak or almost non-existent."
2. **Layer separation creates standards, and standards are the profitable asset.** FICO earns
   88-91% margins on an algorithm while owning no data.
3. **Compulsory two-way membership converts a data moat into a commodity and forces innovation
   upward.** In India the bureaus "compete not on access to data — everyone gets the same filings
   — but on what they do with it."
4. **Government adoption is the fastest route to de facto standardisation.** FHFA's July 2025
   approval of VantageScore 4.0 for Fannie/Freddie files instantly changed the mortgage-score
   market; the same lever in reverse (FHFA criticising bureau pricing in Sept 2026) dropped all
   four companies' stocks in a session.
5. **Positive data is what makes an inclusive score possible.** A negative-only register can only
   exclude; Brazil's and India's positive registries plus VantageScore's rental/utility/telecom
   inputs are how you score someone who has never had a loan.
6. **Consumer self-service is a trust engine, not a cost centre.** Free annual reports (India),
   free score views (Brazil since 2017), free first clearance certificates (Kenya) — each
   increased file accuracy and reduced disputes.
7. **Thin-file capability is a measurable product, not a marketing claim.** VantageScore says
   33M more consumers scored; ESKOR's separate "Thin file" band is the right idea but is not yet
   instrumented as an inclusion metric.
8. **Latency is adoption.** Lendingkart's "few seconds" and Ethiopia's Michu "10 minutes for a
   first-time applicant, under a minute for a repeat"
   ([Digital Frontiers Institute](https://digitalfrontiersinstitute.org/ethiopias-uncollateralised-digital-credit-revolution/))
   are the reason digital lenders grow. A bureau that answers in days is a bureau that gets bypassed.
9. **Trust degrades fast when extraction exceeds value.** FICO's mortgage score price went from
   ~$4.95 royalty to ~$10 per score with bureaus reselling ~2x, at a claimed "CAGR of over 100%
   per year over the last four years" ([Equifax Q3 2025 call](https://stockanalysis.com/stocks/efx/transcripts/365443-q3-2025/)),
   and within months lost its mandatory position. Ant's 30-40% take of loan interest invited the
   licence regime that ended Zhima Credit.
10. **Regulatory capacity determines which model is available to you.** A public register needs
    a capable central bank; a private bureau needs an enforceable licence regime. Ethiopia today
    has a data-protection law with **no implementing directives and no registration channel** —
    which is simultaneously ESKOR's biggest compliance risk and its widest design freedom
    (report 3 §2).

---

## 6. Anti-patterns observed

| Anti-pattern | Where | Cost |
|---|---|---|
| Listing as punishment, before consumer protection exists | Kenya 2019-21 | 4.6M negatively listed accounts; presidential freeze; lending halved; new-customer acquisition stopped |
| Positive-data default set to opt-in | pre-2019 Brazil, most of Africa | structurally excludes the people you most want to score |
| Vendor owns data *and* model *and* origination | Ant/Zhima | forced restructure; private national-scoring pilot cancelled by PBOC over "conflicts of interest" |
| Negative-only register | Ethiopia PCR, many PCRs | cannot price good borrowers, so collateral demand persists |
| Score repriced faster than value delivered | FICO 2022-26 | regulatory attack, bi-merge threat, VantageScore free tier |
| Unregulated furnishers feeding the register | Kenya unlicensed DCPs | CBK withdrew 337 lenders' submission rights in Oct 2020 |
| Public-sector incumbents don't use the new rail | India AA | PSBs <1% of AA lending; the rail's value stayed in the fintech/NBFC segment |

---

## 7. Case studies

### 7.1 FICO — the model-as-IP business, and how a monopoly actually ends

FICO's fiscal 2026 (ended 30 September 2026) segment figures
([10-K summary](https://app.edgar.tools/companies/FICO/disclosures/segments)): **Scores
$1,652.2M, Software $882.7M, total $2,534.9M.** Fiscal 2025: Scores $1,168.6M with segment
operating income $1,026.2M (**88% margin**) versus Software $822.3M with $247.7M (**30% margin**).
B2B was ~81% of Scores; three bureaus were collectively associated with **51% of total FY2025
revenue**.

*Why it works:* royalty-per-decision on someone else's infrastructure, no data custody, no credit
risk, no collection department, capex ~0.5% of revenue.

*How it cracked:* in October 2025 FICO launched the **Mortgage Direct License Program** to let
tri-merge resellers calculate and distribute scores directly, cutting the bureau mark-up —
announcing up to 50% savings, with a multi-year agreement with Xactus
([shareholder letter](https://stockholderletter.com/fico/)). The bureaus answered with the weapon
they already owned: **price**. TransUnion at $4 per VantageScore 4.0 versus FICO at $10;
[Experian free indefinitely with pledged prices ≥50% below FICO; Equifax $4.50 held through 2027
and free to FICO customers through 2026](https://www.housingwire.com/articles/fhfa-pulte-credit-bureaus-pricing/).
Equifax quantified the switch as **$4.50 per score of incremental profit → >$100M/yr now, up to
$200M** as the market recovers. Then FHFA ordered Fannie and Freddie to approve **all** lenders to
use VantageScore, and floated bi-merge, which could remove ~a third of mortgage inquiries. Result:
VS4 share reached ~25% at United Wholesale Mortgage and ~34% at Rocket before the gate opened,
and FICO's stock fell on the day.

**Transferable lesson:** a scoring standard's pricing power is a function of *mandated
adoption*, not of accuracy. ESKOR's 1-100 score has no protected position; if it becomes the
national reference, expect a bureau, a bank consortium or the NBE to try to commoditise it.
Plan the defence now — the defence is being the cheapest, fastest and most auditable option,
and (per report 3) keeping consumer trust as a public asset.

### 7.2 VantageScore — the competitor consortium

Founded 2006 by the three bureaus jointly, to loosen FICO's grip. Design advantages that produced
its 2025 breakout: **machine-learning models trained on trended and post-pandemic data**, plus
rental/utility/telecom alternative data — 42 billion scores used in 2024, up 55%, **3,700+
institutions including 9 of the top 10 US banks**, "up to 15% more predictive than FICO Classic",
and 33 million more consumers assessed. It carries **no royalty**, so every score sold is 100%
bureau revenue — which is the real reason the bureaus push it.

**Transferable lesson:** consortium-owned neutral infrastructure is the natural response to an
incumbent scorer with pricing power, and the fastest way to get it adopted is to give it away at
or below cost. In a market as small as Ethiopia's, expect one neutral utility, not competing
bureaus — which argues for getting the governance of that utility right *before* it is valuable.

### 7.3 India — the two-layer rail that a lower-income country can actually copy

CIBIL is the data layer: 600M individuals and 32M businesses, "more than 2.5 billion credit
records," 7,000+ members, FY26 revenue ₹2,246 Cr with ₹716 Cr PAT (~31% net margin, EBITDA margin
~46%) ([Fortune India](https://www.fortuneindia.com/companies/transunion-cibil-ltd);
[Altius](https://altiusinvestech.com/company/transunion-unlisted)). ROCE ~94%. Membership fees are
statistically irrelevant (caps of ₹10,000 one-time and ₹5,000 annual): the business is **queries**.

The AA is the consent layer, bolted on *after* the bureau existed, and it did what the bureau
structurally could not — bring in cash-flow data for new-to-credit applicants. Read together,
India is the only large market with **both** a mandatory bureau network and a data-blind consent
rail, both under one regulator, and it is the closest institutional analogue to what Ethiopia
could build on Fayda + EthSwitch + telebirr.

### 7.4 China — coverage by fiat, and the death of private scoring

By end-2019 the PBOC's system held **1 billion individuals and 28.3 million enterprises**
([Caixin](https://www.caixinglobal.com/2020-12-07/central-bank-mulls-issuing-a-second-personal-credit-reporting-license-101636724.html)).
The PBOC **refused** the 2017 applications from eight private pilots including Ant's Zhima and
Tencent, then cancelled the private national-scoring scheme because a central-bank official cited
firms' **unwillingness to share information, conflicts of interest, and poor understanding of
credit scoring methodology** ([Benzinga/WSJ](https://www.benzinga.com/news/21/06/21689997/jack-mas-ant-in-discussion-to-share-data-with-state-firms-wsj)).
Baihang got a three-year licence in 2018 with 8% stakes for the tech giants — who would not feed
it; Pudao followed (RMB 1bn capital, state-led, chaired by a deputy director-general of the CRC).
Meanwhile Ant's economics were staggering and structurally fragile: **30-40% of loan interest as
"technology service fees"**, ¥29bn of fees = 40% of revenue in H1 2020, a ¥1.7 trillion consumer
lending balance = **21% of all short-term consumer loans** in China, and Alipay data on 1B+
people and 80M merchants ([Reuters](https://www.reuters.com/breakingviews/china-creates-a-bigger-consumer-credit-mess-2021-01-28/)).

**Transferable lesson:** when a scorer also originates and holds the data, a sovereign will
eventually take the scoring function. Neutrality is not ethics, it is self-preservation. ESKOR
must decide *now*, in writing, that it never lends — otherwise every bank it recruits is also a
competitor it is spying on, and no bank will file its book into that.

### 7.5 Kenya — the cautionary tale, in detail, because Ethiopia will meet the same politics

Kenya's credit information sharing system has been operational since 2010 and was re-based by the
**Credit Reference Bureau Regulations, 2020** (Gazette Notice No. 55, 8 April 2020), which replaced
the 2013 regulations, expanded sources, and added consumer protections: a **KSh 1,000 floor** for
negative listing, **free first clearance certificates**, and **SACCOs (SASRA-regulated) admitted
as subscribers** ([CBK press release](https://www.centralbank.go.ke/uploads/press_releases/850440997_Press%20Release%20-%20Credit%20Reference%20Bureau%20Regulations%20-%20April%202020.pdf)).

Then it went wrong, fast. Negatively listed accounts rose from **3.2M (2020) to 4.6M**; the
October 2020 withdrawal of submission rights from **337 unregulated digital lenders** cut their
book from KSh 4bn to KSh 2bn; **90% of those blacklisted in February 2021 were digital borrowers**;
Tala, Branch and Okolea announced they would **stop lending to new customers** because they could
no longer see anyone. On 20 October 2021 the President announced a 12-month moratorium on negative
listing below **KSh 5 million** (Legal Notice No. 225), meaning 99% of the 4.6M listings would not
appear in credit reports until September 2022
([Tuko](https://www.tuko.co.ke/business-economy/money/436956-majority-loan-defaulters-spared-crb-blacklist-following-uhurus-order/)).

The underlying data explains why: **50.9% of mobile-banking borrowers and 46.3% of digital-app
borrowers self-reported default**, versus 22.1% for banks and 16.0% for SACCOs; the average APR
across four unregulated digital lenders was **280.5%**; 40.6% of app-loan borrowers complained of
negative listing, 33.6% of coercive recovery via friends and family
([KIPPRA](https://kippra.or.ke/regulation-of-digital-credit-providers-in-kenya-policy-issues-and-options/)).
The response was licensing: CBK (Amendment) Act 2021 (effective 23 December 2021) with DCP
Regulations 2022, DCPs designated data controllers requiring a Data Commissioner certificate, and
mandated reporting of **positive as well as negative** information
([Kenya Law / KN](https://kn.co.ke/the-central-bank-of-kenya-amendment-act-2021/)).

**Four transferable lessons.** (1) A listing regime that punishes without explaining produces a
political backlash that destroys the data's usefulness — build the dispute and notification
layer *before* scale. (2) Excluding digital lenders from the register did not reduce risk, it
reduced *information*, and every lender got worse. (3) Small-ticket thresholds matter: a
KSh 1,000 floor and (in Ethiopia's currency) the NBE's existing fee waiver below **100,000 ETB**
both point to tiered listing rules. (4) Inclusion of SACCOs as *subscribers*, not just banks,
was Kenya's most consequential expansion and it maps directly onto Ethiopia's SACCO and MFI
sector.

### 7.6 Ethiopia — the starting line, and why it is better than it looks

The [MSE/UNDP-style policy review](https://api.preciseethiopia.com/uploads/Access_to_Credit_for_MS_Es_and_Credit_Information_System_in_Ethiopia_324dda4528.pdf)
is blunt: one bureau (the PCR under NBE), scope and depth too limited, so institutions "have no
choice but to adhere to the collateral-based credit system." Its recommendations are exactly the
two moves Brazil and India made — **enrich** (collect positive *and* negative information) and
**increase outreach** (expand sources to MFIs, SACCOs, lease companies, digital creditors,
utilities, revenue/tax authority, insurance, court records; expand users beyond banks).

Against that static picture, 2024-2026 moved fast. Uncollateralised digital MSME lending passed
**ETB 50 billion (~$421M) in two and a half years** across Michu (Cooperative Bank of Oromia ×
Kifiya), Efoyta (Wegagen), Abol (Bunna), Lewedaje (Amhara), Malefiya (Enat), Ansar (ZamZam,
Shariah-compliant) and telebirr's Mela/Sanduk (Huawei rails, telecom usage plus wallet history,
1-10% facilitation fee). Scoring runs in seconds; first-time approval ~10 minutes, repeat under a
minute. The NBE waived fees on sub-100,000-ETB tickets and made reporting digital loans to the
CRB **mandatory** — while the bureau "is not yet open for referencing to enable digital loans."

**The gap, stated as an opportunity:** every one of those platforms is scoring borrowers on its
own private data, in parallel, with no shared denominator. Someone who builds a bad repayment
record at Michu walks into Efoyta clean. This is precisely the market failure a bureau exists to
fix, and it is why a Fayda-native, consent-legible, lender-neutral layer has a real job to do in
Ethiopia rather than being a clone of an already-solved problem.

---

## 8. Synthesis: what the best systems would combine

Ranked by how much of the outcome they explain, with the Ethiopian hook for each:

| Priority | Adopt from | Mechanism | Why it is the binding constraint in Ethiopia |
|---|---|---|---|
| **1** | **Brazil** | **Opt-out positive registry** for participating lenders, with notice within 30 days, a right to cancel, 5-year cap on negative records, and statutorily prohibited inputs | Coverage is the whole game; opt-in guarantees a file populated only by people who already have credit |
| **2** | **India AA** | **Data-blind consent rail with a signed, machine-readable artefact**, revocable at part granularity, notified on every use, FIP-signed payloads | PDP Art. 8/9 makes bundling and biometric capture unlawful without written purpose-specific consent — this design is the compliant *and* the commercial path |
| **3** | **FICO + India CICRA** | **Per-decision licensing economics**, mandated reciprocal membership (give-to-get), competition above the data | ESKOR needs revenue that scales with Ethiopia's loan volume without taking credit risk or funding a loan book |
| **4** | **USA** | **Dispute SLA, adverse-action notices naming main criteria, inquiry ledger, "who saw my file"** | PDP Art. 31 grants the right to human review of automated decisions; ESKOR has no workflow for it |
| **5** | **Kenya (inverted)** | Consumer protections **before** punitive listing; small-ticket thresholds; SACCOs/MFIs as full subscribers | The fastest way to lose the NBE and the borrowers; the Ethiopian analogue of KSh 1,000 is obvious given the 100k ETB waiver |
| **6** | **Serasa** | Graduate from reports to **embedded credit-as-a-service** — SDK/WhatsApp/agent surface, marketplace, debt negotiation | Ethiopia's distribution is mobile-first and super-app-shaped, not branch-shaped |
| **7** | **Fayda (Ethiopia's own)** | Anchor identity on FIN; make ESKOR a **VeriFayda 2 consumer**, not a competitor | Every bureau in this comparison retrofitted identity; Ethiopia gets it natively — do not waste it |

**What to explicitly *not* combine:** China's state-led licensing model (no capacity equivalent
to the PBOC's data apparatus), the US tri-merge cost stack (Ethiopia cannot support three
parallel data custodians), and Ant's originate-and-score vertical integration (see §7.4).

---

## Sources

FICO: [FY2025 annual report](https://investors.fico.com/static-files/4dd43bd8-b07f-472c-9e53-5cb224ec9acd) ·
[10-K (SEC)](https://www.sec.gov/Archives/edgar/data/814547/000119312526024429/d35169dars.pdf) ·
[segment history](https://app.edgar.tools/companies/FICO/disclosures/segments) ·
[business-model analysis](https://stockresearch-app.azurewebsites.net/analysis/FICO/detailed/business-model) ·
[shareholder letter archive](https://stockholderletter.com/fico/) ·
[akta.pro profile](https://akta.pro/company-profiles/00005e4/fico)

Bureaus and VantageScore: [VantageScore PR, Oct 2025](https://www.prnewswire.com/news-releases/vantagescore-adoption-surges-lenders-flock-to-superior-predictive-capabilities-powered-by-trended-alternative-data-302588469.html) ·
[HousingWire on bureau pricing, Jan 2026](https://www.housingwire.com/articles/fhfa-pulte-credit-bureaus-pricing/) ·
[Equifax Q3 2025 transcript](https://stockanalysis.com/stocks/efx/transcripts/365443-q3-2025/) ·
[FT-derived analysis of the DLP](https://www.creditandcollectionnews.com/why-a-us-credit-score-overhaul-actually-helps-experian/) ·
[FICO/bi-merge analysis](https://www.wealthhubtrading.com/articles/fico-crashes-as-trump-housing-chief-pulte-cracks-mortgage-score-monopoly)

India: [Finarkein/Sahamati "AA in Action"](https://cdn.finarkein.com/reports/aa-ecosystem/20251009/aa-in-action.pdf) ·
[Hyperverge AA guide](https://hyperverge.co/blog/account-aggregator-framework-rbi/) ·
[Veritect on the RBI NBFC-AA Directions 2025](https://veritect.ai/digital-data-ai-law/rbi-account-aggregator-directions-2025) ·
[Economic Times on FY25 lending](https://economictimes.indiatimes.com/tech/technology/account-aggregator-ecosystem-facilitates-loans-worth-rs-1-6-lakh-crore-in-fy25/articleshow/123001104.cms) ·
[Dealplexus on AI underwriting and CIBIL CMI](https://www.dealplexus.com/blog/ai-loan-underwriting-credit-scoring-india) ·
[Fortune India CIBIL](https://www.fortuneindia.com/companies/transunion-cibil-ltd) ·
[Altius CIBIL financials](https://altiusinvestech.com/company/transunion-unlisted) ·
[BizNews #147 on CIC economics](https://biznewsbyjay.substack.com/p/147-why-does-cibil-make-2246-crore) ·
[productgrowth CIBIL access paths](https://productgrowth.in/tools/kyc-identity/cibil/) ·
[Experian India analysis](https://preipo.substack.com/p/experian-india-the-profitable-credit)

Brazil: [Decisimo bureau comparison](https://decisimo.com/articles/credit-bureaus-brazil) ·
[ANBC on credit rating](https://anbc.org.br/en/credit-rating-in-brazil/) ·
[Embedded Finance Index: Serasa Experian](https://www.embeddedfinanceindex.com/companies/serasa-experian) ·
[Embedded Finance Index: Serasa](https://www.embeddedfinanceindex.com/companies/serasa) ·
[JurisWay on free scores, 2017](https://www.jurisway.org.br/en/article.asp?id_dh=19131)

China: [Reuters on mandated data sharing](https://www.reuters.com/article/uk-china-big-tech-data-exclusive-idUKKBN29G0MN/) ·
[Reuters Breakingviews](https://www.reuters.com/breakingviews/china-creates-a-bigger-consumer-credit-mess-2021-01-28/) ·
[Caixin on Pudao/licences](https://www.caixinglobal.com/2020-12-07/central-bank-mulls-issuing-a-second-personal-credit-reporting-license-101636724.html) ·
[Benzinga/WSJ on Zhima](https://www.benzinga.com/news/21/06/21689997/jack-mas-ant-in-discussion-to-share-data-with-state-firms-wsj)

Kenya: [CBK CRB Regulations press release, Apr 2020](https://www.centralbank.go.ke/uploads/press_releases/850440997_Press%20Release%20-%20Credit%20Reference%20Bureau%20Regulations%20-%20April%202020.pdf) ·
[KIPPRA policy options](https://kippra.or.ke/regulation-of-digital-credit-providers-in-kenya-policy-issues-and-options/) ·
[Tuko on the listing freeze](https://www.tuko.co.ke/business-economy/money/436956-majority-loan-defaulters-spared-crb-blacklist-following-uhurus-order/) ·
[Newsday on the DCP cut-off](https://newsday.co.ke/digital-lenersding-apps-suffer-blow-in-listing-default/) ·
[KN on CBK Amendment Act 2021](https://kn.co.ke/the-central-bank-of-kenya-amendment-act-2021/)

Ethiopia: [Access to Credit for MSEs and the Credit Information System (policy paper)](https://api.preciseethiopia.com/uploads/Access_to_Credit_for_MS_Es_and_Credit_Information_System_in_Ethiopia_324dda4528.pdf) ·
[Digital Frontiers Institute, uncollateralised digital credit](https://digitalfrontiersinstitute.org/ethiopias-uncollateralised-digital-credit-revolution/) ·
[K-flip on digital credit](https://kflip.info/2022-12-21/uncollateralized-digital-credit-in-ethiopia/) ·
[Biometric Update on Fayda harmonisation](https://www.biometricupdate.com/202512/ethiopia-banks-harmonize-customer-account-information-with-fayda-digital-id) ·
[PDP Proclamation 1321/2024 full text](https://www.metaappz.com/References/ethiopian_laws/federal/pr_1321_2024/en/txt) ·
[Kiya & Associates legal update](https://kiyalaw.com/insights/data-protection-proclamation-1321-2024-legal-update/) ·
[Law Lab Africa on the enforcement gap](https://www.lawlab.africa/analysis/ethiopia-enforcement-gap.html) ·
[Haymanot & Advocates on SBB/94/2025 localisation](https://www.haymanotbelay.com/banking-on-data-regulatory-expectations-for-data-storage-protection-and-localization-in-ethiopias-financial-sector/)

*Confidence note: figures are reported as published by their sources and were not independently
audited. Indian and Brazilian regulatory citations are as described by secondary legal-analysis
sources; before ESKOR relies on any of them contractually, the primary text (Negarit Gazette,
RBI master directions, Lei 12.414) should be read directly. Section 5 claims about *causation*
are my analysis, not the sources'.*
