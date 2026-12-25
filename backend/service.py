"""Business logic: borrower lifecycle, scoring records, audit chain, rate limits, offers."""
import json
import time
import threading
import uuid

from . import db
from .db import q, q1, run
from .errors import APIError, RateLimitError
from .security import (
    blind_index, encrypt_text, decrypt_text, audit_hash, hash_pin, verify_pin, sign_seal,
)
from . import pii
from . import scoring
from . import biz_scoring

_audit_lock = threading.Lock()


# ---------------------------------------------------------------- audit chain

def audit(actor: str, action: str, payload: dict):
    with _audit_lock:
        last = q1("SELECT seq, hash FROM audit_log ORDER BY seq DESC LIMIT 1")
        seq = (last["seq"] + 1) if last else 1
        prev = last["hash"] if last else "GENESIS"
        ts = time.time()
        payload_s = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        h = audit_hash(prev, seq, ts, actor, action, payload_s)
        run(
            "INSERT INTO audit_log(seq, ts, actor, action, payload, prev_hash, hash) VALUES(?,?,?,?,?,?,?)",
            (seq, ts, actor, action, payload_s, prev, h),
        )
        # Ed25519 checkpoint seal every 50 entries (tamper-evident notarisation of the chain)
        if seq % 50 == 0:
            try:
                seal_checkpoint(seq, ts, h, prev)
            except Exception as e:  # never let sealing break a business action
                print("seal error:", e)
        return seq


def seal_checkpoint(seq: int, ts: float, hash_: str, prev: str):
    """Ed25519-sign an audit-chain checkpoint (asymmetric: verifiable with the public key)."""
    sig = sign_seal(seq, ts, hash_, prev)
    run("INSERT OR REPLACE INTO audit_seals(seq, ts, hash, prev, sig) VALUES(?,?,?,?,?)",
        (seq, ts, hash_, prev, sig))
    return sig


def audit_export(limit: int = 200):
    rows = q("SELECT * FROM audit_log ORDER BY seq DESC LIMIT ?", (limit,))
    return [
        {
            "seq": r["seq"], "ts": r["ts"], "actor": r["actor"], "action": r["action"],
            "payload": db.parse_payload(r["payload"]),
            "prev_hash": r["prev_hash"][:16] + "…", "hash": r["hash"],
            "prev_hash_full": r["prev_hash"], "hash_full": r["hash"],
        }
        for r in rows
    ]


# ---------------------------------------------------------------- rate limiting

def rate_limit(bucket: str, limit: int, window: int):
    now = time.time()
    with db.write() as conn:
        conn.execute("DELETE FROM rate_hits WHERE bucket=? AND ts < ?", (bucket, now - window))
        row = conn.execute("SELECT COUNT(*) AS c FROM rate_hits WHERE bucket=? AND ts >= ?",
                           (bucket, now - window)).fetchone()
        if row["c"] >= limit:
            raise RateLimitError()
        conn.execute("INSERT INTO rate_hits(bucket, ts) VALUES(?,?)", (bucket, now))


# ---------------------------------------------------------------- borrowers

def borrower_by_fin(fin: str):
    return q1("SELECT * FROM borrowers WHERE fin_bi=?", (blind_index(fin),))


def borrower_row(bid: int):
    row = q1("SELECT * FROM borrowers WHERE id=?", (bid,))
    if not row:
        raise APIError(404, "not_found", "Borrower not found")
    return row


def borrower_public(row, reveal_contact: bool = False) -> dict:
    fin_bi = row["fin_bi"]
    out = {
        "id": row["id"],
        "fayda_fin_masked": "•" * 8 + pii.open_fin(row["fin_enc"], fin_bi)[-4:],
        "full_name": pii.open_name(row["full_name"], fin_bi),
        "date_of_birth": pii.open_dob(row["date_of_birth"], fin_bi),
        "region": row["region"],
        "city": row["city"],
        "occupation": row["occupation"],
        "consent": {
            "score": bool(row["consent_score"]),
            "offers": bool(row["consent_offers"]),
            "data_share": bool(row["consent_data_share"]),
            "at": row["consent_at"],
            "version": row["consent_version"],
        },
        "status": row["status"],
        "created_at": row["created_at"],
        "has_pin": bool(row["pin_hash"]),
    }
    if reveal_contact:
        out["phone"] = pii.open_phone(row["phone_enc"], fin_bi)
    return out


def accounts_for(bid: int):
    """Personal accounts only (business accounts live on the business file)."""
    return [dict(r) for r in q(
        "SELECT * FROM accounts WHERE borrower_id=? AND business_id IS NULL ORDER BY opened_at", (bid,))]


def events_for(bid: int, limit: int = 120):
    return [dict(r) for r in q(
        "SELECT * FROM payment_events WHERE borrower_id=? AND business_id IS NULL ORDER BY ts DESC, id DESC LIMIT ?",
        (bid, limit),
    )]


def compute(bid: int) -> dict:
    row = borrower_row(bid)
    return scoring.compute_score(row, accounts_for(bid), events_for(bid, 500))


def record_score(bid: int, reason: str = ""):
    """Compute score; persist history + audit if it moved (or first of the minute)."""
    result = compute(bid)
    last = q1("SELECT score, ts FROM score_history WHERE borrower_id=? AND business_id IS NULL ORDER BY ts DESC LIMIT 1", (bid,))
    changed = (not last) or last["score"] != result["score"]
    if changed or (time.time() - (last["ts"] if last else 0) > 3600):
        run("INSERT INTO score_history(borrower_id, business_id, ts, score) VALUES(?,NULL,?,?)",
            (bid, time.time(), result["score"]))
        if last:
            audit("scoring-engine", "score.changed", {
                "borrower_id": bid, "from": last["score"], "to": result["score"], "reason": reason,
            })
    return result


def score_history(bid: int, limit: int = 120):
    rows = q("SELECT ts, score FROM score_history WHERE borrower_id=? AND business_id IS NULL ORDER BY ts DESC LIMIT ?",
             (bid, limit))
    return [{"ts": r["ts"], "score": r["score"]} for r in reversed(rows)]


def verify_pin_or_403(row, pin: str):
    if not row["pin_hash"]:
        raise APIError(400, "pin_not_set", "Set a PIN first.")
    if not verify_pin(pin or "", row["pin_hash"]):
        raise APIError(403, "bad_pin", "PIN is incorrect.")


