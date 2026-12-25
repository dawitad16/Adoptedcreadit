# 2 · Business Models and Profit Economics of Credit Scoring — Worldwide

**ESKOR research report 2 of 3** · compiled 2026-12-25
Companion reports: [`01-global-credit-scoring-architecture.md`](01-global-credit-scoring-architecture.md) · [`03-eskor-adoption-plan-ethiopia.md`](03-eskor-adoption-plan-ethiopia.md)

> Report 1 asked *how systems are built*. This one asks *who pays, how much, and why those
> margins are what they are* — and finishes with a worked financial model for ESKOR in Ethiopia.
> Architecture that cannot fund itself becomes a government project; a business model without
> architecture becomes a consultancy.

---

## 0. The one-page answer

Credit information has **four** genuinely different profit models, and their economics differ by
a factor of three in margin and by a factor of fifty in capital intensity:

| Model | Exemplar | Gross/segment margin | Capital needed | Who bears the risk |
|---|---|---|---|---|
| **A. Model licensing / royalty per decision** | FICO Scores | **88-91%** segment operating margin | trivial (~$8.9M capex on ~$2B revenue) | nobody — someone else runs the algorithm |
| **B. Data utility — per-inquiry access** | CIBIL, Equifax, Experian, TransUnion, Serasa | 30-50% EBITDA; ~21-32% net | heavy (collection, matching, security, compliance) | data quality, breach, price regulation |
| **C. Origination tax — take a cut of the interest** | Ant Group / Zhima, Chinese platforms, BNPL rails | 40-70% gross on the take | balance-sheet dependent | credit risk, funding cost, **regulatory extinction** |
| **D. Decisioning platform / SaaS** | FICO Platform, Serasa MOVA | ~30% segment operating margin, ratable | high R&D, long sales cycles | product relevance, churn |

The **margin ladder is the whole strategy conversation**:

```
  90% ┤  A  FICO Scores ................ royalty on other people's data, zero custody
      │
  50% ┤  B  CIBIL (EBITDA ~46%, ROCE ~94%) ... mandated supply, monetised queries
      │     FICO Software/Platform ~30%
  30% ┤  D  SaaS with implementation services
      │
   0% ┤  ----  professional services / bespoke consulting (the trap)
      │
  −ve ┤  C  lending itself: highest revenue, lowest quality, infinite tail risk
      └────────────────────────────────────────────────────────────────────────
```

**The two most transferable conclusions for ESKOR:**

1. **The most valuable position is B, wrapped in A.** Own the *decision* (the score and its
   reason codes) and rent the data. CIBIL's FY26 — ₹2,246 Cr revenue, ₹716 Cr PAT, net worth
   ₹1,903 Cr, ROCE ~94% — is a *data* business earning utility margins only because the regulator
   mandated its input supply. FICO earns more per rupee of effort than CIBIL does, on a fraction
   of the balance sheet, because it never promised anyone a database.
