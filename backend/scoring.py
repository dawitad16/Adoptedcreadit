"""ESKOR credit scoring engine — 1 to 100.

Five weighted factors (weights sum to 1.0):
  payment_history      0.35   weight needed by NBE CRB-01-2012 (objective, historical conduct)
  utilization          0.15   revolving & wallet credit draw-down
  credit_age_mix       0.12   depth and breadth of file (alternative data included)
  debt_burden          0.20   installment load vs. estimated income (responsible lending)
  conduct_velocity     0.18   recency of on-time behaviour / missed months

Score = 1 + round(99 * Σ weight_i * factor_i)   → 1..100
Thin file (no accounts at all) is placed in a separate "Thin file" band and scored
conservatively so the person is not punished for being credit-invisible, but an
unsecured offer requires real history first.

Nothing here uses protected attributes (Art. 9 Proclamation 1321/2024): no ethnicity,
religion, health, political opinion, or even gender/age is scored. Income is estimated
from occupation only as a debt-burden ratio.
"""
import math
import time

WEIGHTS = {
    "payment_history": 0.35,
    "utilization": 0.15,
    "credit_age_mix": 0.12,
    "debt_burden": 0.20,
    "conduct_velocity": 0.18,
}

BANDS = [
    (80, 100, "excellent", "Excellent", "#10b981"),
    (65, 79, "good", "Good", "#22c55e"),
    (50, 64, "fair", "Fair", "#f59e0b"),
    (35, 49, "elevated", "Elevated risk", "#f97316"),
    (1, 34, "high", "High risk", "#ef4444"),
]

OCCUPATION_INCOME = {
    "Government employee": 14000,
    "Private sector employee": 18000,
    "Teacher": 11000,
    "Health worker": 15000,
    "Farmer": 8000,
    "Merchant / trader": 16000,
    "Driver": 12000,
    "Daily laborer": 7500,
    "Student": 3500,
    "Other": 9000,
}

REVOLVING = {"credit_card", "overdraft", "wallet_credit", "micro_credit_line"}

# indicative annual rates (%) by lender type — for matching display only
INDICATIVE_RATES = {
    "commercial_bank": 14.5,
    "development_bank": 13.0,
    "private_bank": 16.5,
    "microfinance": 24.0,
    "wallet": 32.0,
    "capital_goods_finance": 18.0,
    "private_loan": 40.0,
}

# lender types that extend credit (offers appear for these); switches/gateways are
# infrastructure operators in the NBE register and never make loan offers.
CREDIT_LENDER_TYPES = {"commercial_bank", "development_bank", "private_bank", "microfinance",
                       "wallet", "capital_goods_finance", "private_loan"}

# ---- collateral-free lending needs a credit-life insurer --------------------------------
# When a borrower takes a collateral-free loan, a licensed insurer covers the lender against
# the borrower's death or disability (credit-life cover). The two NBE-register types below are
# the ones that can quote the borrower; the reinsurer never deals with retail borrowers.
INSURER_TYPES = {"insurer"}
REINSURER_TYPES = {"reinsurer"}


def insurance_premium(loan_amount: float, term_months: int, score: int, insurer_idx: int = 0) -> dict:
    """Indicative credit-life (loan-protection) premium for a collateral-free loan, in birr.

    Model (clearly indicative — real insurers file their own tariffs with the NBE):
      * base rate 1.10 % of the insured sum, adjusted by score band:
          score >= 80 → −0.25pp · 65–79 → −0.10pp · 50–64 → +0.15pp · < 50 → +0.45pp
      * tenure load: +0.02pp per month beyond 12 (term risk)
      * small deterministic spread per insurer (±0.22pp) so the quotes from the 18 licensed
        insurers differ and the borrower can compare what each company would charge.
    Returns {"rate_pct", "premium", "monthly"} — premium is for the FULL cover period;
    monthly = premium / term_months (payable with the instalment).
    """
    term = max(1, int(term_months))
    band_adj = -0.25 if score >= 80 else (-0.10 if score >= 65 else (0.15 if score >= 50 else 0.45))
    tenure = max(0, term - 12) * 0.02
    # deterministic, stable per-insurer spread in [-0.22, +0.22] percentage points
    spread = ((insurer_idx * 37) % 45 - 22) / 100.0
    rate = max(0.45, round(1.10 + band_adj + tenure + spread, 2))
    premium = int(round(loan_amount * rate / 100.0))
    return {"rate_pct": rate, "premium": premium,
            "monthly": int(round(premium / term)) if term else premium}