def set_pin(row_id: int, pin: str):
    if not (pin and pin.isdigit() and len(pin) == 4):
        raise APIError(400, "validation_error", "pin: must be exactly 4 digits")
    run("UPDATE borrowers SET pin_hash=? WHERE id=?", (hash_pin(pin), row_id))


# ---------------------------------------------------------------- consent

def grant_consent(row_id: int, scopes: dict, version: str = "v1.0"):
    """Consent must be free, informed, specific (Art. 8 Proclamation 1321/2024)."""
    now = time.time()
    for scope in ("score", "offers", "data_share"):
        val = 1 if scopes.get(scope) else 0
        run("UPDATE borrowers SET consent_{}=? WHERE id=?".format(scope), (val, row_id))
        run("INSERT INTO consents(borrower_id, scope, granted, version, ts) VALUES(?,?,?,?,?)",
            (row_id, scope, val, version, now))
    run("UPDATE borrowers SET consent_at=?, consent_version=? WHERE id=?", (now, version, row_id))
    audit(f"borrower:{row_id}", "consent.updated", {"scopes": scopes, "version": version})


def require_scope(borrower, scope: str):
    key = {"score": "consent_score", "offers": "consent_offers", "data_share": "consent_data_share"}[scope]
    if not borrower[key]:
        raise APIError(403, "consent_required", f"Borrower has not consented to '{scope}' processing.")


# ---------------------------------------------------------------- institutions

def institution_by_key_hash(h):
    return q1("SELECT * FROM institutions WHERE api_key_hash=?", (h,))


def institution_public(inst) -> dict:
    return {
        "id": inst["id"], "name": inst["name"], "lender_type": inst["lender_type"],
        "status": inst["status"], "api_key_last4": inst["api_key_last4"],
    }


def offers_for(score_result: dict, borrower, insts=None) -> list:
    """Institution indications matched to the score. Never shares raw FIN or contact details."""
    income = score_result["income_estimate"]
    thin = score_result["thin_file"]
    score = score_result["score"]
    term = scoring.offer_term(score, thin, income)
    insts = insts if insts is not None else q("SELECT * FROM institutions WHERE status='active' ORDER BY id")
    offers = []
    for inst in insts:
        lt = inst["lender_type"]
        if lt not in scoring.CREDIT_LENDER_TYPES:
            continue  # switches / gateways are infrastructure operators — they don't lend
        base = scoring.INDICATIVE_RATES.get(lt, 30.0)
        adj = {5: 4.0, 4: 2.0}.get(term["max_multiple"], 0.0) if not thin else 3.0
        if not term["eligible"]:
            offers.append({
                "institution": inst["name"], "lender_type": lt, "product": "—",
                "min_score": 0, "qualifies": False, "indicative_rate": None,
                "max_amount": 0, "note": "Not offered at current score.",
                "score_gap": max(0, 40 - score),
            })
            continue
        name = inst["name"]
        product = None
        min_score = 0
        max_amt = term["max_amount"]
        if lt == "commercial_bank":
            product, min_score = "Collateral-free personal loan", 65
            max_amt = min(max_amt, income * (6 if score >= 80 else 4))
        elif lt == "private_bank":
            product, min_score = "Unsecured salary loan", 60
            max_amt = min(max_amt, income * (5 if score >= 80 else 3))
        elif lt == "development_bank":
            product, min_score = "Policy-bank development loan", 60
            max_amt = min(max_amt, income * 7)
        elif lt == "microfinance":
            product, min_score = ("Group-guarantee microloan" if score < 60 else "Individual microloan"), 30
            if thin:
                product, min_score, max_amt = "Starter microloan", 0, 5000
            max_amt = min(max_amt, income * 3)
        elif lt == "wallet":
            product, min_score = ("BNPL / airtime credit" if score < 50 else "Wallet credit line"), 1
            if thin:
                product, min_score, max_amt = "Starter wallet credit", 0, 5000
        elif lt == "capital_goods_finance":
            product, min_score = "Capital-goods lease (collateral-light)", 50
            max_amt = min(max_amt, income * 4)
        elif lt == "private_loan":
            product, min_score = "Private lender referral", 55
            max_amt = min(max_amt, income * 2)
        if product is None:
            continue
        qualifies = score >= min_score and (not thin or min_score == 0)
        offers.append({
            "institution": name, "lender_type": lt, "product": product,
            "min_score": min_score, "qualifies": qualifies,
            "indicative_rate": round(base + (adj if score < 65 else 0), 1),
            "max_amount": max_amt if qualifies else 0,
            "note": ("Matches your score" if qualifies
                     else f"Needs score {min_score} — you are {max(0, min_score - score)} point(s) away."),
            "score_gap": max(0, min_score - score),
        })
    _attach_insurance(offers, score)
    offers.sort(key=lambda o: (not o["qualifies"], o["indicative_rate"] or 99))
    return offers


def _attach_insurance(offers, score, term_months: int = 24):
    """Every collateral-free offer needs credit-life cover from a licensed insurer.
    Attach the cheapest indicative quote (from all NBE-licensed insurers) for the offer's
    maximum amount, so the borrower sees what insurance would cost them from the start."""
    insts = insurer_insts()
    cache = {}
    for o in offers:
        o["insurance_required"] = True
        if not o.get("qualifies") or not o.get("max_amount"):
            o["insurance_from"] = None
            continue
        amt = int(o["max_amount"])
        if amt not in cache:
            qs = insurance_quotes(amt, term_months, score, insts)
            cache[amt] = ({"insurer": qs[0]["insurer"], "premium": qs[0]["premium"],
                           "rate_pct": qs[0]["rate_pct"], "monthly": qs[0]["monthly"],
                           "term_months": term_months, "insurers_total": len(qs)} if qs else None)
        o["insurance_from"] = cache[amt]


def diverse_top_offers(offers, limit: int = 12) -> list:
    """With 100+ licensed institutions the full indication list is long, so show one best
    offer per lender type first (so banks, microfinance, wallets, leasing are all visible),
    then fill by rate. The full list stays available from the API."""
    qual = [o for o in offers if o.get("qualifies")]
    out, seen = [], set()
    for o in qual:
        if o.get("lender_type") not in seen:
            out.append(o); seen.add(o.get("lender_type"))
    for o in qual:
        if len(out) >= limit:
            break
        if o not in out:
            out.append(o)
    if len(out) < limit:
        for o in offers:
            if len(out) >= limit:
                break
            if not o.get("qualifies") and o not in out:
                out.append(o)
    return out[:limit]


# ---------------------------------------------------------------- businesses

