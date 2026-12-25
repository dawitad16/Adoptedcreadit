"""Seed data + live signal generator.

REAL WORLD: institutions push account/payment records via the authenticated API
(see README endpoints /api/ingest/*) and the score recalculates on every write.
DEMO: this module plays the role of the connected institutions, pushing simulated
payment signals every second so scores visibly update in real time.
"""
import random
import time

from . import db, service, scoring, biz_scoring, pii
from .db import q, q1, run
from .security import blind_index, encrypt_text, keyed_hash, new_api_key

RNG = random.Random(20261216)

# Institution directory: the official National Bank of Ethiopia register (banks, microfinance,
# payment instrument issuers/wallets, payment system operators/switches/gateways, capital-goods
# finance companies) — see backend/nbe_registry.py — plus one demo-only private lender (private
# moneylenders are not NBE-licensed, but the scoring model has a private_loan tier).
from .nbe_registry import institution_registry

INSTITUTIONS = list(institution_registry()) + [
    ("Addis Private Credit", "private_loan"),
]

# archetype → seed plan: (lender_type, product, principal ETB, utilization/0-1+, worst_dpd)
# terms chosen realistically: salary/personal loans 24-36m, private loans 6-12m, revolving = credit lines
ARCHETYPES = {
    "excellent": [
        ("commercial_bank", "salary_loan", 95000, 0.28, 0, 36),
        ("wallet", "wallet_credit", 12000, 0.15, 0, 24),
        ("microfinance", "micro_credit_line", 15000, 0.20, 0, 24),
    ],
    "good": [
        ("private_bank", "personal_loan", 60000, 0.45, 0, 24),
        ("wallet", "wallet_credit", 15000, 0.35, 0, 24),
        ("microfinance", "micro_credit_line", 20000, 0.40, 0, 18),
    ],
    "fair": [
        ("microfinance", "personal_loan", 28000, 0.72, 30, 24),
        ("wallet", "wallet_credit", 10000, 0.68, 30, 18),
    ],
    "elevated": [
        ("private_loan", "private_loan", 22000, 0.85, 60, 12),
        ("wallet", "wallet_credit", 7000, 0.92, 30, 12),
        ("microfinance", "personal_loan", 14000, 0.80, 60, 18),
    ],
    "high": [
        ("private_loan", "private_loan", 18000, 1.0, 90, 12),
        ("wallet", "wallet_credit", 5000, 1.02, 60, 12),
        ("microfinance", "personal_loan", 12000, 0.95, 90, 18),
    ],
    "thin": [],
}

SEED_BORROWERS = [
    # name, dob, region, city, occupation, archetype
    ("Abebe Kebede", "1989-04-12", "Addis Ababa", "Bole", "Government employee", "excellent"),
    ("Tigist Alemu", "1994-09-03", "Addis Ababa", "Kirkos", "Merchant / trader", "good"),
    ("Dawit Bekele", "1985-01-27", "Oromia", "Adama", "Driver", "good"),
    ("Hanna Tesfaye", "1997-06-18", "Amhara", "Bahir Dar", "Teacher", "fair"),
    ("Mulugeta Girma", "1982-11-05", "Sidama", "Hawassa", "Farmer", "fair"),
    ("Selamawit Haile", "1991-02-22", "Tigray", "Mekelle", "Health worker", "excellent"),
    ("Yonas Tadesse", "1999-08-14", "Addis Ababa", "Yeka", "Private sector employee", "fair"),
    ("Meron Assefa", "1993-12-30", "Dire Dawa", "Dire Dawa", "Merchant / trader", "elevated"),
    ("Bekele Daba", "1978-07-09", "Oromia", "Jimma", "Farmer", "elevated"),
    ("Chaltu Tolera", "1996-03-21", "Oromia", "Nekemte", "Daily laborer", "high"),
    ("Fikru Lemma", "1988-10-02", "Amhara", "Gondar", "Driver", "high"),
    ("Genet Wolde", "2000-05-16", "Addis Ababa", "Lideta", "Student", "thin"),
]