DPD_EVENT_PENALTY = {30: 0.45, 60: 0.9, 90: 1.7}
SEVERITY = {0: 1.0, 30: 1.6, 60: 2.4, 90: 3.5}



# --- dual emission -------------------------------------------------------- #
# The consumer sees 1-100 because that is explainable in Amharic and Afaan
# Oromo on a phone screen ("your score is 71, this is why"). An underwriting
# engine wants 300-900 because every pricing grid, policy cut-off and portfolio
# model in the market is already written on a three-digit scale. Emitting both
# from one model is what keeps the score explainable to the person and usable
# by the lender; the mapping is monotonic and public, so no institution can be
# shown a different number than the borrower can see.
INSTITUTION_SCALE_LO = 300
INSTITUTION_SCALE_HI = 900


def to_institution_scale(score: int) -> int:
    """Monotonic 1-100 -> 300-900 mapping. Round-trips within one point."""
    s = max(1, min(100, int(score)))
    return int(round(INSTITUTION_SCALE_LO + (s - 1) *
                    (INSTITUTION_SCALE_HI - INSTITUTION_SCALE_LO) / 99.0))


def from_institution_scale(value: int) -> int:
    v = max(INSTITUTION_SCALE_LO, min(INSTITUTION_SCALE_HI, int(value)))
    return int(round(1 + (v - INSTITUTION_SCALE_LO) * 99.0 /
                     (INSTITUTION_SCALE_HI - INSTITUTION_SCALE_LO)))


def scale_table() -> list[dict]:
    """Published cut-offs, both scales, with the band each lands in."""
    rows = []
    for lo, hi, label in [(1, 40, "poor"), (41, 55, "fair"), (56, 70, "good"),
                          (71, 85, "very_good"), (86, 100, "excellent")]:
        rows.append({"consumer": f"{lo}-{hi}", "institution":
                     f"{to_institution_scale(lo)}-{to_institution_scale(hi)}",
                     "band": label})
    return rows

def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def band_for(score: int):
    for lo, hi, key, label, color in BANDS:
        if lo <= score <= hi:
            return {"key": key, "label": label, "color": color}
    return {"key": "high", "label": "High risk", "color": "#ef4444"}


def estimate_income(occupation: str) -> int:
    return OCCUPATION_INCOME.get(occupation, 9000)