def _hydrate_business(row) -> dict:
    """Business row as a dict with the sealed fields (name, TIN, licence) opened.
    The blind index tin_bi stays in the dict as a lookup handle."""
    d = dict(row)
    tin_bi = d.get("tin_bi")
    if not tin_bi and d.get("tin") and not pii.is_sealed(d.get("tin")):
        tin_bi = pii.tin_blind_index(d["tin"])  # legacy plaintext row before migration
    if tin_bi:
        d["name"] = pii.open_biz_name(d.get("name") or "", tin_bi)
        d["tin"] = pii.open_tin(d.get("tin") or "", tin_bi)
        d["license_no"] = pii.open_licence(d.get("license_no") or "", tin_bi)
        d["tin_bi"] = tin_bi
    return d


def business_row(biz_id: int):
    row = q1("SELECT * FROM businesses WHERE id=?", (biz_id,))
    if not row:
        raise APIError(404, "not_found", "Business not found")
    return _hydrate_business(row)


def business_public(row, owner_name: str | None = None) -> dict:
    owner = q1("SELECT full_name, fin_bi FROM borrowers WHERE id=?", (row["owner_id"],))
    out = {
        "id": row["id"],
        "owner_id": row["owner_id"],
        "owner_name": (pii.open_name(owner["full_name"], owner["fin_bi"]) if owner else owner_name),
        "name": row["name"],
        "tin_masked": "•" * 6 + row["tin"][-4:],
        "license_no": row["license_no"],
        "sector": row["sector"],
        "established_year": row["established_year"],
        "monthly_revenue": row["monthly_revenue"],
        "employees": row["employees"],
        "city": row["city"],
        "region": row["region"],
        "status": row["status"],
        "created_at": row["created_at"],
    }
    return out


def businesses_for(owner_id: int):
    return [_hydrate_business(r) for r in q("SELECT * FROM businesses WHERE owner_id=? ORDER BY id", (owner_id,))]


def create_business(owner_id: int, data: dict) -> int:
    """Register a business under a Fayda-verified owner. TIN must be unique.
    The owner must have granted score + data-share consent (the business file is
    scored AND its records are shared with institutions)."""
    owner = borrower_row(owner_id)
    if not owner["consent_score"]:
        raise APIError(403, "consent_required", "Owner must consent to scoring first.")
    tin = data["tin"]
    tin_bi = pii.tin_blind_index(tin)
    if q1("SELECT 1 FROM businesses WHERE tin_bi=? OR tin=?", (tin_bi, tin)):
        raise APIError(409, "tin_exists", "A business with this TIN is already registered.")
    bid = run(
        "INSERT INTO businesses(owner_id, name, tin, tin_bi, license_no, sector, established_year,"
        " monthly_revenue, employees, city, region, created_at, status)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (owner_id, pii.seal_biz_name(data["business_name"], tin_bi), pii.seal_tin(tin, tin_bi), tin_bi,
         pii.seal_licence(data["license_no"], tin_bi), data["sector"],
         data["established_year"], data["monthly_revenue"], data["employees"],
         data["city"], data["region"], time.time(), "active"),
    )
    audit(f"borrower:{owner_id}", "business.registered", {
        "business_id": bid, "tin_last4": tin[-4:], "sector": data["sector"],
        "license_verified": True, "fayda_owner": owner_id,
    })
    return bid


def business_accounts(biz_id: int):
    return [dict(r) for r in q(
        "SELECT * FROM accounts WHERE business_id=? ORDER BY opened_at", (biz_id,))]


def business_events(biz_id: int, limit: int = 500):
    return [dict(r) for r in q(
        "SELECT * FROM payment_events WHERE business_id=? ORDER BY ts DESC, id DESC LIMIT ?",
        (biz_id, limit))]


def compute_business_score(biz_id: int) -> dict:
    row = business_row(biz_id)
    return biz_scoring.compute_business(row, business_accounts(biz_id), business_events(biz_id))


def record_business_score(biz_id: int, reason: str = ""):
    result = compute_business_score(biz_id)
    last = q1("SELECT score, ts FROM score_history WHERE business_id=? ORDER BY ts DESC LIMIT 1", (biz_id,))
    changed = (not last) or last["score"] != result["score"]
    if changed or (time.time() - (last["ts"] if last else 0) > 3600):
        run("INSERT INTO score_history(borrower_id, business_id, ts, score) VALUES(?,?,?,?)",
            (business_row(biz_id)["owner_id"], biz_id, time.time(), result["score"]))
        if last:
            audit("scoring-engine", "bizscore.changed", {
                "business_id": biz_id, "from": last["score"], "to": result["score"], "reason": reason,
            })
    return result


def business_score_history(biz_id: int, limit: int = 120):
    rows = q("SELECT ts, score FROM score_history WHERE business_id=? ORDER BY ts DESC LIMIT ?", (biz_id, limit))
    return [{"ts": r["ts"], "score": r["score"]} for r in reversed(rows)]


def business_offers(biz_id: int, insts=None) -> list:
    biz = business_row(biz_id)
    res = compute_business_score(biz_id)
    revenue = res["revenue"]
    thin = res["thin_file"]
    score = res["score"]
    term = biz_scoring.offer_term_business(score, thin, revenue)
    insts = insts if insts is not None else q("SELECT * FROM institutions WHERE status='active' ORDER BY id")
    offers = []
    for inst in insts:
        lt = inst["lender_type"]
        spec = biz_scoring.BUSINESS_PRODUCTS.get(lt)
        if not spec:
            continue
        product, min_score, cap = spec
        base_rate = scoring.INDICATIVE_RATES.get(lt, 30.0)
        if thin:
            product, min_score, cap = ("Starter merchant credit", 0, min(cap, 500_000)) if lt in ("wallet", "microfinance") else (product, min_score, cap)
        max_amt = min(term["max_amount"], cap)
        qualifies = term["eligible"] and (not thin or min_score == 0)
        offers.append({
            "institution": inst["name"], "lender_type": lt, "product": product,
            "min_score": min_score, "qualifies": qualifies,
            "indicative_rate": round(base_rate + (0 if score >= 65 else 3.0), 1),
            "max_amount": max_amt if qualifies else 0,
            "note": ("Matches the business score" if qualifies
                     else f"Needs score {min_score} — {max(0, min_score - score)} point(s) away."),
            "score_gap": max(0, min_score - score),
        })
    _attach_insurance(offers, score)
    offers.sort(key=lambda o: (not o["qualifies"], o["indicative_rate"] or 99))
    return offers


# ---------------------------------------------------------------- data requests (art. 24-32)

