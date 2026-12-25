"""ESKOR business credit scoring engine — 1 to 100.

Five weighted factors:
  trade_history     0.32   business repayment conduct (DPD ladder on business accounts)
  cash_flow         0.24   monthly obligations vs. declared revenue
  business_age      0.12   years since establishment
  utilization       0.17   revolving / working-capital draw vs. limit
  growth_conduct    0.15   recent on-time conduct + revenue scale / employees

Thin business (no business credit accounts yet) scores a baseline 40 labeled
'Thin file · Building'. Offers are matched for businesses (working capital lines,
SME loans) and are collateral-free indications only.

Registration is gated on the owner's Fayda ID (already registered) + TIN + business
licence number — the identifiers Ethiopian businesses actually carry.
"""
import math
import time

WEIGHTS = {
    "trade_history": 0.32,
    "cash_flow": 0.24,
    "business_age": 0.12,
    "utilization": 0.17,
    "growth_conduct": 0.15,
}

BANDS = [
    (80, 100, "excellent", "Excellent", "#10b981"),
    (65, 79, "good", "Good", "#22c55e"),
    (50, 64, "fair", "Fair", "#eab308"),
    (35, 49, "elevated", "Elevated risk", "#f97316"),
    (1, 34, "high", "High risk", "#ef4444"),
]

REVOLVING = {"business_line", "overdraft", "working_capital", "micro_credit_line", "wallet_credit"}

DPD_EVENT_PENALTY = {30: 0.45, 60: 0.9, 90: 1.7}
SEVERITY = {0: 1.0, 30: 1.6, 60: 2.4, 90: 3.5}

THIN_SCORE = 40

BUSINESS_PRODUCTS = {
    "commercial_bank": ("SME working-capital loan", 40, 20_000_000),
    "development_bank": ("Policy-bank SME loan", 55, 30_000_000),
    "private_bank": ("SME term loan", 55, 10_000_000),
    "microfinance": ("Group-guarantee business microloan", 30, 2_000_000),
    "wallet": ("Merchant cash advance", 25, 500_000),
    "capital_goods_finance": ("Capital-goods lease financing", 50, 5_000_000),
    "private_loan": ("Private business credit referral", 55, 1_000_000),
}


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def band_for(score: int):
    for lo, hi, key, label, color in BANDS:
        if lo <= score <= hi:
            return {"key": key, "label": label, "color": color}
    return {"key": "high", "label": "High risk", "color": "#ef4444"}


def _factor(key, label, score01, detail, status, dcode="", dargs=None):
    return {
        "key": key,
        "label": label,
        "weight": WEIGHTS[key],
        "score01": round(float(score01), 4),
        "points": int(round(WEIGHTS[key] * float(score01) * 100)),
        "max_points": int(round(WEIGHTS[key] * 100)),
        "detail": detail,
        "status": status,
        "dcode": dcode,
        "dargs": dargs or {},
    }