2. **Do not lend.** Model C looks the most profitable until the state objects. Ant's
   "technology service fees" of **30-40% of loan interest** — ¥29bn, 40% of revenue, H1 2020 —
   is exactly the rent that triggered the licence regime, the cancelled $37bn IPO and Zhima
   Credit's demotion to an Alipay loyalty programme
   ([Reuters](https://www.reuters.com/breakingviews/china-creates-a-bigger-consumer-credit-mess-2021-01-28/),
   [Benzinga/WSJ](https://www.benzinga.com/news/21/06/21689997/jack-mas-ant-in-discussion-to-share-data-with-state-firms-wsj)).

---

## 1. Model A dissected — FICO's royalty-per-decision machine

### 1.1 The numbers

| Metric | FY2024 | FY2025 | FY2026 |
|---|---|---|---|
| Total revenue | $1,717.5M | **$1,990.9M** (+16%) | **$2,534.9M** |
| Scores segment | $919.7M | **$1,168.6M** (+27%) | **$1,652.2M** |
| Software segment | — | $822.3M (+3%) | $882.7M |
| Scores segment operating income | — | **$1,026.2M (88%)** | — |
| Software segment operating income | — | $247.7M (30%) | — |
| GAAP net income | — | $652M | — |
| Free cash flow | — | **$739M** (+22%) | — |

Sources: [FY2025 annual report](https://investors.fico.com/static-files/4dd43bd8-b07f-472c-9e53-5cb224ec9acd),
[10-K segment tables](https://app.edgar.tools/companies/FICO/disclosures/segments),
[Q4 FY25 results](https://www.morningstar.com/news/business-wire/20251105970564/fico-announces-earnings-of-6-42-per-share-for-fourth-quarter-fiscal-2025).
Within Scores, **B2B was $948.6M (81%)** and B2C $220.0M (19%) in FY2025; mortgage originations
accounted for 51% of B2B revenue and 42% of total Scores revenue in Q1 FY2026.

### 1.2 Why the margin is 88%

* **The customer pays per unit consumed**, at a price the seller sets: a **$4.95 royalty per
  mortgage score** rising toward **$10** in 2026, with bureaus reselling at roughly twice that
  ([FT-derived analysis](https://www.creditandcollectionnews.com/why-a-us-credit-score-overhaul-actually-helps-experian/),
  [Equifax Q3 2025 call](https://stockanalysis.com/stocks/efx/transcripts/365443-q3-2025/)).
* **The cost of the next unit is ~$0.** The bureaus run the model on their infrastructure.
* **Volume is tied to the credit cycle, not to FICO's headcount.** 3,811 employees, $2B revenue.
* **Distribution is outsourced** to the three bureaus — which is also its concentration risk:
  they were "collectively associated with 51% of total FY2025 revenue."
* **A regulated mandate converts usage into necessity.** "Used by 90% of top US lenders"; embedded
  in mortgage pricing, agency ratings and MBS pricing.

### 1.3 The two moves FICO made in 2025-26, and what they teach

1. **Direct License Program (1 Oct 2025):** sell downward through tri-merge resellers so lenders
   can save up to 50% — i.e. **disintermediate your own distributors** before they disintermediate
   you. Xactus signed a multi-year direct licence; FICO was engaged with resellers covering ~80%
   of mortgage volume.
2. **Product-tiered pricing:** Score 10 T at **$0.99 per score plus a $65 funding fee**
   ([akta.pro](https://akta.pro/company-profiles/00005e4/fico)) — a radically lower per-unit price
   monetised through *volume tied to loan funding*, converting a licence fee into a transaction fee.

**Lesson:** when your margin depends on a mandate, your strategy is (a) widen the mandate to more
decisioning use cases, and (b) never let the channel's spread exceed your own. FICO did both late.

---

## 2. Model B dissected — the bureau query business

### 2.1 India: the cleanest emerging-market analogue

| | |
|---|---|
| Records | **600M individuals, 32M businesses**, >2.5bn credit records |
| Members | **7,000+** — every bank, NBFC, HFC is *required* to join all four CICs |
| FY26 revenue from operations | **₹2,246.2 Cr** (total income ₹2,302.5 Cr) |
| FY26 PAT / margin | **₹716.4 Cr**, ~31% net; Q1 FY27 EBITDA margin **46.5%** |
| Net worth | ₹1,903 Cr |
| ROCE | **93.9%** (2023) |
| Statutory membership fees | one-time ≤ ₹10,000; annual ≤ ₹5,000 |
| Consumer entitlement | **1 free report + score per calendar year**, per CIC |
| Aggregator mark-up on a pull | ₹2-15 above the bureau's own rate |

Sources: [Fortune India](https://www.fortuneindia.com/companies/transunion-cibil-ltd),
[Altius](https://altiusinvestech.com/company/transunion-unlisted),
[BizNews #147](https://biznewsbyjay.substack.com/p/147-why-does-cibil-make-2246-crore),
[productgrowth](https://productgrowth.in/tools/kyc-identity/cibil/).

The structural insight, in the source's own words: *"A CIC does not take credit risk, does not
fund a loan, and does not chase a default. It sells access to a file that other people have been
told to keep updating."* And: *"Those [fee] caps are almost beside the point. The real revenue is
in the queries, the score products, the portfolio tools and the monitoring services."*

Market size context: Indian industry assets under management **₹130 lakh crore (Dec 2025, +17%
YoY)**, with **₹20 lakh crore of new loans sourced in Q3 FY26 alone (+36%)** — each one generating
at least one bureau enquiry. That is the volume lever.

### 2.2 USA: scale, and the concentration risk of a per-pull model

* Equifax Q3 2025 revenue **$1.54B (+7%)**; mortgage is ~21% of Equifax revenue and ~11% of total
  when combining reports and solutions; TransUnion mortgage ~13% of total; **Experian mortgage only
  ~4%**, and just ~3-4% of Experian's revenue came from US mortgages
  ([sources](https://www.wealthhubtrading.com/articles/fico-crashes-as-trump-housing-chief-pulte-cracks-mortgage-score-monopoly)).
  **Diversification across use cases is what made Experian the most defensible of the three** when
  the mortgage-score floor moved.
* Lenders complained of **40-50% average increases in credit reporting costs for 2026**, with
  "dramatic" rises on the GSE-mandated tri-merge product (MBA letter to FHFA, Dec 2025)
  ([HousingWire](https://www.housingwire.com/articles/fhfa-pulte-credit-bureaus-pricing/)).
* **Bi-merge is the existential threat to a per-pull model:** two bureaus instead of three could
  remove up to a third of mortgage inquiries. Independent of merit — a pure routing decision by
  resellers who control 75%+ of the market.

**Lesson for a small market:** revenue per *inquiry* makes you hostage to inquiry count. Ethiopia
cannot support three bureaus and cannot survive a bi-merge-style reduction in pulls. The
protection is **breadth of use cases** (origination, account management, collections, insurance,
KYC, employment, landlord screening, SME) so that volume growth comes from new decisions, not
only new loans.

### 2.3 Brazil: the coverage-first version of the same model

Four private gestores plus the BCB's public SCR, with **opt-out** collection and 5-year limits on
negative records ([Decisimo](https://decisimo.com/articles/credit-bureaus-brazil)). Ownership
reveals the political economy: Serasa→Experian; Boa Vista→Equifax 80% + a trade association;
**Quod→the five largest banks** with LexisNexis; **SPC Brasil→the retailers' confederation**.
In Brazil the banks and retailers *own* the registers, which is how they got data sharing agreed
and how consumer-facing distribution (free score, debt negotiation, marketplace) got built.

---

## 3. Model C dissected — the origination tax, and why it dies

Ant Group's disclosed economics before the freeze: **30-40% of loan interest** taken as
"technology service fees"; ¥29bn of such fees = **40% of revenue** in H1 2020; a ¥1.7 trillion
consumer lending book = **21% of all short-term consumer loans** issued by Chinese deposit-takers;
WeBank's WeLend had made **460M+ drawdowns worth ¥3.7 trillion** by end-2019; JD's Baitiao/Jintiao
took **¥4.4bn in fees in H1 2020** alone.

The failure was not the model's profitability — it was that a *private* party capturing that share
of the credit spread, while also owning the data, the scoring and the distribution, was
politically untenable. A senior regulator's stated objection is the key quote: smaller banks "have
heavily relied on Ant's data to underwrite loans and manage risks. **When defaults happen, they
have to shoulder most of the losses**" ([Reuters](https://www.reuters.com/article/uk-china-big-tech-data-exclusive-idUKKBN29G0MN/)).
Risk sat with the licensed balance sheet; rent sat with the unlicensed platform. Regulators exist
to fix that asymmetry.

Kenya's version of the same problem, with a different instrument: unregulated digital lenders
charging a **280.5% average APR**, 46-51% self-reported default, coercive collection through
borrowers' social networks — and the response was to **cut 337 lenders off from the credit
bureau**, which halved their lending and stopped new-customer acquisition
([KIPPRA](https://kippra.or.ke/regulation-of-digital-credit-providers-in-kenya-policy-issues-and-options/)).

**Lesson for ESKOR:** the sustainable take-rate in a supervised credit market is **the price of
information, not a share of interest.** Charge per decision, charge for monitoring, and stay out
of the spread.

---

## 4. Revenue-line catalogue

Twelve lines actually used in the market, with the ESKOR fit scored 1-5 (5 = best near-term fit).

| # | Revenue line | Who does it | Margin | Prerequisite | ESKOR fit |
|---|---|---|---|---|---|
| 1 | **Per-inquiry report pull** | every bureau | 50-70% | data supply | **5** — direct analogue of `/api/institution/borrower/{id}` |
| 2 | **Per-score royalty** | FICO via bureaus | 88-91% | a mandated/standard score | **4** — needs a national reference position first |
| 3 | **Membership / subscription tiers** | CIBIL (capped), all bureaus | 80%+ | none | **5** — immediate; `institutions.api_key_hash` implies membership |
| 4 | **Portfolio monitoring & batch scoring** | all bureaus, FICO TRIAD | 60-75%, recurring | bulk pipeline | **5** — highest-retention product; ESKOR has none yet |
| 5 | **Fraud/identity & KYC checks** | Equifax verification, ClearSale, VeriFayda | 50-70% | identity rails | **4** — Fayda/VeriFayda 2 adjacency |
| 6 | **Score + report sale to consumers (B2C)** | myFICO, Serasa, CIBIL | 60%+ | app + payments | **3** — telebirr checkout makes this newly viable in Ethiopia |
| **7** | **Credit-monitoring alerts** | all US bureaus, Experian | 70%+ | notification infra | **4** — `reminders`/`sms_messages` already exist |
| 8 | **Offer marketplace / lead generation take-rate** | Serasa Crédito, eCred, Badger | 40-60% | lender demand | **5** — `/api/borrower/offers`, `/api/institution/referrals` already built |
| 9 | **Insurance pricing/quotation distribution** | bureaus globally, **ESKOR already** | 15-30% commission | regulator approval | **5** — quotes from all 18 NBE-licensed insurers live today |
| 10 | **Data enrichment / address & phone risk** | LexisNexis, Equifax, Quod | 60-80% | alternative feeds | **3** — needs utility/telecom contracts |
| 11 | **Decisioning platform SaaS** | FICO Platform, MOVA | 30% (ratable) | product + sales force | **2** — later; do not start here |
| 12 | **Regulatory/supervisory analytics** | public registers, CRIF | 40% | NBE mandate | **3** — a plausible wedge with the regulator itself |

**Composition principle:** lines 1+3+4 are the base (predictable, recurring, low-risk); 8+9 are the
growth (they monetise *outcomes* rather than lookups and reuse the same data); 2 is the long-term
prize and only exists once the score is a standard.

---

## 5. Pricing architecture — how the market actually charges

**1. Discriminate by decision criticality, not by cost to serve.** The same underlying data earns
radically different prices: FICO mortgage ~$10/score vs. insurance-score licensing vs. $0.99 + $65
funding fee for 10 T. Mortgage is where the money is because the *decision* is expensive.
→ ESKOR should price origination pulls above account-management pulls, and collections pulls
below both (volume play, retention hook).

**2. Give the consumer one free read a year, by law or by choice.** India mandates it; Brazil made
it free in 2017 and won mass adoption; Kenya's first clearance certificate became free in 2020.
→ ESKOR should offer one free borrower report per year, and charge for the *second* one and for
alerts. This costs almost nothing (marginal cost ≈ $0) and buys accuracy, trust and consent
conversion.

**3. Free-then-monetise is a real weapon, and it is being used right now.** Experian pledged
VantageScore free indefinitely with later prices ≥50% below FICO; Equifax free to FICO customers
through 2026, then $4.50 locked to 2027
([HousingWire](https://www.housingwire.com/articles/fhfa-pulte-credit-bureaus-pricing/)).
→ In a two-dozen-lender market, **year-one free access for three anchor banks is the rational
price**, because the network effect is worth more than year-one revenue.

**4. Reciprocity is the currency, not cash.** Give-to-get: you may pull only if you file. This is
how private bureaus everywhere solved supply. → ESKOR's membership terms should make *filing
volume* the qualification for *pull entitlement*, with a 1:1 floor.

**5. Index and pre-announce.** FICO's >100%/yr mortgage price CAGR provoked a federal regulator, a
competitor's free tier and a stock collapse. In a country with recurring FX pressure and an NBE
that recently mandated 27% of disbursements into bills
([policy paper](https://api.preciseethiopia.com/uploads/Access_to_Credit_for_MS_Es_and_Credit_Information_System_in_Ethiopia_324dda4528.pdf)),
tariff design must be ETB-denominated, published, capped (e.g. ≤CPI+3% annually) and *pre-announced
two quarters ahead*. Never extract at more than the value the lender can point to.

---

## 6. Worked unit economics for ESKOR (Ethiopia)

**All figures below are my estimates on stated assumptions, not observed data.** They are for
setting a plan and a dashboard, not for a bank guarantee. Every assumption is a knob.

### 6.1 Demand-side assumptions

| Variable | Value used | Basis / rationale |
|---|---|---|
| Reporting institutions, year 1 | **8** | 140 NBE-registered institutions seeded in ESKOR; realistic first-year conversion is single digits (Kenya's CIS started with banks; India needed a mandate for all) |
| Reporting institutions, year 3 | **30** | banks + larger MFIs + 2 wallets + SACCOs |
| Credit-active individuals reachable | **1.5M → 4M** | Ethiopia's formal credit population is small; MSME digital lending alone passed **ETB 50bn (~$421M) in 2.5 years** |
| Enquiries per borrower per year | **1.6** | India/bureau norms: multiple pulls per borrower across lenders, refis and monitoring |
| Base price per report pull | **ETB 45** | anchored to the value of one avoided default (a 100k-ETB loan at 5% loss-avoided = ETB 5,000) and to Indian per-pull reality (₹2-15 aggregator mark-up on a low-priced pull) |
| Price per monitoring record/mo | **ETB 2.5** | recurring, cheapest per unit, highest margin |
| Marketplace/insurance take | **0.4% of funded amount / ETB 60 per bound quote** | below typical origination fees; keeps ESKOR out of the spread |
| Cost of an enquiry (infra + amortised) | **ETB 1.2** | a SQLCipher read + scoring is ~10ms; the real cost is hosting + people |
| Fixed base cost, year 1 | **ETB 9.5M** | 6-8 FTE + in-country hosting + compliance + sales |

### 6.2 Three-year shape

| | Year 1 | Year 2 | Year 3 |
|---|---|---|---|
| Institutions reporting | 8 | 18 | 30 |
| Enquiries | 90,000 | 420,000 | 1,150,000 |
| Pull revenue | ETB 4.05M | ETB 18.9M | ETB 51.8M |
| Monitoring + membership | ETB 1.2M | ETB 5.5M | ETB 14.0M |
| Marketplace + insurance | ETB 0.4M | ETB 3.1M | ETB 9.5M |
| **Revenue** | **ETB 5.7M** | **ETB 27.5M** | **ETB 75.3M** |
| Fixed cost | ETB 9.5M | ETB 14M | ETB 20M |
| Variable cost | ETB 0.1M | ETB 0.5M | ETB 1.4M |
| **Contribution** | **−ETB 3.9M** | **+ETB 13.0M** | **+ETB 53.9M** |
| Margin | −68% | 47% | 72% |

**Breakeven ≈ 260,000 enquiries/year at ETB 45** with the fixed base above — i.e. roughly year-two
volume, or year-one volume if the monitoring line lands.

### 6.3 What the model actually tells you

1. **Pulls alone do not get you there in year 1.** 90,000 enquiries × ETB 45 = ETB 4.05M against a
   ETB 9.5M cost base. The arithmetic forces **two things**: charge for *recurring* monitoring, and
   keep year-one fixed cost brutally low. ESKOR's single-file SQLCipher backend and static SPA are
   already the right cost shape — no microservice estate to feed.
2. **Enquiry volume is a function of lender count squared, not of population.** With give-to-get
   reciprocity, each new reporting institution both supplies and consumes data. This is the
   two-sided network effect in its purest form, and it is why **year-one free access is worth more
   than year-one revenue** (§5.3).
3. **The monitoring line is the one that reaches 70%+ margin** — because it is batch, scheduled, and
   sold annually rather than priced per anxious moment at origination. Every mature bureau sells it;
   ESKOR does not have it yet. That is the single highest-value missing product (report 3, P4).
4. **Marketplace and insurance are optionality, not the plan.** They are already built (18 insurers,
   referral apply) and they monetise *outcomes*, but they depend on lender appetite and could be
   re-characterised by the NBE as intermediation. Keep them small and separately contracted.

### 6.4 Sensitivity (Year 2 contribution, ETB M)

| ↓ price / volume → | 50% vol | base vol | 150% vol |
|---|---|---|---|
| ETB 25 | −2.1 | +3.9 | +9.9 |
| **ETB 45** | +0.9 | **+13.0** | +25.1 |
| ETB 70 | +3.4 | +18.8 | +34.2 |

A 25% price cut costs less contribution than a 50% volume shortfall. **Volume is the fragile
variable; price is the lever you control.** Hence: anchor lenders on free access, contract
reciprocity, and protect the denominator (data quality).

---

## 7. Cost structure — what a bureau actually spends on

Ranked by how much of a young bureau's cost base they consume, with the ESKOR read:

| Cost centre | Typical share | ESKOR status |
|---|---|---|
| **Data acquisition** (contracts, integrations, feed engineering) | 25-35% | ⚠ unstarted — this *is* the go-to-market |
| **Engineering** (matching, model, APIs, platform) | 20-30% | strong; a monolith is *correct* at this stage |
| **Compliance & legal** (licence, DPO, DPIA, audits, registration) | 10-20% | ⚠ ECA registration not filed; no DPO appointed |
| **Hosting & security** | 5-15% | ~ETB 0.5-2M/yr at current scale — but **in-country hosting is mandatory**, see report 3 §2 |
| **Dispute handling** (people, not software) | 5-10% | ⚠ no SLA, no queue, no verification-at-source loop |
| **Sales to banks** (12-18 month cycles) | 10-15% | untested |
| **Model development & monitoring** | 5-10% | deterministic v1 is fine; PSI/backtest needed before scale |

The trap to name explicitly: **bespoke consulting.** Every emerging-market data business is offered
integration money to build custom models for each bank. FICO keeps professional services at
$82.1M of $1,990.9M (4.1% of revenue) precisely so that services do not set the roadmap. ESKOR
should cap services revenue at ~10% and refuse any engagement that forks the scoring engine.

---

## 8. Moats, and how fast they erode

| Moat | Evidence it works | Evidence it decays |
|---|---|---|
| **Regulatory mandate** | FICO in mortgages for 30 years; India's four-bureau membership rule | FHFA approved a rival in July 2025 and the mandate evaporated in months |
| **Data network effects (two-sided)** | every added filer makes every pull more valuable | a mandated register (India, China) removes the operator's moat and transfers it to the system |
| **Identity resolution quality** | the actual reason lenders stack bureaus rather than picking one | nobody has ever published it as a metric — which is exactly why ESKOR can win by measuring it (match rate) |
| **Switching costs in decision flows** | FICO Platform embedded in origination; TRIAD in account management | Equifax/TU's reseller dependence (75%+ of mortgage flow) shows distribution can be a captive channel, not a moat |
| **Consumer trust** | Brazil's free score → mass adoption → Serasa as a household verb | Kenya's listing backlash → presidential freeze → the data stopped mattering |
| **Neutrality** | the stated objection to Ant was conflict of interest | holding data *and* scoring *and* originating is the fastest way to lose the licence |

**The honest summary:** in 2025, a 30-year-old, statutorily-entrenched, 88%-margin scoring standard
lost its monopoly position inside **twelve months** to a free alternative backed by its own
distributors. No moat in this industry is permanent except (a) being legally mandated, (b) owning
the identity layer, or (c) being trusted by the population. ESKOR can realistically build (b) and
(c) in Ethiopia in two years; (a) is a policy process it should start early and cannot control.

---

## 9. Business-model risks specific to Ethiopia

| Risk | Severity | Mitigation |
|---|---|---|
| **Small denominator.** Formal credit is collateral-based and thin; a bureau of 8 lenders has little to say | High | Sell *origination speed and collateral reduction*, not score accuracy; add SME/business scoring (already built) and insurance pricing to widen use cases |
| **FX & localisation.** Costs in ETB, tooling in USD; NBE SBB/94/2025 requires local hosting | High | ETB-denominated published tariffs; in-country hosting from day one (report 3 P0) |
| **Bank procurement.** 12-18 month sales cycles; relationship-driven | Medium | Anchor on one cooperative bank and one digital-first bank (the Michu/Efoyta cohort); let a regulator directive do the rest |
| **Single-bureau fragility.** If ESKOR is the only private layer, one outage = national outage | High | Publish a data portability contract; keep `eskor.db` backups restorable (the 2026-12-25 drill already proves this) |
| **Regulatory vacuum.** PDP 1321/2024 in force since 24 July 2024 with **no implementing directives, no registration channel, no enforcement** | Medium | Design to the strictest reading now; register with ECA the moment the portal opens; treat it as first-mover advantage |
| **Political capture of listing.** Kenya's moratorium is available to any government under pressure | Medium | Never build a "blacklist" narrative; publish dispute SLAs; cap negative-record retention; keep small-ticket thresholds |
| **Model risk.** Deterministic 5-factor score may underperform once real volumes arrive | Medium | Champion/challenger harness + PSI monitoring + per-lender lift measurement (report 3 P5) |

---

## 10. Recommended business model for ESKOR

A single sentence, then the mechanics:

> **Be India's query economics, on Brazil's default, priced like FICO's royalty, with Kenya's
> consumer protections installed first — and never touch the spread.**

1. **Free anchor year (months 0-12).** Three to eight institutions file and pull at no charge under
   a **give-to-get** agreement with a 1:1 filing-to-pull ratio. Explicit, written neutrality
   covenant: ESKOR does not lend, does not price credit for itself, does not resell identity data.
2. **Metered year two.** ETB ~45 per origination pull, ETB ~20 per account-management pull,
   tiered annual commitments with declining unit price (mirroring FICO's volume logic). Membership
   fee deliberately nominal — India's statutory caps show it is the queries that matter.
3. **Launch the recurring product first, not last.** Portfolio monitoring + fraud/velocity alerts +
   batch rescoring, sold annually. Highest margin, highest retention, and it makes ESKOR part of
   the lender's *servicing* loop rather than only its *origination* loop.
4. **Consumer layer, one free read a year**, paid alerts and score-improvement guidance via
   telebirr checkout; the marketplace (offers, insurance) stays at ≤0.4% of funded amount so it is
   never mistaken for intermediation.
5. **Publish the tariff and cap escalation** at CPI+3%, announced two quarters ahead. This is a
   deliberate rejection of the FICO 2022-26 playbook that triggered its disruption.
6. **Instrument the business from day one:** enquiries per institution per month, coverage %, median
   data age in days, identity match rate, dispute cycle time, NRR, contribution per enquiry,
   new-to-credit share, and *default-rate lift versus the lender's own baseline* — the last being
   the only number that ever convinced a credit committee.

---

## Sources

Same corpus as report 1, principally: [FICO FY2025 annual report](https://investors.fico.com/static-files/4dd43bd8-b07f-472c-9e53-5cb224ec9acd) ·
[FICO 10-K segments](https://app.edgar.tools/companies/FICO/disclosures/segments) ·
[FICO Q4 FY25](https://www.morningstar.com/news/business-wire/20251105970564/fico-announces-earnings-of-6-42-per-share-for-fourth-quarter-fiscal-2025) ·
[FICO business-model analysis](https://stockresearch-app.azurewebsites.net/analysis/FICO/detailed/business-model) ·
[akta.pro](https://akta.pro/company-profiles/00005e4/fico) ·
[Equifax Q3 2025 transcript](https://stockanalysis.com/stocks/efx/transcripts/365443-q3-2025/) ·
[HousingWire](https://www.housingwire.com/articles/fhfa-pulte-credit-bureaus-pricing/) ·
[Credit & Collection News](https://www.creditandcollectionnews.com/why-a-us-credit-score-overhaul-actually-helps-experian/) ·
[Wealth Hub on bi-merge](https://www.wealthhubtrading.com/articles/fico-crashes-as-trump-housing-chief-pulte-cracks-mortgage-score-monopoly) ·
[Fortune India CIBIL](https://www.fortuneindia.com/companies/transunion-cibil-ltd) ·
[Altius CIBIL](https://altiusinvestech.com/company/transunion-unlisted) ·
[BizNews #147](https://biznewsbyjay.substack.com/p/147-why-does-cibil-make-2246-crore) ·
[productgrowth](https://productgrowth.in/tools/kyc-identity/cibil/) ·
[Experian India](https://preipo.substack.com/p/experian-india-the-profitable-credit) ·
[Decisimo Brazil](https://decisimo.com/articles/credit-bureaus-brazil) ·
[Embedded Finance Index](https://www.embeddedfinanceindex.com/companies/serasa-experian) ·
[Reuters on Ant](https://www.reuters.com/article/uk-china-big-tech-data-exclusive-idUKKBN29G0MN/) ·
[Reuters Breakingviews](https://www.reuters.com/breakingviews/china-creates-a-bigger-consumer-credit-mess-2021-01-28/) ·
[Caixin](https://www.caixinglobal.com/2020-12-07/central-bank-mulls-issuing-a-second-personal-credit-reporting-license-101636724.html) ·
[KIPPRA](https://kippra.or.ke/regulation-of-digital-credit-providers-in-kenya-policy-issues-and-options/) ·
[CBK](https://www.centralbank.go.ke/uploads/press_releases/850440997_Press%20Release%20-%20Credit%20Reference%20Bureau%20Regulations%20-%20April%202020.pdf) ·
[Tuko](https://www.tuko.co.ke/business-economy/money/436956-majority-loan-defaulters-spared-crb-blacklist-following-uhurus-order/) ·
[Newsday](https://newsday.co.ke/digital-lenersding-apps-suffer-blow-in-listing-default/) ·
[preciseETH MSE paper](https://api.preciseethiopia.com/uploads/Access_to_Credit_for_MS_Es_and_Credit_Information_System_in_Ethiopia_324dda4528.pdf) ·
[Digital Frontiers Institute](https://digitalfrontiersinstitute.org/ethiopias-uncollateralised-digital-credit-revolution/)

*§6 is my own model built on stated assumptions. It should be replaced with observed volumes the
moment the first three institutions sign, and its numbers should not be presented externally as
market data.*