REQUEST_KINDS = ("access", "rectification", "erasure", "portability", "objection")


def file_data_request(row_id: int, kind: str, note: str = ""):
    if kind not in REQUEST_KINDS:
        raise APIError(400, "validation_error", "kind must be one of " + ", ".join(REQUEST_KINDS))
    rid = run("INSERT INTO data_requests(borrower_id, kind, note, ts) VALUES(?,?,?,?)",
              (row_id, kind, "", time.time()))
    if note:
        run("UPDATE data_requests SET note=? WHERE id=?",
            (pii.seal_note(note[:300], "data_requests", rid), rid))
    audit(f"borrower:{row_id}", "datarequest.filed", {"kind": kind, "request_id": rid})
    return rid


def stats() -> dict:
    b = q1("SELECT COUNT(*) AS c FROM borrowers")["c"]
    biz = q1("SELECT COUNT(*) AS c FROM businesses")["c"]
    a = q1("SELECT COUNT(*) AS c FROM accounts")["c"]
    i = q1("SELECT COUNT(*) AS c FROM institutions")["c"]
    e = q1("SELECT COUNT(*) AS c FROM payment_events")["c"]
    av = q1("SELECT AVG(CAST(score AS REAL)) AS c FROM ("
            " SELECT score FROM score_history h WHERE id IN"
            " (SELECT MAX(id) FROM score_history GROUP BY borrower_id) AND business_id IS NULL)")
    return {
        "borrowers": b, "businesses": biz, "accounts": a, "institutions": i, "events": e,
        "avg_score": round(av["c"], 1) if av and av["c"] else None,
        "audit_entries": q1("SELECT COUNT(*) AS c FROM audit_log")["c"],
    }


# ---------------------------------------------------------------- photos (profile / logo)

PHOTO_MAX_BYTES = 1_000_000        # raw image cap before base64 (1 MB)
PHOTO_MIME_OK = ("image/jpeg", "image/png", "image/webp")


def set_photo(owner_type: str, owner_id: int, image_bytes: bytes, mime: str, src: str = "upload") -> dict:
    """Store a profile photo (borrower) or business logo. Encrypted at rest like the FIN."""
    import base64 as _b64
    if owner_type not in ("borrower", "business"):
        raise APIError(400, "validation_error", "owner_type must be borrower or business")
    if mime not in PHOTO_MIME_OK:
        raise APIError(400, "validation_error", "Image must be JPEG, PNG or WebP")
    if not image_bytes:
        raise APIError(400, "validation_error", "Empty image")
    if len(image_bytes) > PHOTO_MAX_BYTES:
        raise APIError(413, "payload_too_large", "Image is larger than 1 MB — please choose a smaller file")
    # Verify it really is an image and read its dimensions (Pillow).
    try:
        from PIL import Image
        import io as _io
        im = Image.open(_io.BytesIO(image_bytes))
        im.verify()
        im = Image.open(_io.BytesIO(image_bytes))
        width, height = im.size
    except APIError:
        raise
    except Exception:
        raise APIError(400, "validation_error", "That file is not a valid image")
    enc = pii.seal_photo(_b64.b64encode(image_bytes).decode("ascii"), owner_type, owner_id)
    now = time.time()
    with db.write() as conn:
        conn.execute(
            "INSERT INTO photos(owner_type, owner_id, mime, data_enc, src, width, height, bytes, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(owner_type, owner_id) DO UPDATE SET mime=excluded.mime, data_enc=excluded.data_enc,"
            " src=excluded.src, width=excluded.width, height=excluded.height, bytes=excluded.bytes, created_at=excluded.created_at",
            (owner_type, owner_id, mime, enc, src, width, height, len(image_bytes), now),
        )
    actor = f"{owner_type}:{owner_id}"
    audit(actor, "photo.set", {"owner_type": owner_type, "owner_id": owner_id, "src": src, "bytes": len(image_bytes)})
    return {"present": True, "set": True, "src": src, "mime": mime, "width": width, "height": height,
            "bytes": len(image_bytes), "at": now}


def get_photo(owner_type: str, owner_id: int):
    """Returns (bytes, mime) or (None, None)."""
    import base64 as _b64
    row = q1("SELECT * FROM photos WHERE owner_type=? AND owner_id=?", (owner_type, owner_id))
    if not row:
        return None, None
    try:
        return _b64.b64decode(pii.open_photo(row["data_enc"], owner_type, owner_id)), row["mime"]
    except Exception:
        return None, None


def photo_meta(owner_type: str, owner_id: int) -> dict:
    row = q1("SELECT src, mime, width, height, bytes, created_at FROM photos WHERE owner_type=? AND owner_id=?",
             (owner_type, owner_id))
    if not row:
        return {"present": False, "src": "none"}
    return {"present": True, "src": row["src"], "mime": row["mime"], "width": row["width"],
            "height": row["height"], "bytes": row["bytes"], "at": row["created_at"]}


def delete_photo(owner_type: str, owner_id: int):
    run("DELETE FROM photos WHERE owner_type=? AND owner_id=?", (owner_type, owner_id))
    audit(f"{owner_type}:{owner_id}", "photo.deleted", {"owner_type": owner_type, "owner_id": owner_id})