def compute_business(business, accounts, events, now: float | None = None) -> dict:
    """business: dict/Row; accounts: business accounts; events: business payment events."""
    now = now or time.time()
    accounts = [dict(a) for a in accounts]
    events = [dict(e) for e in events]
    revenue = int(business["monthly_revenue"] or 0)
    employees = int(business["employees"] or 1)

    import datetime as _dt
    years = max(0.0, _dt.date.today().year - int(business["established_year"]))

    if not accounts:
        factors = [
            _factor("trade_history", "Trade payment history", 0.0, "No business credit accounts on record yet.", "neutral", "bth_thin"),
            _factor("cash_flow", "Cash-flow headroom", 0.0, "No business obligations to weigh against revenue.", "neutral", "bcf_thin"),
            _factor("business_age", "Business age", 0.0, f"Established {int(business['established_year'])}.", "neutral",
                    "bage_year", {"y": int(business["established_year"])}),
            _factor("utilization", "Working-capital utilization", 0.0, "No revolving business credit on record.", "neutral", "but_thin"),
            _factor("growth_conduct", "Growth & conduct", 0.0, "No business payment activity observed yet.", "neutral", "bgc_thin"),
        ]
        return {
            "score": THIN_SCORE,
            "band": {"key": "thin", "label": "Thin file · Building", "color": "#94a3b8"},
            "thin_file": True,
            "factors": factors,
            "computed_at": now,
            "revenue": revenue,
            "employees": employees,
            "years_in_business": years,
        }

    # ---------- 1. trade history (0.32) ----------
    penalty = 0.0
    worst = 0
    for a in accounts:
        months_open = max(0.5, a["days_since_open"] / 30.0)
        missed = months_open * (1.0 - a["on_time_rate"])
        penalty += missed * SEVERITY.get(int(a["worst_dpd"]), 3.5)
        worst = max(worst, int(a["worst_dpd"]))
    for e in events:
        if e["ts"] >= now - 180 * 86400 and e["kind"] == "late":
            penalty += DPD_EVENT_PENALTY.get(int(e["dpd"] or 30), 0.45)
    th = math.exp(-penalty / 7.0)
    if penalty < 0.05:
        th_detail, th_status, th_code, th_args = "No missed business payments on record.", "good", "bth_clean", {}
    elif penalty < 2.5:
        th_detail, th_status, th_code, th_args = f"{penalty:.1f} weighted missed-payment month(s) — some arrears.", "warn", "bth_some", {"x": round(penalty, 1)}
    else:
        th_detail, th_status, th_code, th_args = f"{penalty:.1f} weighted missed months (worst DPD {worst}).", "bad", "bth_heavy", {"x": round(penalty, 1), "worst": worst}
    factors = [_factor("trade_history", "Trade payment history", th, th_detail, th_status, th_code, th_args)]

    # ---------- 2. cash flow (0.24) ----------
    monthly_debt = 0.0
    for a in accounts:
        if a["status"] == "active":
            if a["product"] in REVOLVING:
                monthly_debt += 0.04 * max(0, a["balance"])
            else:
                monthly_debt += a["installment"]
    cover = monthly_debt / max(1, revenue)  # share of revenue consumed by debt service
    if cover <= 0.10:
        cf = 1.0
    elif cover <= 0.35:
        cf = 1.0 - ((cover - 0.10) / 0.25) * 0.45
    elif cover <= 0.55:
        cf = 0.55 - ((cover - 0.35) / 0.20) * 0.55
    else:
        cf = 0.0
    cf_detail = f"Debt service ≈ {int(monthly_debt):,} ETB vs. declared revenue {revenue:,} ETB/month ({int(cover * 100)}%)."
    cf_status = "good" if cover <= 0.20 else ("warn" if cover <= 0.35 else "bad")
    factors.append(_factor("cash_flow", "Cash-flow headroom", _clamp(cf, 0, 1), cf_detail, cf_status,
                           "bcf_cov", {"debt": int(monthly_debt), "revenue": revenue, "pct": int(cover * 100)}))

    # ---------- 3. business age (0.12) ----------
    age01 = _clamp(math.sqrt(years / 10.0), 0, 1)
    factors.append(_factor(
        "business_age", "Business age", age01,
        f"{years:.0f} year(s) since establishment ({int(business['established_year'])}).",
        "good" if age01 >= 0.6 else ("warn" if age01 >= 0.3 else "bad"),
        "bage_years", {"y": int(years), "est": int(business["established_year"])},
    ))

    # ---------- 4. utilization (0.17) ----------
    rev_accts = [a for a in accounts if a["product"] in REVOLVING and a["status"] != "closed"]
    if not rev_accts:
        ut, ut_detail, ut_status, ut_code, ut_args = 0.72, "No revolving business credit in use.", "neutral", "but_none", {}
    else:
        limit = sum(max(1, a["principal"]) for a in rev_accts)
        bal = sum(max(0, a["balance"]) for a in rev_accts)
        u = bal / limit
        if u <= 0.3:
            ut = 1.0 - (u / 0.3) * 0.1
        elif u <= 0.7:
            ut = 0.9 - ((u - 0.3) / 0.4) * 0.45
        elif u <= 1.0:
            ut = 0.45 - ((u - 0.7) / 0.3) * 0.30
        else:
            ut = max(0.0, 0.15 - (u - 1.0) * 0.5)
        ut = _clamp(ut, 0, 1)
        ut_detail = f"{int(round(u * 100))}% of working-capital lines drawn."
        ut_status = "good" if u <= 0.3 else ("warn" if u <= 0.6 else "bad")
        ut_code, ut_args = "but_pct", {"n": int(round(u * 100))}
    factors.append(_factor("utilization", "Working-capital utilization", ut, ut_detail, ut_status, ut_code, ut_args))

    # ---------- 5. growth & conduct (0.15) ----------
    avg_ontime = sum(a["on_time_rate"] for a in accounts) / len(accounts)
    late_pen = 0.0
    ontime_12m = 0
    for e in events:
        if e["ts"] >= now - 365 * 86400:
            if e["kind"] == "late":
                late_pen += DPD_EVENT_PENALTY.get(int(e["dpd"] or 30), 0.45)
            elif e["kind"] == "on_time":
                ontime_12m += 1
    scale = _clamp(math.log10(max(1000, revenue) / 1000) / 4.0, 0, 1)   # 1k → 10M ETB
    emp = _clamp(math.log10(max(1, employees)) / 2.0, 0, 1)            # 1 → 100 staff
    recency = math.exp(-late_pen / 3.0)
    gc = _clamp(0.45 * avg_ontime + 0.30 * recency + 0.15 * scale + 0.10 * emp, 0, 1)
    gc_detail = (f"{ontime_12m} on-time business payment(s) in 12 months · revenue scale and "
                 f"{employees} employee(s).")
    gc_status = "good" if gc >= 0.75 else ("warn" if gc >= 0.5 else "bad")
    factors.append(_factor("growth_conduct", "Growth & conduct", gc, gc_detail, gc_status,
                           "bgc_rate", {"n": ontime_12m, "emp": employees}))

    total = sum(f["weight"] * f["score01"] for f in factors)
    score = int(1 + round(99 * _clamp(total, 0, 1)))

    return {
        "score": _clamp(score, 1, 100),
        "band": band_for(score),
        "thin_file": False,
        "factors": factors,
        "computed_at": now,
        "revenue": revenue,
        "employees": employees,
        "years_in_business": years,
    }