def compute_score(borrower, accounts, events, now: float | None = None) -> dict:
    """borrower: Row/dict; accounts: list of rows; events: list of rows (payment_events)."""
    now = now or time.time()
    accounts = [dict(a) for a in accounts]
    events = [dict(e) for e in events]

    if not accounts:
        thin = 39
        factors = [
            _factor("payment_history", "Payment history", 0.0,
                    "No credit accounts on record yet — nothing to judge.",
                    "neutral", "ph_thin"),
            _factor("utilization", "Credit utilization", 0.0,
                    "No revolving credit on record.", "neutral", "ut_thin"),
            _factor("credit_age_mix", "Credit age & mix", 0.0,
                    "File is brand new.", "neutral", "cam_new"),
            _factor("debt_burden", "Debt burden", 0.0,
                    "No installments to weigh against income.", "neutral", "db_thin"),
            _factor("conduct_velocity", "Recent conduct", 0.0,
                    "No payment activity observed yet.", "neutral", "cv_thin"),
        ]
        return {
            "score": thin,
            "band": {"key": "thin", "label": "Thin file · Building", "color": "#94a3b8"},
            "thin_file": True,
            "factors": factors,
            "computed_at": now,
            "income_estimate": estimate_income(borrower["occupation"]),
        }

    total_weighted = 0.0
    factors = []

    # ---------- 1. payment history (0.35) ----------
    penalty_months = 0.0
    worst_dpd = 0
    for a in accounts:
        months_open = max(0.5, a["days_since_open"] / 30.0)
        missed = months_open * (1.0 - a["on_time_rate"])
        sev = SEVERITY.get(int(a["worst_dpd"]), 3.5)
        penalty_months += missed * sev
        worst_dpd = max(worst_dpd, int(a["worst_dpd"]))
    # recent events amplify (last 180 days)
    recent_cut = now - 180 * 86400
    recent_late = 0.0
    recent_ontime = 0
    for e in events:
        if e["ts"] >= recent_cut and e["kind"] == "late":
            penalty_months += DPD_EVENT_PENALTY.get(int(e["dpd"] or 30), 0.8)
            recent_late += 1
        elif e["kind"] == "on_time" and e["ts"] >= recent_cut:
            recent_ontime += 1
    ph = math.exp(-penalty_months / 7.0)
    if penalty_months < 0.05:
        ph_detail = "No missed payments on record."
        ph_status = "good"
        ph_code, ph_args = "ph_clean", {}
    elif penalty_months < 0.6:
        ph_detail = "One recent missed payment — most recent conduct dominates."
        ph_status = "warn"
        ph_code, ph_args = "ph_minor", {}
    elif penalty_months < 2.5:
        ph_detail = f"{penalty_months:.1f} weighted missed-payment month(s) — visible arrears history."
        ph_status = "warn"
        ph_code, ph_args = "ph_some", {"x": round(penalty_months, 1)}
    else:
        ph_detail = f"{penalty_months:.1f} weighted missed-payment months on record (worst DPD {worst_dpd})."
        ph_status = "bad"
        ph_code, ph_args = "ph_heavy", {"x": round(penalty_months, 1), "worst": worst_dpd}
    factors.append(_factor("payment_history", "Payment history", ph, ph_detail, ph_status, ph_code, ph_args))

    # ---------- 2. utilization (0.15) ----------
    rev = [a for a in accounts if a["product"] in REVOLVING and a["status"] != "closed"]
    if not rev:
        ut = 0.72
        ut_detail = "No revolving or wallet credit in use."
        ut_status = "neutral"
        ut_code, ut_args = "ut_none", {}
    else:
        limit = sum(max(1, a["principal"]) for a in rev)
        bal = sum(max(0, a["balance"]) for a in rev)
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
        ut_detail = f"{int(round(u * 100))}% of revolving credit in use."
        ut_status = "good" if u <= 0.3 else ("warn" if u <= 0.7 else "bad")
        ut_code, ut_args = "ut_pct", {"n": int(round(u * 100))}
    factors.append(_factor("utilization", "Credit utilization", ut, ut_detail, ut_status, ut_code, ut_args))

    # ---------- 3. credit age & mix (0.12) ----------
    oldest = max(a["days_since_open"] for a in accounts)
    oldest_months = oldest / 30.0
    age01 = _clamp(math.sqrt(oldest_months / 60.0), 0, 1)
    lender_types = {a["lender_type"] for a in accounts}
    mix_bonus = min(0.15, 0.05 * max(0, len(lender_types) - 1))
    cam = _clamp(age01 * 0.85 + mix_bonus, 0, 1)
    y, m = divmod(int(oldest_months), 12)
    cam_detail = (f"Oldest account is {y}y {m}m old; {len(lender_types)} lender type(s) represented.")
    cam_status = "good" if cam >= 0.6 else ("warn" if cam >= 0.3 else "bad")
    factors.append(_factor("credit_age_mix", "Credit age & mix", cam, cam_detail, cam_status,
                           "cam_old", {"y": y, "m": m, "n": len(lender_types)}))

    # ---------- 4. debt burden (0.20) ----------
    income = estimate_income(borrower["occupation"])
    monthly_debt = 0.0
    for a in accounts:
        if a["status"] == "active":
            if a["product"] in REVOLVING:
                # carrying cost of revolving balances (no fixed installment)
                monthly_debt += 0.04 * max(0, a["balance"])
            else:
                monthly_debt += a["installment"]
    dti = monthly_debt / max(1, income)
    if dti <= 0.15:
        db = 1.0
    elif dti <= 0.55:
        db = 1.0 - ((dti - 0.15) / 0.40) * 0.45
    elif dti <= 0.75:
        db = 0.55 - ((dti - 0.55) / 0.20) * 0.55
    else:
        db = 0.0
    db_detail = f"Monthly obligations ≈ {int(monthly_debt):,} ETB vs. est. income {income:,} ETB ({int(dti * 100)}% DTI)."
    db_status = "good" if dti <= 0.35 else ("warn" if dti <= 0.55 else "bad")
    factors.append(_factor("debt_burden", "Debt burden", _clamp(db, 0, 1), db_detail, db_status,
                           "db_dti", {"debt": int(monthly_debt), "income": income, "pct": int(dti * 100)}))

    # ---------- 5. conduct velocity (0.18) ----------
    avg_on_time = sum(a["on_time_rate"] for a in accounts) / len(accounts)
    late_pen = 0.0
    events_12m = 0
    for e in events:
        if e["ts"] >= now - 365 * 86400:
            if e["kind"] == "late":
                late_pen += DPD_EVENT_PENALTY.get(int(e["dpd"] or 30), 0.8)
                if e["ts"] >= now - 90 * 86400:
                    late_pen += 0.8
            elif e["kind"] == "on_time":
                events_12m += 1
    recency = math.exp(-late_pen / 3.0)
    activity = _clamp(0.35 + events_12m / 12.0, 0, 1)
    cv = _clamp(0.45 * avg_on_time + 0.35 * recency + 0.20 * activity, 0, 1)
    cv_detail = (
        f"{events_12m} on-time payment(s) in the last 12 months; "
        f"on-time rate {int(avg_on_time * 100)}%."
    )
    cv_status = "good" if cv >= 0.75 else ("warn" if cv >= 0.5 else "bad")
    factors.append(_factor("conduct_velocity", "Recent conduct", cv, cv_detail, cv_status,
                           "cv_rate", {"n": events_12m, "pct": int(avg_on_time * 100)}))

    for f in factors:
        total_weighted += f["weight"] * f["score01"]

    score = int(1 + round(99 * _clamp(total_weighted, 0, 1)))
    score = _clamp(score, 1, 100)

    return {
        "score": score,
        "band": band_for(score),
        "thin_file": False,
        "factors": factors,
        "computed_at": now,
        "income_estimate": income,
    }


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