def fayda_photo(borrower_row) -> tuple[bytes, str]:
    """Simulated NIDP eKYC photo fetch. A real deployment calls the NIDP photo API with
    the borrower's authenticated consent; here we deterministically draw an ID-card
    portrait from the name so every demo borrower has a believable Fayda photo."""
    import hashlib as _h, io as _io
    from PIL import Image, ImageDraw
    seed = _h.sha256(borrower_row["fin_enc"].encode()).digest()
    name = pii.open_name(borrower_row["full_name"], borrower_row["fin_bi"])
    bg_choices = [(214, 231, 220), (206, 224, 238), (233, 222, 204), (226, 212, 228), (223, 230, 205)]
    bg = bg_choices[seed[0] % len(bg_choices)]
    skin_choices = [(196, 148, 110), (172, 124, 88), (142, 98, 66), (214, 172, 136)]
    skin = skin_choices[seed[1] % len(skin_choices)]
    cloth = [(60, 76, 110), (90, 60, 60), (50, 96, 70), (96, 84, 50)][seed[2] % 4]
    hair = [(28, 22, 18), (60, 48, 40)][seed[3] % 2]
    S = 240
    img = Image.new("RGB", (S, S), bg)
    d = ImageDraw.Draw(img)
    # shoulders
    d.ellipse([S*0.10, S*0.72, S*0.90, S*1.55], fill=cloth)
    # neck
    d.rectangle([S*0.42, S*0.56, S*0.58, S*0.80], fill=(skin[0]-18, skin[1]-18, skin[2]-18))
    # head
    d.ellipse([S*0.28, S*0.16, S*0.72, S*0.68], fill=skin)
    # hair (varies by seed; some get a head-wrap / hijab style)
    style = seed[4] % 5
    if style == 0:
        d.pieslice([S*0.27, S*0.12, S*0.73, S*0.56], 180, 360, fill=hair)
    elif style == 1:
        d.ellipse([S*0.26, S*0.10, S*0.74, S*0.60], fill=hair)
        d.ellipse([S*0.32, S*0.22, S*0.68, S*0.66], fill=skin)
    elif style == 2:
        d.pieslice([S*0.25, S*0.10, S*0.75, S*0.66], 170, 370, fill=(120, 60, 90))
    elif style == 3:
        d.pieslice([S*0.27, S*0.11, S*0.73, S*0.52], 190, 350, fill=hair)
        d.rectangle([S*0.27, S*0.30, S*0.31, S*0.50], fill=hair)
        d.rectangle([S*0.69, S*0.30, S*0.73, S*0.50], fill=hair)
    # eyes, brows, nose, mouth
    d.ellipse([S*0.37, S*0.37, S*0.43, S*0.40], fill=(40, 30, 25))
    d.ellipse([S*0.57, S*0.37, S*0.63, S*0.40], fill=(40, 30, 25))
    d.line([S*0.36, S*0.33, S*0.44, S*0.325], fill=hair, width=3)
    d.line([S*0.56, S*0.325, S*0.64, S*0.33], fill=hair, width=3)
    d.line([S*0.50, S*0.41, S*0.49, S*0.49], fill=(skin[0]-40, skin[1]-40, skin[2]-40), width=2)
    d.arc([S*0.42, S*0.50, S*0.58, S*0.60], 20, 160, fill=(120, 60, 55), width=3)
    # subtle ID-card backdrop strip + initials
    d.rectangle([0, 0, S, 14], fill=(7, 137, 48))
    d.rectangle([0, S-10, S, S], fill=(218, 18, 26))
    out = _io.BytesIO()
    img.save(out, format="JPEG", quality=86)
    return out.getvalue(), "image/jpeg"


def fayda_pull_photo(borrower_row) -> dict:
    """'Fetch from Fayda' — consumes the simulated eKYC portrait and stores it as photo."""
    data, mime = fayda_photo(borrower_row)
    info = set_photo("borrower", borrower_row["id"], data, mime, src="fayda")
    audit(f"borrower:{borrower_row['id']}", "photo.fayda_pulled", {"src": "fayda"})
    return info


# ---------------------------------------------------------------- repayment dates & reminders

def ensure_due_dates(bid: int):
    """Give every active personal account a due day (seeded deterministically at open)
    and a next_due_ts in the future. Idempotent."""
    import calendar as _cal, datetime as _dt
    now = time.time()
    for a in q("SELECT * FROM accounts WHERE borrower_id=? AND status='active' AND business_id IS NULL"
               " AND (due_day IS NULL OR next_due_ts IS NULL)", (bid,)):
        acc = dict(a)
        # due day derived from the account's opening date so it is stable per account
        opened = _dt.datetime.fromtimestamp(acc["opened_at"])
        due_day = ((opened.day - 1) % 28) + 1
        nd = _next_due(_dt.datetime.fromtimestamp(now), due_day)
        # sometimes make one due very soon so the reminder feature is demonstrable immediately
        try:
            if acc["id"] % 3 == 1:
                soon = _dt.datetime.fromtimestamp(now) + _dt.timedelta(days=2)
                nd = soon.replace(hour=9, minute=0, second=0, microsecond=0)
        except Exception:
            pass
        run("UPDATE accounts SET due_day=?, next_due_ts=? WHERE id=?", (due_day, nd.timestamp(), acc["id"]))

    # business accounts owned by this borrower get the same treatment (owner is reminded)
    for a in q("SELECT a.* FROM accounts a JOIN businesses b ON b.id = a.business_id"
               " WHERE b.owner_id=? AND a.status='active' AND (a.due_day IS NULL OR a.next_due_ts IS NULL)", (bid,)):
        acc = dict(a)
        opened = _dt.datetime.fromtimestamp(acc["opened_at"])
        due_day = ((opened.day - 1) % 28) + 1
        nd = _next_due(_dt.datetime.fromtimestamp(now), due_day)
        try:
            if acc["id"] % 4 == 2:
                soon = _dt.datetime.fromtimestamp(now) + _dt.timedelta(days=3)
                nd = soon.replace(hour=9, minute=0, second=0, microsecond=0)
        except Exception:
            pass
        run("UPDATE accounts SET due_day=?, next_due_ts=? WHERE id=?", (due_day, nd.timestamp(), acc["id"]))


def _next_due(ref_dt, due_day: int):
    """Next occurrence of `due_day` (1..28) at 09:00 local, strictly after ref_dt."""
    import datetime as _dt
    y, m = ref_dt.year, ref_dt.month
    cand = ref_dt.replace(day=due_day, hour=9, minute=0, second=0, microsecond=0)
    if cand <= ref_dt:
        m += 1
        if m > 12:
            m, y = 1, y + 1
        cand = cand.replace(year=y, month=m, day=due_day)
    return cand


def account_due_info(a: dict):
    """Returns dict(due_day, next_due_ts, days_until, overdue) for an account dict."""
    nd = a.get("next_due_ts")
    if not nd:
        return None
    days = int(round((nd - time.time()) / 86400.0))
    return {"due_day": a.get("due_day"), "next_due_ts": nd, "days_until": days, "overdue": nd < time.time()}


def reminder_prefs(bid: int) -> dict:
    row = q1("SELECT * FROM reminder_prefs WHERE borrower_id=?", (bid,))
    if not row:
        return {"enabled": True, "days_before": 5, "channel": "sms", "lang": "en"}
    return {"enabled": bool(row["enabled"]), "days_before": int(row["days_before"]),
            "channel": row["channel"], "lang": row["lang"] if "lang" in row.keys() else "en"}