def offer_term_business(score: int, thin: bool, revenue: int) -> dict:
    if thin:
        return {
            "eligible": True, "label": "Starter merchant credit", "lkey": "bof_starter",
            "max_amount": 20_000, "max_multiple": 0,
            "note": "Small merchant credit line builds your business file. Repay on time to unlock SMEs loans.",
        }
    if score >= 80:
        return {"eligible": True, "label": "Pre-qualified SME", "lkey": "bof_premium", "max_amount": revenue * 4,
                "max_multiple": 3, "note": "Strong business file — best collateral-free SME terms available."}
    if score >= 65:
        return {"eligible": True, "label": "Pre-qualified", "lkey": "bof_prequal", "max_amount": revenue * 3,
                "max_multiple": 2, "note": "Good standing — banks and MFIs can consider collateral-free working capital."}
    if score >= 50:
        return {"eligible": True, "label": "Standard", "lkey": "bof_standard", "max_amount": revenue * 2,
                "max_multiple": 1, "note": "Fair standing — smaller lines; MFIs and wallets most likely."}
    if score >= 35:
        return {"eligible": True, "label": "Limited", "lkey": "bof_limited", "max_amount": revenue * 1,
                "max_multiple": 0, "note": "Elevated risk — small amounts, shorter terms, higher rates."}
    return {"eligible": False, "label": "Not yet eligible", "lkey": "bof_none", "max_amount": 0, "max_multiple": 0,
            "note": "Repair plan: clear arrears, pay on time for 6 months, keep utilization under 30%."}