def offer_term(score: int, thin: bool, income: int) -> dict:
    """Collateral-free offer indication by score band."""
    if thin:
        return {
            "eligible": True, "label": "Starter wallet credit", "lkey": "of_starter",
            "max_amount": 5000, "max_multiple": 0,
            "note": "Small starter line with a wallet or MFI builds your file. Repay on time to unlock more.",
        }
    if score >= 80:
        return {"eligible": True, "label": "Pre-qualified premium", "lkey": "of_premium", "max_amount": income * 6,
                "max_multiple": 3, "note": "Strong file — banks can consider you on the best collateral-free terms."}
    if score >= 65:
        return {"eligible": True, "label": "Pre-qualified", "lkey": "of_prequal", "max_amount": income * 4,
                "max_multiple": 2, "note": "Good standing — collateral-free offers from banks and MFIs."}
    if score >= 50:
        return {"eligible": True, "label": "Standard", "lkey": "of_standard", "max_amount": income * 2,
                "max_multiple": 1, "note": "Fair standing — smaller collateral-free limits; MFIs most likely."}
    if score >= 35:
        return {"eligible": True, "label": "Limited", "lkey": "of_limited", "max_amount": income * 1,
                "max_multiple": 0, "note": "Elevated risk — small amounts, shorter terms, higher rates."}
    return {"eligible": False, "label": "Not yet eligible", "lkey": "of_none", "max_amount": 0, "max_multiple": 0,
            "note": "Repair plan: clear arrears, pay on time for 6 months, keep utilization under 30%."}