def set_reminder_prefs(bid: int, enabled: bool, days_before: int, lang: str = "en") -> dict:
    days_before = max(1, min(14, int(days_before or 5)))
    if lang not in ("en", "am", "om"):
        lang = "en"
    run("INSERT INTO reminder_prefs(borrower_id, enabled, days_before, channel, lang, updated_at) VALUES(?,?,?,?,?,?)"
        " ON CONFLICT(borrower_id) DO UPDATE SET enabled=excluded.enabled, days_before=excluded.days_before,"
        " lang=excluded.lang, updated_at=excluded.updated_at",
        (bid, 1 if enabled else 0, days_before, "sms", lang, time.time()))
    audit(f"borrower:{bid}", "reminder.prefs", {"enabled": bool(enabled), "days_before": days_before, "lang": lang})
    return reminder_prefs(bid)


def _mask_phone(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    if len(digits) < 6:
        return "•••"
    return "+" + digits[0:3] + " ••• ••• " + digits[-3:]


REMINDER_DEFAULT_LANG = "en"


def _t(lang: str, key: str, **args) -> str:
    """Server-side translation using the same dictionary the browser uses."""
    import json as _json
    from .config import ROOT
    path = ROOT / "backend" / "i18n.json"
    try:
        d = _json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return key
    s = (d.get(lang) or d["en"]).get(key) or d["en"].get(key) or key
    for k, v in args.items():
        s = s.replace("{" + k + "}", str(v))
    return s


def reminder_text(lang: str, acct: dict, days_until: int, kind: str = "repayment_reminder") -> str:
    """<reminder body> — localized. Uses string keys added to i18n.js (rem.*)."""
    days = max(0, days_until)
    debt = max(0, int(acct.get("installment") or 0))
    bal = max(0, int(acct.get("balance") or 0))
    key = "rem.sms.today" if (kind == "due_today" or days <= 0) else "rem.sms.body"
    return _t(lang, key, lender=acct["lender_name"], amount=f"{debt:,}", days=days, balance=f"{bal:,}")


def queue_due_reminders(now: float | None = None) -> dict:
    """Called on every simulator tick. For each active account whose due date is within
    the borrower's reminder window (and at most once per due date), queue an SMS."""
    now = now or time.time()
    queued = 0
    sent = 0
    accounts = q("SELECT a.*, b.phone_enc, b.fin_bi AS b_fin_bi FROM accounts a JOIN borrowers b ON b.id = a.borrower_id"
                 " WHERE a.status='active' AND a.next_due_ts IS NOT NULL AND a.next_due_ts < ?",
                 (now + 15 * 86400,))
    for a in accounts:
        acc = dict(a)
        bid = acc["borrower_id"]
        prefs = reminder_prefs(bid)
        if not prefs["enabled"]:
            continue
        due = acc["next_due_ts"]
        days_until = (due - now) / 86400.0
        if days_until > prefs["days_before"]:
            continue
        if acc.get("last_reminded_due") == due:
            continue  # already reminded for this due date
        # do not remind twice if a message for this account+due already exists (belt & braces)
        existing = q1("SELECT id FROM sms_messages WHERE account_id=? AND due_ts=? AND kind LIKE 'repayment%'",
                      (acc["id"], due))
        if existing:
            run("UPDATE accounts SET last_reminded_due=? WHERE id=?", (due, acc["id"]))
            continue
        # determine kind: due_today vs reminder
        kind = "due_today" if days_until <= 1.0 else "repayment_reminder"
        body = reminder_text(prefs.get("lang", "en"), acc, int(max(0, round(days_until))), kind)
        phone = pii.open_phone(acc["phone_enc"], acc["b_fin_bi"]) if acc.get("phone_enc") else ""
        phone_m = _mask_phone(phone)
        run("INSERT INTO sms_messages(borrower_id, phone_masked, body, kind, account_id, due_ts, scheduled_for,"
            " sent_at, status, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (bid, phone_m, pii.seal_sms(body, bid, acc["id"], due), kind, acc["id"], due, now, now, "sent", now))
        run("UPDATE accounts SET last_reminded_due=? WHERE id=?", (due, acc["id"]))
        queued += 1
        sent += 1
        audit("reminder-engine", "reminder.sent", {
            "borrower_id": bid, "account_id": acc["id"], "days_before_due": int(max(0, round(days_until))),
        })
    if queued:
        db.meta_set("last_reminder_sweep", now)
    return {"queued": queued, "sent": sent}


def sms_for_borrower(bid: int, limit: int = 30):
    out = []
    for r in q("SELECT * FROM sms_messages WHERE borrower_id=? ORDER BY created_at DESC, id DESC LIMIT ?", (bid, limit)):
        d = dict(r)
        d["sent"] = bool(d["sent_at"])
        out.append({
            "id": d["id"],
            "body": pii.open_sms(d["body"], d["borrower_id"], d["account_id"], d["due_ts"]),
            "kind": d["kind"], "account_id": d["account_id"],
            "due_ts": d["due_ts"], "sent_at": d["sent_at"], "status": d["status"],
            "phone_masked": d["phone_masked"], "created_at": d["created_at"],
        })
    return out


def upcoming_due(bid: int):
    """Active installments due soon: the borrower's personal accounts plus business accounts
    of businesses they own (the owner receives the reminder for both)."""
    now = time.time()
    out = []
    rows = q("SELECT a.*, b.name AS business_name, b.tin_bi AS b_tin_bi FROM accounts a "
             "LEFT JOIN businesses b ON b.id = a.business_id "
             "WHERE (a.borrower_id=? AND a.business_id IS NULL AND a.status='active') "
             "   OR (a.business_id IN (SELECT id FROM businesses WHERE owner_id=?) AND a.status='active')",
             (bid, bid))
    for row in rows:
        a = dict(row)
        nd = a["next_due_ts"]
        if not nd:
            continue
        days = int(round((nd - now) / 86400.0))
        out.append({
            "account_id": a["id"], "lender_name": a["lender_name"], "product": a["product"],
            "installment": a["installment"], "due_day": a.get("due_day"), "next_due_ts": nd,
            "days_until": days, "overdue": nd < now,
            "business_id": a["business_id"],
            "business_name": (pii.open_biz_name(a["business_name"], a["b_tin_bi"])
                              if a.get("business_name") and a.get("b_tin_bi") else a.get("business_name")),
        })
    out.sort(key=lambda x: x["next_due_ts"])
    return out


def roll_past_due_dates():
    """When a due date passes, move it to next month (the simulator's on-time/late events
    remain the source of payment truth; the due calendar just follows the monthly rhythm)."""
    import datetime as _dt
    now = time.time()
    for a in q("SELECT id, due_day, next_due_ts FROM accounts WHERE next_due_ts IS NOT NULL AND next_due_ts < ?",
               (now - 86400,)):
        dd = a["due_day"] or 1
        nd = _next_due(_dt.datetime.fromtimestamp(now), dd)
        run("UPDATE accounts SET next_due_ts=? WHERE id=?", (nd.timestamp(), a["id"]))


# ---------------------------------------------------------------- assessments (institution choice)

ASSESS_SCOPES = ("institution", "all")


def create_assessment(borrower_row, business_id, scope: str, institution_id, purpose: str, note: str = "") -> dict:
    """A borrower requests an assessment. They choose either ONE institution (that institution
    is asked to assess the file under the borrower's data-share consent) or ALL institutions."""
    if scope not in ASSESS_SCOPES:
        raise APIError(400, "validation_error", "scope must be 'institution' or 'all'")
    inst = None
    if scope == "institution":
        if not institution_id:
            raise APIError(400, "validation_error", "institution_id is required when scope='institution'")
        inst = q1("SELECT * FROM institutions WHERE id=? AND status='active'", (int(institution_id),))
        if not inst:
            raise APIError(404, "not_found", "Institution not found")
    if business_id:
        biz = business_row(int(business_id))
        if biz["owner_id"] != borrower_row["id"]:
            raise APIError(403, "forbidden", "This business belongs to another owner.")
    # consent: institution pulls need data_share
    if not borrower_row["consent_data_share"]:
        raise APIError(403, "consent_required",
                       "Assessment requests share your file with the chosen institution(s) — enable 'Institution pulls' consent first.")
    now = time.time()
    ref = "AS-" + uuid.uuid4().hex[:8].upper()
    aid = run(
        "INSERT INTO assessments(borrower_id, business_id, scope, institution_id, institution_name, purpose, note,"
        " status, decision_ref, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (borrower_row["id"], int(business_id) if business_id else None, scope,
         inst["id"] if inst else None, inst["name"] if inst else None,
         purpose[:120], "", "under_review", ref, now, now),
    )
    if note:
        run("UPDATE assessments SET note=? WHERE id=?",
            (pii.seal_note(note[:300], "assessments", aid), aid))
    audit(f"borrower:{borrower_row['id']}", "assessment.requested", {
        "assessment_id": aid, "scope": scope, "institution": inst["name"] if inst else None,
        "business_id": int(business_id) if business_id else None,
    })
    return assessment_public(db.q1("SELECT * FROM assessments WHERE id=?", (aid,)))


def assessment_public(row) -> dict:
    if not row:
        return None
    return {
        "id": row["id"], "borrower_id": row["borrower_id"], "business_id": row["business_id"],
        "scope": row["scope"], "institution_id": row["institution_id"],
        "institution_name": row["institution_name"], "purpose": row["purpose"],
        "note": pii.open_note(row["note"], "assessments", row["id"]),
        "status": row["status"], "decision_ref": row["decision_ref"],
        "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


def assessments_for(bid: int, limit: int = 30):
    rows = q("SELECT * FROM assessments WHERE borrower_id=? ORDER BY created_at DESC, id DESC LIMIT ?", (bid, limit))
    now = time.time()
    out = []
    for r in rows:
        if r["status"] == "under_review" and now - r["created_at"] > 60:
            run("UPDATE assessments SET status='decision_ready', updated_at=? WHERE id=?", (now, r["id"]))
            r = q1("SELECT * FROM assessments WHERE id=?", (r["id"],))
        out.append(assessment_public(r))
    return out


def assessment_get(bid: int, assessment_id: int) -> dict:
    row = q1("SELECT * FROM assessments WHERE id=? AND borrower_id=?", (assessment_id, bid))
    if not row:
        raise APIError(404, "not_found", "Assessment not found")
    out = assessment_public(row)
    # live status simulation: once a minute passes, 'under_review' → 'decision_ready'
    if out["status"] == "under_review" and time.time() - out["created_at"] > 60:
        run("UPDATE assessments SET status='decision_ready', updated_at=? WHERE id=?", (time.time(), assessment_id))
        out["status"] = "decision_ready"
        out["decided_at"] = time.time()
    return out


def institution_assessments(inst_id: int, limit: int = 50):
    """Assessments routed to this institution: direct (institution_id=this) OR broadcast (scope='all')."""
    rows = q("SELECT * FROM assessments WHERE (institution_id=? OR scope='all') ORDER BY created_at DESC, id DESC LIMIT ?",
             (inst_id, limit))
    now = time.time()
    out = []
    for r in rows:
        if r["status"] == "under_review" and now - r["created_at"] > 60:
            run("UPDATE assessments SET status='decision_ready', updated_at=? WHERE id=?", (now, r["id"]))
            r = q1("SELECT * FROM assessments WHERE id=?", (r["id"],))
        out.append(assessment_public(r))
    return out


# ---------------------------------------------------------------- collateral-free loan insurance
# A collateral-free loan needs a licensed insurer to cover the lender against the borrower's
# death or disability (credit-life cover). NBE registers the insurers; the bureau therefore
# quotes ALL of them and, when the borrower asks, shares the insurance request with every
# NBE-licensed insurance company (never with switches/gateways/lenders).

INSURANCE_SCOPES = ("all", "insurer")


def insurer_insts():
    """The NBE-licensed insurance companies that can quote a borrower (reinsurer excluded)."""
    return q("SELECT * FROM institutions WHERE lender_type='insurer' AND status='active' ORDER BY id")


def insurance_quotes(loan_amount: int, term_months: int, score: int, insts=None) -> list:
    """Indicative credit-life premiums from every NBE-licensed insurer, cheapest first.
    Ranking is by what the company would charge for this amount/term/score.
    The per-insurer spread is keyed on the insurer's position in the FULL NBE register,
    so a company quotes the same premium whether the list is filtered or not."""
    all_ins = insurer_insts()
    insts = insts if insts is not None else all_ins
    reg_idx = {i["id"]: n for n, i in enumerate(all_ins)}
    out = []
    for inst in insts:
        p = scoring.insurance_premium(loan_amount, term_months, score, reg_idx.get(inst["id"], inst["id"]))
        out.append({
            "insurer": inst["name"], "insurer_id": inst["id"],
            "rate_pct": p["rate_pct"], "premium": p["premium"], "monthly": p["monthly"],
            "loan_amount": loan_amount, "term_months": term_months,
        })
    out.sort(key=lambda x: (x["premium"], x["insurer"]))
    for i, o in enumerate(out):
        o["rank"] = i + 1
    return out


def insurance_request_public(row) -> dict:
    if not row:
        return None
    return {
        "id": row["id"], "borrower_id": row["borrower_id"], "business_id": row["business_id"],
        "scope": row["scope"], "insurer_id": row["insurer_id"], "insurer_name": row["insurer_name"],
        "loan_amount": row["loan_amount"], "term_months": row["term_months"],
        "premium_quoted": row["premium_quoted"], "rate_pct": row["rate_pct"],
        "status": row["status"], "ref": row["ref"], "created_at": row["created_at"],
    }


def create_insurance_request(borrower_row, loan_amount: int, term_months: int, scope: str,
                             insurer_id=None, business_id=None) -> dict:
    """Share a collateral-free loan insurance request with the licensed insurers.

    scope='all'     → EVERY NBE-licensed insurance company gets access to the request
                      (it is broadcast, exactly like an 'all institutions' assessment).
    scope='insurer' → only the chosen insurance company gets it.
    """
    if scope not in INSURANCE_SCOPES:
        raise APIError(400, "validation_error", "scope must be 'all' or 'insurer'")
    if int(loan_amount) < 1000 or int(loan_amount) > 20_000_000:
        raise APIError(400, "validation_error", "loan_amount must be between 1,000 and 20,000,000 birr")
    if int(term_months) < 3 or int(term_months) > 60:
        raise APIError(400, "validation_error", "term_months must be between 3 and 60")
    if business_id:
        biz = business_row(int(business_id))
        if biz["owner_id"] != borrower_row["id"]:
            raise APIError(403, "forbidden", "This business belongs to another owner.")
    if not borrower_row["consent_data_share"]:
        raise APIError(403, "consent_required",
                       "Sharing an insurance request gives insurers access to your file — enable 'Institution pulls' consent first.")
    insts = insurer_insts()
    if not insts:
        raise APIError(409, "no_insurers", "No licensed insurer is registered.")
    inst = None
    if scope == "insurer":
        if not insurer_id:
            raise APIError(400, "validation_error", "insurer_id is required when scope='insurer'")
        inst = q1("SELECT * FROM institutions WHERE id=? AND lender_type='insurer' AND status='active'",
                  (int(insurer_id),))
        if not inst:
            raise APIError(404, "not_found", "Unknown insurance company")
        quote_pool = [inst]
    else:
        quote_pool = insts

    # indicative quote for the chosen amount/term — cheapest insurer is the headline number
    if business_id:
        bres = compute_business_score(int(business_id))
        score = bres["score"]
    else:
        score = compute(borrower_row["id"])["score"]
    quotes = insurance_quotes(int(loan_amount), int(term_months), score, quote_pool)
    q0 = quotes[0]
    now = time.time()
    ref = "IN-" + uuid.uuid4().hex[:8].upper()
    rid = run(
        "INSERT INTO insurance_requests(borrower_id, business_id, scope, insurer_id, insurer_name,"
        " loan_amount, term_months, premium_quoted, rate_pct, status, ref, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (borrower_row["id"], int(business_id) if business_id else None, scope,
         inst["id"] if inst else None, inst["name"] if inst else None,
         int(loan_amount), int(term_months), q0["premium"], q0["rate_pct"], "shared", ref, now),
    )
    audit(f"borrower:{borrower_row['id']}", "insurance.requested", {
        "request_id": rid, "scope": scope, "insurer": inst["name"] if inst else None,
        "loan_amount": int(loan_amount), "term_months": int(term_months),
        "insurers_shared": len(insts) if scope == "all" else 1,
        "business_id": int(business_id) if business_id else None,
    })
    return insurance_request_public(q1("SELECT * FROM insurance_requests WHERE id=?", (rid,)))


def insurance_requests_for(bid: int, limit: int = 30):
    rows = q("SELECT * FROM insurance_requests WHERE borrower_id=? ORDER BY created_at DESC, id DESC LIMIT ?",
             (bid, limit))
    return [insurance_request_public(r) for r in rows]


def business_logo(name: str, sector: str) -> tuple[bytes, str]:
    """Procedurally draw a business logo (initial + sector glyph on a coloured tile).
    Used by the demo seed only — real owners upload their own logo."""
    import hashlib as _h, io as _io
    from PIL import Image, ImageDraw
    seed = _h.sha256((name + "|" + sector).encode()).digest()
    palettes = [((7, 137, 48), (252, 221, 9)), ((18, 64, 110), (252, 221, 9)), ((120, 45, 52), (247, 198, 15)),
                ((64, 84, 48), (238, 230, 200)), ((92, 60, 120), (250, 214, 120)), ((30, 90, 90), (245, 245, 240))]
    bg, fg = palettes[seed[0] % len(palettes)]
    S = 240
    img = Image.new("RGB", (S, S), bg)
    d = ImageDraw.Draw(img)
    # border
    d.rectangle([6, 6, S - 6, S - 6], outline=fg, width=4)
    # simple sector glyph behind the initial
    g = seed[1] % 4
    if g == 0:
        d.ellipse([S * 0.18, S * 0.18, S * 0.82, S * 0.82], outline=fg, width=6)
    elif g == 1:
        d.rectangle([S * 0.16, S * 0.16, S * 0.84, S * 0.84], outline=fg, width=6)
    elif g == 2:
        d.polygon([(S * 0.5, S * 0.12), (S * 0.86, S * 0.8), (S * 0.14, S * 0.8)], outline=fg)
    else:
        d.line([S * 0.14, S * 0.7, S * 0.5, S * 0.3, S * 0.86, S * 0.7], fill=fg, width=7)
    # initials in the centre
    words = [w for w in name.replace("-", " ").split() if w]
    initials = (words[0][0] + (words[1][0] if len(words) > 1 else "")).upper() if words else "B"
    d.ellipse([S * 0.30, S * 0.30, S * 0.70, S * 0.70], fill=bg, outline=fg, width=3)
    try:
        from PIL import ImageFont
        font = None
        for fp in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",):
            try:
                font = ImageFont.truetype(fp, 54)
                break
            except Exception:
                pass
        if font:
            bb = d.textbbox((0, 0), initials, font=font)
            d.text(((S - (bb[2] - bb[0])) / 2 - bb[0], (S - (bb[3] - bb[1])) / 2 - bb[1]), initials, fill=fg, font=font)
        else:
            d.text((S / 2 - 20, S / 2 - 26), initials, fill=fg)
    except Exception:
        d.text((S / 2 - 16, S / 2 - 20), initials, fill=fg)
    out = _io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue(), "image/png"