PHONE_PREFIXES = ["911", "912", "922", "930", "935", "940", "947", "955"]

# Demo businesses: (owner index, name, tin, license, sector, established, revenue/mo, employees, city, region, archetype)
SEED_BUSINESSES = [
    (0, "Abebe Trading PLC", "0012345678", "AA/TR/2019/0451", "wholesale", 2016, 320000, 8, "Addis Ababa", "Addis Ababa", "good"),
    (1, "Tigist Spice House", "0023456789", "AA/RT/2021/1182", "retail", 2021, 120000, 4, "Addis Ababa", "Addis Ababa", "fair"),
    (2, "Dawit Freight Services", "0034567890", "OR/TX/2018/0037", "transport", 2018, 260000, 6, "Adama", "Oromia", "good"),
    (6, "Yonas Digital Hub", "0045678901", "AA/TX/2023/0912", "tech", 2023, 90000, 3, "Addis Ababa", "Addis Ababa", "thin"),
    (7, "Meron Cosmetics Shop", "0056789012", "DD/RT/2020/0248", "retail", 2020, 70000, 2, "Dire Dawa", "Dire Dawa", "elevated"),
    (8, "Bekele Harvest Farm", "0067890123", "OR/AG/2015/0019", "agriculture", 2015, 180000, 12, "Jimma", "Oromia", "high"),
]

# business archetype → (lender_type, product, principal, utilization, dpd, term_months)
BUSINESS_PLANS = {
    "good": [
        ("commercial_bank", "business_line", 150000, 0.30, 0, 24),
        ("microfinance", "group_loan", 80000, 0.40, 0, 24),
    ],
    "fair": [
        ("microfinance", "group_loan", 60000, 0.65, 30, 24),
        ("wallet", "working_capital", 25000, 0.55, 0, 18),
    ],
    "elevated": [
        ("private_loan", "private_loan", 45000, 0.85, 60, 12),
        ("microfinance", "group_loan", 30000, 0.80, 30, 18),
    ],
    "high": [
        ("private_loan", "private_loan", 35000, 1.0, 90, 12),
        ("wallet", "working_capital", 15000, 0.95, 60, 12),
    ],
    "thin": [],
}


def luhn_check_digit(partial: str) -> str:
    """Given 11 digits, return the 12th digit so the whole number satisfies Luhn."""
    total = 0
    for i, ch in enumerate(reversed(partial)):
        d = ord(ch) - 48
        # in 12-digit number, partial digit at reversed index i sits at position i+1
        if (i + 1) % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def make_fin(rng) -> str:
    partial = "".join(str(rng.randint(0, 9)) for _ in range(11))
    return partial + luhn_check_digit(partial)


def seed():
    """(Re)create the demo dataset. Idempotent: wipes all tables first."""
    with db.write() as conn:
        for t in ("payment_events", "score_history", "consents", "data_requests", "accounts",
                  "businesses", "borrowers", "institutions", "audit_log", "rate_hits", "revoked_tokens",
                  "insurance_requests", "audit_seals", "login_events", "sms_messages", "assessments",
                  "photos", "reminder_prefs"):
            conn.execute(f"DELETE FROM {t}")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('borrowers','businesses','institutions','accounts','payment_events','score_history','audit_log','data_requests','login_events','sms_messages','assessments')")

    now = time.time()
    rng = random.Random(20261216)

    inst_ids = {}
    demo_keys = {}
    for name, lt in INSTITUTIONS:
        key = new_api_key()
        iid = run(
            "INSERT INTO institutions(name, lender_type, api_key_hash, api_key_last4, created_at) VALUES(?,?,?,?,?)",
            (name, lt, keyed_hash("eskor.apikey.v1", key), key[-4:], now - 86400 * 90),
        )
        inst_ids[name] = (iid, key, lt)
        demo_keys[name] = {"key": key, "lender_type": lt}
    # DEMO-ONLY: keep the seeded keys in the meta table so the local partner portal can
    # be demonstrated. A real deployment never stores plaintext keys (they are shown once).
    db.meta_set("demo_keys", pii.seal_meta(__import__("json").dumps(demo_keys), "demo_keys"))
    service.audit("system", "institutions.registered", {"count": len(inst_ids)})

    # group the registry by lender type so the seeded ledger spans many real institutions
    by_type = {}
    for n, t in INSTITUTIONS:
        by_type.setdefault(t, []).append(n)
    def pick_inst(lender: str) -> str:
        names = by_type.get(lender) or []
        return names[rng.randrange(len(names))] if names else INSTITUTIONS[0][0]

    for idx, (name, dob, region, city, occ, arch) in enumerate(SEED_BORROWERS):
        fin = make_fin(rng)
        phone = f"+251{PHONE_PREFIXES[idx % len(PHONE_PREFIXES)]}{rng.randint(100000, 999999)}"
        fin_bi = blind_index(fin)
        bid = run(
            "INSERT INTO borrowers(fin_bi, fin_enc, full_name, date_of_birth, phone_enc, region, city, occupation,"
            " consent_score, consent_offers, consent_data_share, consent_at, consent_version, pin_hash, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (fin_bi, pii.seal_fin(fin, fin_bi), pii.seal_name(name, fin_bi), pii.seal_dob(dob, fin_bi),
             pii.seal_phone(phone, fin_bi), region, city, occ,
             1, 1, 1, now - 86400 * 30, "v1.0", None, now - 86400 * (60 - idx * 2)),
        )
        # pin for demo borrower Abebe: 1234
        if idx == 0:
            from .security import hash_pin
            run("UPDATE borrowers SET pin_hash=? WHERE id=?", (hash_pin("1234"), bid))
        # DEMO: every seeded borrower already has a Fayda eKYC portrait on record
        # (this is what "fetch photo from Fayda" returns for them)
        try:
            brow = q1("SELECT * FROM borrowers WHERE id=?", (bid,))
            service.fayda_pull_photo(brow)
        except Exception as e:
            print("photo seed error:", e)

        plan = ARCHETYPES[arch]
        for (lender, product, principal, utilization, dpd, term) in plan:
            iname = pick_inst(lender)
            iid, _key, _lt = inst_ids[iname]
            rate = scoring.INDICATIVE_RATES[lender] / 100.0
            if product in scoring.REVOLVING:
                installment = int(principal * 0.05)
            else:
                installment = int(principal * (1 + rate * term / 12) / term)
            days_open = rng.randint(240, 1500) if arch in ("excellent", "good") else rng.randint(120, 720)
            if product in scoring.REVOLVING:
                balance = int(principal * utilization)
            else:
                # remaining balance consistent with time elapsed
                paid_months = min(term, max(0, days_open // 30 * 0.8))
                balance = max(0, int(principal * (1 - paid_months / term) * rng.uniform(0.85, 1.0)))
            on_time = {0: 1.0, 30: 0.92, 60: 0.80, 90: 0.68}[dpd] * rng.uniform(0.96, 1.0)
            on_time = min(1.0, on_time) if dpd else 1.0
            aid = run(
                "INSERT INTO accounts(borrower_id, institution_id, lender_name, lender_type, product, principal,"
                " balance, installment, term_months, opened_at, status, worst_dpd, days_since_open, on_time_rate)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (bid, iid, iname, lender, product, principal, balance, installment, term,
                 now - days_open * 86400, "active", dpd, days_open, on_time),
            )
            # historical events across the life of the account
            n_events = rng.randint(4, 9)
            per = max(86400, min(12 * 86400, days_open * 86400 / (n_events + 1)))
            late_slots = set()
            if dpd:
                late_slots = {rng.randint(0, n_events - 1) for _ in range(1 + (1 if dpd >= 60 else 0))}
            for k in range(n_events):
                ts = now - (n_events - k) * per - rng.uniform(0, per * 0.3)
                if ts > now:
                    continue
                if k in late_slots:
                    run("INSERT INTO payment_events(borrower_id, account_id, ts, kind, amount, dpd, institution_id)"
                        " VALUES(?,?,?,?,?,?,?)",
                        (bid, aid, ts, "late", installment, dpd, iid))
                else:
                    run("INSERT INTO payment_events(borrower_id, account_id, ts, kind, amount, dpd, institution_id)"
                        " VALUES(?,?,?,?,?,?,?)",
                        (bid, aid, ts, "on_time", installment, 0, iid))
        try:
            service.ensure_due_dates(bid)
        except Exception as e:
            print("due date seed error:", e)
        res = service.record_score(bid, reason="seed")
        # DEMO: seed a short synthetic score history (last ~30h) so sparklines are populated
        cur = max(3, res["score"] - rng.randint(2, 7))
        for k in range(6, 0, -1):
            cur = max(3, min(100, cur + rng.randint(-2, 3)))
            run("INSERT INTO score_history(borrower_id, ts, score) VALUES(?,?,?)",
                (bid, now - k * 5 * 3600 - 60, cur))
        service.audit("system", "borrower.onboarded", {
            "borrower_id": bid, "fayda_verified": True, "initial_score": res["score"],
        })

    # ---------------- seed businesses (business owners: Fayda owner + TIN + licence) ----------------
    for (owner_idx, bname, tin, lic, sector, est, revenue, emp, bcity, bregion, barch) in SEED_BUSINESSES:
        owner = q1("SELECT id FROM borrowers ORDER BY id LIMIT 1 OFFSET ?", (owner_idx,))
        if not owner:
            continue
        owid = owner["id"]
        tin_bi = pii.tin_blind_index(tin)
        bzid = run(
            "INSERT INTO businesses(owner_id, name, tin, tin_bi, license_no, sector, established_year,"
            " monthly_revenue, employees, city, region, created_at, status)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (owid, pii.seal_biz_name(bname, tin_bi), pii.seal_tin(tin, tin_bi), tin_bi,
             pii.seal_licence(lic, tin_bi), sector, est, revenue, emp, bcity, bregion,
             now - 86400 * 90, "active"),
        )
        try:
            logo_b, logo_m = service.business_logo(bname, sector)
            service.set_photo("business", bzid, logo_b, logo_m, src="upload")
        except Exception as e:
            print("logo seed error:", e)
        for (lender, product, principal, utilization, dpd, term) in BUSINESS_PLANS[barch]:
            iname = pick_inst(lender)
            iid, _key, _lt = inst_ids[iname]
            rate = scoring.INDICATIVE_RATES[lender] / 100.0
            if product in biz_scoring.REVOLVING:
                installment = int(principal * 0.05)
            else:
                installment = int(principal * (1 + rate * term / 12) / term)
            days_open = rng.randint(180, 1100) if barch == "good" else rng.randint(120, 700)
            if product in biz_scoring.REVOLVING:
                balance = int(principal * utilization)
            else:
                paid_months = min(term, max(0, days_open // 30 * 0.75))
                balance = max(0, int(principal * (1 - paid_months / term) * rng.uniform(0.85, 1.0)))
            on_time = {0: 1.0, 30: 0.92, 60: 0.80, 90: 0.68}[dpd] * rng.uniform(0.96, 1.0)
            on_time = min(1.0, on_time) if dpd else 1.0
            aid = run(
                "INSERT INTO accounts(borrower_id, business_id, institution_id, lender_name, lender_type, product,"
                " principal, balance, installment, term_months, opened_at, status, worst_dpd, days_since_open, on_time_rate)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (owid, bzid, iid, iname, lender, product, principal, balance, installment, term,
                 now - days_open * 86400, "active", dpd, days_open, on_time),
            )
            n_events = rng.randint(4, 8)
            per = max(86400, min(10 * 86400, days_open * 86400 / (n_events + 1)))
            late_slots = {rng.randint(0, n_events - 1) for _ in range((1 if dpd else 0) + (1 if dpd >= 60 else 0))}
            for k in range(n_events):
                ts = now - (n_events - k) * per - rng.uniform(0, per * 0.3)
                if ts > now:
                    continue
                if k in late_slots:
                    run("INSERT INTO payment_events(borrower_id, business_id, account_id, ts, kind, amount, dpd, institution_id)"
                        " VALUES(?,?,?,?,?,?,?,?)", (owid, bzid, aid, ts, "late", installment, dpd, iid))
                else:
                    run("INSERT INTO payment_events(borrower_id, business_id, account_id, ts, kind, amount, dpd, institution_id)"
                        " VALUES(?,?,?,?,?,?,?,?)", (owid, bzid, aid, ts, "on_time", installment, 0, iid))
        res = service.record_business_score(bzid, reason="seed")
        cur = max(3, res["score"] - rng.randint(2, 6))
        for k in range(5, 0, -1):
            cur = max(3, min(100, cur + rng.randint(-2, 3)))
            run("INSERT INTO score_history(borrower_id, business_id, ts, score) VALUES(?,?,?,?)",
                (owid, bzid, now - k * 5 * 3600 - 60, cur))
        service.audit("system", "business.registered", {
            "business_id": bzid, "owner_id": owid, "tin_last4": tin[-4:],
            "license_verified": True, "initial_score": res["score"], "fayda_owner": owid,
        })

    db.meta_set("seeded_at", time.time())
    db.meta_set("last_tick", time.time())
    return {"borrowers": len(SEED_BORROWERS), "institutions": len(INSTITUTIONS)}


# ------------------------------------------------------------------ live tick

def tick():
    """One simulated second of financial life. Returns per-borrower score deltas."""
    now = time.time()
    borrowers = q("SELECT * FROM borrowers WHERE status='active'")
    moved = []
    total_events = 0

    for b in borrowers:
        bid = b["id"]
        accounts = q("SELECT * FROM accounts WHERE borrower_id=? AND status='active' AND business_id IS NULL", (bid,))
        if not accounts:
            # thin-file: occasionally apply a starter wallet application → becomes an account
            if RNG.random() < 0.004:
                inst = q1("SELECT * FROM institutions WHERE lender_type='wallet' LIMIT 1")
                if inst:
                    principal, term = 5000, 12
                    aid = run(
                        "INSERT INTO accounts(borrower_id, institution_id, lender_name, lender_type, product, principal,"
                        " balance, installment, term_months, opened_at, status, worst_dpd, days_since_open, on_time_rate)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (bid, inst["id"], inst["name"], "wallet", "wallet_credit", principal, int(principal * 0.4),
                         int(principal * 0.09), term, now, "active", 0, 0, 1.0),
                    )
                    run("INSERT INTO payment_events(borrower_id, account_id, ts, kind, amount, dpd, institution_id)"
                        " VALUES(?,?,?,?,?,?,?)",
                        (bid, aid, now, "on_time", int(principal * 0.09), 0, inst["id"]))
                    total_events += 1
                    service.audit(inst["name"], "account.opened", {"borrower_id": bid, "product": "wallet_credit"})
            continue

        for a in accounts:
            if RNG.random() >= 0.012:
                continue
            acc = dict(a)
            inst = q1("SELECT * FROM institutions WHERE id=?", (acc["institution_id"],)) if acc["institution_id"] else None
            actor = inst["name"] if inst else acc["lender_name"]
            roll = RNG.random()
            if roll < 0.60:
                # on-time payment: pay installment, shrink balance, heal history
                amount = acc["installment"] if acc["product"] not in scoring.REVOLVING else max(100, int(acc["balance"] * 0.06))
                new_balance = max(0, acc["balance"] - amount)
                run("INSERT INTO payment_events(borrower_id, account_id, ts, kind, amount, dpd, institution_id)"
                    " VALUES(?,?,?,?,?,?,?)", (bid, acc["id"], now, "on_time", amount, 0, acc["institution_id"]))
                # on-time conduct heals the DPD ladder one rung at a time (90→60→30→0)
                healed_dpd = int(acc["worst_dpd"])
                if healed_dpd > 0 and RNG.random() < 0.18:
                    healed_dpd = {90: 60, 60: 30, 30: 0}.get(healed_dpd, max(0, healed_dpd - 30))
                if acc["product"] not in scoring.REVOLVING and new_balance == 0 and RNG.random() < 0.25:
                    run("UPDATE accounts SET balance=0, status='closed', on_time_rate=? WHERE id=?",
                        (min(1.0, acc["on_time_rate"] + 0.02), acc["id"]))
                    # closed account: reopen a follow-on loan so history keeps flowing
                    if RNG.random() < 0.8:
                        principal = int(acc["principal"] * RNG.uniform(0.8, 1.3))
                        term = RNG.choice([12, 18, 24])
                        run(
                            "INSERT INTO accounts(borrower_id, institution_id, lender_name, lender_type, product, principal,"
                            " balance, installment, term_months, opened_at, status, worst_dpd, days_since_open, on_time_rate)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (bid, acc["institution_id"], acc["lender_name"], acc["lender_type"], acc["product"],
                             principal, principal, int(principal / term * 1.12), term, now, "active", 0, 0,
                             acc["on_time_rate"]),
                        )
                    service.audit(actor, "account.closed", {"borrower_id": bid, "account_id": acc["id"], "paid_in_full": True})
                else:
                    run("UPDATE accounts SET balance=?, days_since_open=?, on_time_rate=?, worst_dpd=? WHERE id=?",
                        (new_balance, acc["days_since_open"] + 1, min(1.0, acc["on_time_rate"] + 0.012), healed_dpd, acc["id"]))
                total_events += 1

            elif roll < 0.68:
                # utilization movement: draw or repay revolving credit
                if acc["product"] in scoring.REVOLVING:
                    delta = int(acc["balance"] * RNG.uniform(-0.10, 0.12))
                    new_balance = max(0, min(int(acc["principal"] * 1.05), acc["balance"] + delta))
                    run("UPDATE accounts SET balance=? WHERE id=?", (new_balance, acc["id"]))
                    total_events += 1

            elif roll < 0.72:
                # missed installment → arrears signal (dpd ladder)
                dpd = RNG.choice([30, 30, 60, 90])
                run("INSERT INTO payment_events(borrower_id, account_id, ts, kind, amount, dpd, institution_id)"
                    " VALUES(?,?,?,?,?,?,?)", (bid, acc["id"], now, "late", acc["installment"], dpd, acc["institution_id"]))
                new_otr = max(0.0, acc["on_time_rate"] - RNG.uniform(0.03, 0.09))
                run("UPDATE accounts SET worst_dpd=MAX(worst_dpd, ?), on_time_rate=? WHERE id=?",
                    (dpd, new_otr, acc["id"]))
                total_events += 1

        # recompute & persist
        prev = q1("SELECT score, ts FROM score_history WHERE borrower_id=? AND business_id IS NULL ORDER BY ts DESC LIMIT 1", (bid,))
        res = service.record_score(bid, reason="live signal")
        if prev and prev["score"] != res["score"]:
            moved.append({"borrower_id": bid, "from": prev["score"], "to": res["score"]})

    # ---------------- businesses: same live treatment, separate ledger ----------------
    for bz in q("SELECT * FROM businesses WHERE status='active'"):
        bzid = bz["id"]
        owner_id = bz["owner_id"]
        accounts = q("SELECT * FROM accounts WHERE business_id=? AND status='active'", (bzid,))
        for a in accounts:
            if RNG.random() >= 0.011:
                continue
            acc = dict(a)
            inst = q1("SELECT * FROM institutions WHERE id=?", (acc["institution_id"],)) if acc["institution_id"] else None
            actor = inst["name"] if inst else acc["lender_name"]
            roll = RNG.random()
            if roll < 0.62:
                amount = acc["installment"] if acc["product"] not in biz_scoring.REVOLVING else max(500, int(acc["balance"] * 0.06))
                new_balance = max(0, acc["balance"] - amount)
                run("INSERT INTO payment_events(borrower_id, business_id, account_id, ts, kind, amount, dpd, institution_id)"
                    " VALUES(?,?,?,?,?,?,?,?)", (owner_id, bzid, acc["id"], now, "on_time", amount, 0, acc["institution_id"]))
                healed_dpd = int(acc["worst_dpd"])
                if healed_dpd > 0 and RNG.random() < 0.18:
                    healed_dpd = {90: 60, 60: 30, 30: 0}.get(healed_dpd, max(0, healed_dpd - 30))
                if acc["product"] not in biz_scoring.REVOLVING and new_balance == 0 and RNG.random() < 0.25:
                    run("UPDATE accounts SET balance=0, status='closed', on_time_rate=? WHERE id=?",
                        (min(1.0, acc["on_time_rate"] + 0.02), acc["id"]))
                    if RNG.random() < 0.8:
                        principal = int(acc["principal"] * RNG.uniform(0.8, 1.25))
                        term = RNG.choice([12, 18, 24])
                        run(
                            "INSERT INTO accounts(borrower_id, business_id, institution_id, lender_name, lender_type, product,"
                            " principal, balance, installment, term_months, opened_at, status, worst_dpd, days_since_open, on_time_rate)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (owner_id, bzid, acc["institution_id"], acc["lender_name"], acc["lender_type"], acc["product"],
                             principal, principal, int(principal / term * 1.12), term, now, "active", 0, 0,
                             acc["on_time_rate"]),
                        )
                    service.audit(actor, "business.account.closed", {"business_id": bzid, "account_id": acc["id"], "paid_in_full": True})
                else:
                    run("UPDATE accounts SET balance=?, days_since_open=?, on_time_rate=?, worst_dpd=? WHERE id=?",
                        (new_balance, acc["days_since_open"] + 1, min(1.0, acc["on_time_rate"] + 0.012), healed_dpd, acc["id"]))
                total_events += 1
            elif roll < 0.70:
                if acc["product"] in biz_scoring.REVOLVING:
                    delta = int(acc["balance"] * RNG.uniform(-0.10, 0.12))
                    new_balance = max(0, min(int(acc["principal"] * 1.05), acc["balance"] + delta))
                    run("UPDATE accounts SET balance=? WHERE id=?", (new_balance, acc["id"]))
                    total_events += 1
            elif roll < 0.73:
                dpd = RNG.choice([30, 30, 60, 90])
                run("INSERT INTO payment_events(borrower_id, business_id, account_id, ts, kind, amount, dpd, institution_id)"
                    " VALUES(?,?,?,?,?,?,?,?)", (owner_id, bzid, acc["id"], now, "late", acc["installment"], dpd, acc["institution_id"]))
                new_otr = max(0.0, acc["on_time_rate"] - RNG.uniform(0.03, 0.09))
                run("UPDATE accounts SET worst_dpd=MAX(worst_dpd, ?), on_time_rate=? WHERE id=?",
                    (dpd, new_otr, acc["id"]))
                total_events += 1
        prev = q1("SELECT score, ts FROM score_history WHERE business_id=? ORDER BY ts DESC LIMIT 1", (bzid,))
        res = service.record_business_score(bzid, reason="live signal")
        if prev and prev["score"] != res["score"]:
            moved.append({"business_id": bzid, "from": prev["score"], "to": res["score"]})

    # keep the history table bounded
    run("DELETE FROM score_history WHERE ts < ? AND id NOT IN ("
        " SELECT MAX(id) FROM score_history GROUP BY borrower_id)", (now - 7 * 86400,))
    # bound the event ledger: keep everyone's most recent 300 signals
    run("DELETE FROM payment_events WHERE id NOT IN ("
        " SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY borrower_id ORDER BY ts DESC) AS rn"
        " FROM payment_events) WHERE rn <= 300)")

    # repayment calendar: roll past due dates forward, then queue due-date SMS reminders
    # (this is the "reminder text before the due date" engine — one message per installment due date)
    try:
        service.roll_past_due_dates()
        rem = service.queue_due_reminders(now)
    except Exception as e:  # never let the loop die
        print("reminder sweep error:", e)
        rem = {"queued": 0, "sent": 0}

    db.meta_set("last_tick", now)
    return {"events": total_events, "moved": moved, "reminders": rem, "ts": now}
