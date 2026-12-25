"""ESKOR API server — FastAPI, standard-library-friendly, runs on port 8000.

Run:  python3 -m uvicorn backend.server:app --host 0.0.0.0 --port 8000
"""
import asyncio
import json
import os
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import config, db, service, simulator, scoring, biz_scoring
from .config import ROOT, SIM_INTERVAL_SECONDS
from .errors import APIError, RateLimitError
from .security import (
    keyed_hash, sign_token, verify_token, new_api_key, decrypt_text, encrypt_text,
    pin_needs_upgrade, blind_index,
)
from . import pii
from . import validators as V

app = FastAPI(title="ESKOR Credit Intelligence", docs_url=None, redoc_url=None, openapi_url=None)

PUBLIC_DIR = ROOT / "public"

# Cross-origin API access. Off by default (the SPA is same-origin, or proxied
# through Vercel rewrites, so no browser ever needs this). Set
# ESKOR_CORS_ORIGINS="https://app.example.com" only when the frontend is served
# from a different origin and calls this host directly.
if config.CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_credentials=False,          # bearer tokens in headers, no cookies
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Auth-Token"],
        expose_headers=["Content-Disposition"],
        max_age=600,
    )

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'",
    "Cache-Control": "no-store",
}


# ---------------------------------------------------------------- middleware

@app.middleware("http")
async def security_middleware(request: Request, call_next):
    path = request.url.path
    try:
        if path.startswith("/api/"):
            # global burst protection
            client = request.client.host if request.client else "unknown"
            service.rate_limit(f"g:{client}", *config.GLOBAL_RATE)
            # CSRF hardening: state-changing calls must be JSON (blocks cross-site form posts)
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                ctype = request.headers.get("content-type", "")
                if "application/json" not in ctype:
                    raise APIError(415, "unsupported_media_type", "Content-Type must be application/json")
        response = await call_next(request)
    except RateLimitError as e:
        response = JSONResponse({"error": e.code, "message": e.message}, status_code=e.status)
    except APIError as e:
        response = JSONResponse({"error": e.code, "message": e.message}, status_code=e.status)
    for k, v in SECURITY_HEADERS.items():
        response.headers[k] = v
    return response


async def read_json(request: Request, max_bytes: int = 64_000) -> dict:
    raw = await request.body()
    if len(raw) > max_bytes:
        raise APIError(413, "payload_too_large", "Request body too large")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except Exception:
        raise APIError(400, "bad_json", "Body is not valid JSON")
    if not isinstance(data, dict):
        raise APIError(400, "bad_json", "Body must be a JSON object")
    return data


def _extract_borrower_token(request: Request) -> str:
    """Session token can arrive four ways. Hosting proxies (including live previews)
    sometimes strip the Authorization header, which broke login; the fallbacks
    (X-Auth-Token, HttpOnly session cookie, ?t= query) keep sessions working."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    xt = request.headers.get("x-auth-token", "").strip()
    if xt:
        return xt
    cookie = request.cookies.get("eskor_session", "").strip()
    if cookie:
        return cookie
    q = (request.query_params.get("t") or request.query_params.get("token") or "").strip()
    return q


def auth_borrower(request: Request):
    """Authenticated borrower session. Returns (borrower_row, token_payload)."""
    token = _extract_borrower_token(request)
    if not token:
        raise APIError(401, "unauthorized", "Missing session token")
    payload = verify_token(token)
    if not payload:
        raise APIError(401, "unauthorized", "Invalid or expired token")
    if payload.get("typ") != "borrower":
        raise APIError(403, "forbidden", "Borrower token required")
    revoked = db.q1("SELECT 1 FROM revoked_tokens WHERE jti=?", (payload.get("jti", ""),))
    if revoked:
        raise APIError(401, "unauthorized", "Token has been revoked")
    row = service.borrower_row(int(payload["bid"]))
    return row, payload


def auth_institution(request: Request):
    """Institution API key from X-API-Key header, ?key= query fallback, or cookie.
    The key is verified against a keyed hash."""
    key = request.headers.get("x-api-key", "").strip()
    if not key:
        key = (request.query_params.get("key") or "").strip()
    if not key:
        key = request.cookies.get("eskor_inst_key", "").strip()
    if not key.startswith("esk_live_"):
        raise APIError(401, "unauthorized", "Missing or malformed API key")
    inst = service.institution_by_key_hash(keyed_hash("eskor.apikey.v1", key))
    if not inst:
        raise APIError(401, "unauthorized", "Unknown API key")
    if inst["status"] != "active":
        raise APIError(403, "forbidden", "Institution account suspended")
    service.rate_limit(f"inst:{inst['id']}", *config.INSTITUTION_RATE)
    return inst


def issue_borrower_token(row) -> str:
    return sign_token({"typ": "borrower", "bid": row["id"], "jti": uuid.uuid4().hex[:16]})


def set_session_cookie(response: Response, token: str):
    """HttpOnly session cookie as an extra transport for the token (proxy-resilient)."""
    response.set_cookie(
        "eskor_session", token,
        max_age=config.TOKEN_TTL, httponly=True, samesite="lax", path="/",
    )


# ---------------------------------------------------------------- bootstrap / demo

@app.on_event("startup")
async def _startup():
    db.init_db()
    if not db.q1("SELECT 1 FROM borrowers LIMIT 1"):
        simulator.seed()
    # field-level sealing sweep (idempotent): seals any plaintext / legacy rows
    try:
        n = pii.migrate()
        if any(n.values()):
            print("pii.migrate sealed:", n)
    except Exception as e:
        print("pii.migrate error:", e)
    # anchor the audit-chain tip with an Ed25519 seal if it is not sealed yet
    try:
        tip = db.q1("SELECT seq, ts, hash, prev_hash FROM audit_log ORDER BY seq DESC LIMIT 1")
        last = db.q1("SELECT MAX(seq) AS m FROM audit_seals")
        if tip and (not last or (last["m"] or 0) < tip["seq"]):
            service.seal_checkpoint(tip["seq"], tip["ts"], tip["hash"], tip["prev_hash"])
    except Exception as e:
        print("seal bootstrap error:", e)
    # background live loop: one tick per second
    asyncio.create_task(_live_loop())


async def _live_loop():
    while True:
        try:
            simulator.tick()
        except Exception as e:  # never let the loop die
            print("tick error:", e)
        await asyncio.sleep(SIM_INTERVAL_SECONDS)


@app.get("/api/meta")
def meta():
    return {
        "name": "ESKOR Credit Intelligence",
        "version": "0.1.0",
        "last_tick": float(db.meta_get("last_tick", 0) or 0),
        "tick_interval_ms": int(SIM_INTERVAL_SECONDS * 1000),
        "stats": service.stats(),
        "demo_institutions": [
            {"name": r["name"], "lender_type": r["lender_type"], "api_key_last4": r["api_key_last4"]}
            for r in db.q("SELECT * FROM institutions ORDER BY id")
        ],
        "insurers_total": db.q1("SELECT COUNT(*) AS c FROM institutions WHERE lender_type='insurer'")["c"],
    }


@app.get("/api/institutions")
def institutions_list():
    """Public directory of registered institutions (id + display name + type) for the assessment chooser."""
    rows = db.q("SELECT id, name, lender_type FROM institutions WHERE status='active' ORDER BY id")
    return {"institutions": [{"id": r["id"], "name": r["name"], "lender_type": r["lender_type"]} for r in rows]}


@app.get("/api/demo/borrowers")
def demo_borrowers():
    """Demo helper (prototype only): list seeded names + FINs so you can try login."""
    rows = db.q("SELECT * FROM borrowers ORDER BY id")
    out = []
    for r in rows:
        res = service.compute(r["id"])
        out.append({
            "id": r["id"],
            "full_name": pii.open_name(r["full_name"], r["fin_bi"]),
            "city": r["city"],
            "occupation": r["occupation"],
            "score": res["score"],
            "band": res["band"],
            "thin_file": res["thin_file"],
        })
    return {"borrowers": out, "note": "Demo-only endpoint. Not part of the production API surface."}


@app.get("/api/demo/fins")
def demo_fins():
    """Demo helper: returns full FINs + example PINs for the seeded borrowers."""
    rows = db.q("SELECT id, fin_bi, fin_enc, full_name FROM borrowers ORDER BY id")
    demo_meta = db.meta_get("demo_keys", "{}") or "{}"
    return {
        "borrowers": [
            {"id": r["id"], "full_name": pii.open_name(r["full_name"], r["fin_bi"]),
             "fin": pii.open_fin(r["fin_enc"], r["fin_bi"]),
             "pin": "1234" if r["id"] == 1 else None}
            for r in rows
        ],
        "institutions": json.loads(pii.open_meta(demo_meta, "demo_keys")),
        "note": "Demo-only. FINs and demo keys are exposed here solely for the local prototype.",
    }


# ---------------------------------------------------------------- borrower: onboarding

@app.post("/api/borrowers/register")
async def register(request: Request, response: Response):
    data = await read_json(request)
    fin = V.validate_fin(data.get("fayda_fin"))
    name = V.validate_name(data.get("full_name"), "full_name")
    dob = V.validate_dob(data.get("date_of_birth"))
    phone = V.validate_phone(data.get("phone"))
    region = V.validate_text(data.get("region"), "region", 40)
    city = V.validate_text(data.get("city"), "city", 40)
    occupation = V.validate_text(data.get("occupation"), "occupation", 40)
    if occupation not in scoring.OCCUPATION_INCOME:
        raise APIError(400, "validation_error", "occupation: unknown value")
    if not data.get("consent_fayda") or not data.get("consent_score") or not data.get("consent_offers"):
        raise APIError(400, "consent_required",
                       "Registration needs explicit consent to: verify Fayda, store credit records, and produce a score/offers (Proclamation 1321/2024 Art. 8).")
    if data.get("consent_fayda") is not True or not isinstance(data.get("consent_score"), bool):
        raise APIError(400, "consent_required", "Consent must be an explicit true value.")

    if service.borrower_by_fin(fin):
        raise APIError(409, "already_registered", "This Fayda ID is already registered. Log in instead.")

    # ---- simulated Fayda NIDP eKYC verification (real deployment: NIDP auth API) ----
    ekyc_ok = True  # format + checksum already validated above

    from .security import hash_pin
    now = time.time()
    fin_bi = blind_index(fin)
    bid = db.run(
        "INSERT INTO borrowers(fin_bi, fin_enc, full_name, date_of_birth, phone_enc, region, city, occupation,"
        " consent_score, consent_offers, consent_data_share, consent_at, consent_version, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (fin_bi, pii.seal_fin(fin, fin_bi), pii.seal_name(name, fin_bi), pii.seal_dob(dob, fin_bi),
         pii.seal_phone(phone, fin_bi), region, city, occupation,
         1, 1, 1 if data.get("consent_share") else 0, now, "v1.0", now),
    )
    pin = str(data.get("pin", ""))
    if pin:
        service.set_pin(bid, pin)

    # Simulated Fayda eKYC portrait: a new registration gets its ID-photo pulled automatically
    # (in production this is the NIDP photo API call made during eKYC).
    try:
        service.fayda_pull_photo(service.borrower_row(bid))
    except Exception as e:
        print("registration photo error:", e)

    # simulated statement pull from connected institutions: new-to-bureau → thin file initially
    res = service.record_score(bid, reason="registration")
    service.audit("borrower:{}".format(bid), "borrower.registered", {
        "fayda_ekyc": ekyc_ok, "score": res["score"], "profile": "thin" if res["thin_file"] else "standard",
    })
    row = service.borrower_row(bid)
    token = issue_borrower_token(row)
    set_session_cookie(response, token)
    return {
        "borrower": service.borrower_public(row),
        "score": _score_payload(bid, res),
        "token": token,
        "next": "Score initialized. Connected-institution records will flow in as institutions report.",
    }


@app.post("/api/borrowers/login")
async def login(request: Request, response: Response):
    data = await read_json(request)
    fin = V.validate_fin(data.get("fayda_fin"))
    row = service.borrower_by_fin(fin)
    if not row:
        raise APIError(404, "not_found", "No borrower registered with this Fayda ID")
    if row["pin_hash"]:
        service.rate_limit(f"login:{row['id']}", 10, 300)
        if not data.get("pin"):
            return {"pin_required": True}
        from .security import verify_pin, hash_pin
        if not verify_pin(str(data.get("pin")), row["pin_hash"]):
            service.audit(f"borrower:{row['id']}", "login.failed", {})
            _log_login(request, row["id"], f"borrower:{row['id']}", False)
            raise APIError(403, "bad_pin", "PIN is incorrect")
        if pin_needs_upgrade(row["pin_hash"]):
            # transparent upgrade: legacy PBKDF2 hash -> Argon2id (same PIN, modern KDF)
            db.run("UPDATE borrowers SET pin_hash=? WHERE id=?", (hash_pin(str(data.get("pin"))), row["id"]))
    _log_login(request, row["id"], f"borrower:{row['id']}", True)
    service.audit(f"borrower:{row['id']}", "login.success", {})
    token = issue_borrower_token(row)
    set_session_cookie(response, token)
    return {"borrower": service.borrower_public(row), "token": token}


def _log_login(request: Request, borrower_id, actor: str, ok: bool):
    """Authentication telemetry (INSA: log security events; 24h incident reporting readiness)."""
    try:
        from .security import sa_digest
        ua = request.headers.get("user-agent", "")
        ip = request.client.host if request.client else ""
        db.run("INSERT INTO login_events(borrower_id, actor, ok, ip, ua_hash, ts) VALUES(?,?,?,?,?,?)",
               (borrower_id, actor, 1 if ok else 0, ip, sa_digest("ua", ua)[:16], time.time()))
    except Exception:
        pass


@app.post("/api/borrowers/logout")
def logout(request: Request, response: Response):
    row, payload = auth_borrower(request)
    db.run("INSERT OR IGNORE INTO revoked_tokens(jti, ts) VALUES(?,?)", (payload["jti"], time.time()))
    response.delete_cookie("eskor_session", path="/")
    return {"ok": True}


# ---------------------------------------------------------------- borrower: dashboard

def _score_payload(bid: int, res: dict | None = None) -> dict:
    res = res or service.compute(bid)
    row = service.borrower_row(bid)
    return {
        "score": res["score"],
        "band": res["band"],
        "thin_file": res["thin_file"],
        "factors": res["factors"],
        "income_estimate": res["income_estimate"],
        "computed_at": res["computed_at"],
        "history": service.score_history(bid),
        "offer": scoring.offer_term(res["score"], res["thin_file"], res["income_estimate"]),
        "updated_second": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(res["computed_at"])),
        "borrower_id": bid,
    }


@app.get("/api/borrower/summary")
def borrower_summary(request: Request):
    row, _ = auth_borrower(request)
    bid = row["id"]
    service.ensure_due_dates(bid)
    res = service.compute(bid)
    accounts = []
    now = time.time()
    for a in service.accounts_for(bid):
        accounts.append({
            "id": a["id"], "lender_name": a["lender_name"], "lender_type": a["lender_type"],
            "product": a["product"], "principal": a["principal"], "balance": a["balance"],
            "installment": a["installment"], "term_months": a["term_months"],
            "status": a["status"], "worst_dpd": a["worst_dpd"],
            "days_open": a["days_since_open"], "on_time_rate": round(a["on_time_rate"], 3),
            "due_day": a.get("due_day"), "next_due_ts": a.get("next_due_ts"),
            "days_until_due": (int(round((a["next_due_ts"] - now) / 86400.0)) if a.get("next_due_ts") else None),
        })
    events = [
        {"ts": e["ts"], "kind": e["kind"], "amount": e["amount"], "dpd": e["dpd"],
         "account_id": e["account_id"]}
        for e in service.events_for(bid, 40)
    ]
    acc_names = {a["id"]: f'{a["lender_name"]} · {a["product"].replace("_", " ")}' for a in accounts}
    for e in events:
        e["account"] = acc_names.get(e["account_id"], "—")
    businesses = []
    for b in service.businesses_for(bid):
        bres = service.compute_business_score(b["id"])
        businesses.append({
            "id": b["id"], "name": b["name"], "sector": b["sector"], "city": b["city"],
            "tin_masked": "•" * 6 + b["tin"][-4:], "license_no": b["license_no"],
            "score": bres["score"], "band": bres["band"], "thin_file": bres["thin_file"],
            "monthly_revenue": b["monthly_revenue"], "employees": b["employees"],
            "established_year": b["established_year"],
        })
    return {
        "borrower": service.borrower_public(row),
        "score": _score_payload(bid, res),
        "accounts": accounts,
        "events": events,
        "businesses": businesses,
        "photo": service.photo_meta("borrower", bid),
        "server_time": now,
    }


# ---------------------------------------------------------------- businesses

def _business_score_payload(biz_id: int, res: dict | None = None) -> dict:
    res = res or service.compute_business_score(biz_id)
    row = service.business_row(biz_id)
    return {
        "score": res["score"],
        "band": res["band"],
        "thin_file": res["thin_file"],
        "factors": res["factors"],
        "revenue": res["revenue"],
        "employees": res["employees"],
        "years_in_business": res["years_in_business"],
        "computed_at": res["computed_at"],
        "history": service.business_score_history(biz_id),
        "offer": biz_scoring.offer_term_business(res["score"], res["thin_file"], res["revenue"]),
        "updated_second": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(res["computed_at"])),
        "business_id": biz_id,
    }


def _own_business_or_403(biz_id: int, row) -> dict:
    biz = service.business_row(biz_id)
    if biz["owner_id"] != row["id"]:
        raise APIError(403, "forbidden", "This business belongs to another owner.")
    return biz


@app.post("/api/borrower/businesses")
async def register_business(request: Request):
    """Business owners register with their Fayda ID (the logged-in borrower) plus the
    business TIN and licence number. Creates a separate business credit file."""
    row, _ = auth_borrower(request)
    data = await read_json(request)
    clean = {
        "business_name": V.validate_business_name(data.get("business_name")),
        "tin": V.validate_tin(data.get("tin")),
        "license_no": V.validate_license(data.get("license_no")),
        "sector": V.validate_sector(data.get("sector")),
        "established_year": V.validate_established(data.get("established_year")),
        "monthly_revenue": V.validate_revenue(data.get("monthly_revenue")),
        "employees": V.validate_employees(data.get("employees")),
        "city": V.validate_text(data.get("city"), "city", 40),
        "region": V.validate_text(data.get("region"), "region", 40),
    }
    if not data.get("consent_owner"):
        raise APIError(400, "consent_required",
                       "Business registration requires the owner's explicit consent: the business file is scored and shared with institutions under the owner's Fayda identity.")
    biz_id = service.create_business(row["id"], clean)
    res = service.record_business_score(biz_id, reason="registration")
    biz = service.business_row(biz_id)
    return {"business": service.business_public(biz), "score": _business_score_payload(biz_id, res)}


@app.get("/api/borrower/businesses")
def list_businesses(request: Request):
    row, _ = auth_borrower(request)
    out = []
    for b in service.businesses_for(row["id"]):
        res = service.compute_business_score(b["id"])
        out.append({
            "id": b["id"], "name": b["name"], "sector": b["sector"], "city": b["city"],
            "tin_masked": "•" * 6 + b["tin"][-4:], "license_no": b["license_no"],
            "score": res["score"], "band": res["band"], "thin_file": res["thin_file"],
            "monthly_revenue": b["monthly_revenue"], "employees": b["employees"],
        })
    return {"businesses": out}


@app.get("/api/business/{biz_id}/summary")
def business_summary(request: Request, biz_id: int):
    row, _ = auth_borrower(request)
    biz = _own_business_or_403(biz_id, row)
    res = service.compute_business_score(biz_id)
    accounts = []
    bnow = time.time()
    for a in service.business_accounts(biz_id):
        accounts.append({
            "id": a["id"], "lender_name": a["lender_name"], "lender_type": a["lender_type"],
            "product": a["product"], "principal": a["principal"], "balance": a["balance"],
            "installment": a["installment"], "term_months": a["term_months"],
            "status": a["status"], "worst_dpd": a["worst_dpd"],
            "days_open": a["days_since_open"], "on_time_rate": round(a["on_time_rate"], 3),
            "due_day": a.get("due_day"), "next_due_ts": a.get("next_due_ts"),
            "days_until_due": (int(round((a["next_due_ts"] - bnow) / 86400.0)) if a.get("next_due_ts") else None),
        })
    events = [
        {"ts": e["ts"], "kind": e["kind"], "amount": e["amount"], "dpd": e["dpd"],
         "account_id": e["account_id"]}
        for e in service.business_events(biz_id, 40)
    ]
    acc_names = {a["id"]: f'{a["lender_name"]} · {a["product"].replace("_", " ")}' for a in accounts}
    for e in events:
        e["account"] = acc_names.get(e["account_id"], "—")
    return {
        "business": service.business_public(biz),
        "score": _business_score_payload(biz_id, res),
        "accounts": accounts,
        "events": events,
        "photo": service.photo_meta("business", biz_id),
        "server_time": time.time(),
    }


@app.get("/api/business/{biz_id}/score")
def business_score(request: Request, biz_id: int):
    row, _ = auth_borrower(request)
    _own_business_or_403(biz_id, row)
    return _business_score_payload(biz_id)


@app.get("/api/business/{biz_id}/score/live")
async def business_score_live(request: Request, biz_id: int):
    row, _ = auth_borrower(request)
    _own_business_or_403(biz_id, row)
    deadline = time.time() + 5.0
    last_ev = db.q1("SELECT MAX(id) AS m FROM payment_events WHERE business_id=?", (biz_id,))["m"] or 0
    last_sc = db.q1("SELECT score FROM score_history WHERE business_id=? ORDER BY ts DESC LIMIT 1", (biz_id,))
    last_sc = last_sc["score"] if last_sc else None
    while time.time() < deadline:
        now_ev = db.q1("SELECT MAX(id) AS m FROM payment_events WHERE business_id=?", (biz_id,))["m"] or 0
        sc = db.q1("SELECT score FROM score_history WHERE business_id=? ORDER BY ts DESC LIMIT 1", (biz_id,))
        if now_ev != last_ev or (sc and sc["score"] != last_sc):
            break
        await asyncio.sleep(0.2)
    return _business_score_payload(biz_id)


@app.get("/api/business/{biz_id}/offers")
def business_offers(request: Request, biz_id: int):
    row, _ = auth_borrower(request)
    _own_business_or_403(biz_id, row)
    service.require_scope(row, "offers")
    res = service.compute_business_score(biz_id)
    offers = service.business_offers(biz_id)
    return {
        "score": res["score"], "band": res["band"],
        "summary": biz_scoring.offer_term_business(res["score"], res["thin_file"], res["revenue"]),
        "offers": service.diverse_top_offers(offers, limit=14),
        "offers_total": len([o for o in offers if o.get("qualifies")]),
        "institutions_total": len(offers),
    }


@app.get("/api/borrower/score")
def borrower_score(request: Request):
    row, _ = auth_borrower(request)
    return _score_payload(row["id"])


@app.get("/api/borrower/score/live")
async def borrower_score_live(request: Request, since: float = 0.0):
    """Long-poll: returns as soon as the score or event stream changes, else after 5s."""
    row, _ = auth_borrower(request)
    bid = row["id"]
    deadline = time.time() + 5.0
    last_ev = db.q1("SELECT MAX(id) AS m FROM payment_events WHERE borrower_id=?", (bid,))["m"] or 0
    last_sc = db.q1("SELECT score FROM score_history WHERE borrower_id=? ORDER BY ts DESC LIMIT 1", (bid,))
    last_sc = last_sc["score"] if last_sc else None
    while time.time() < deadline:
        now_ev = db.q1("SELECT MAX(id) AS m FROM payment_events WHERE borrower_id=?", (bid,))["m"] or 0
        sc = db.q1("SELECT score FROM score_history WHERE borrower_id=? ORDER BY ts DESC LIMIT 1", (bid,))
        if now_ev != last_ev or (sc and sc["score"] != last_sc):
            break
        await asyncio.sleep(0.2)
    return _score_payload(bid)


@app.get("/api/borrower/offers")
def borrower_offers(request: Request):
    row, _ = auth_borrower(request)
    service.require_scope(row, "offers")
    res = service.compute(row["id"])
    offers = service.offers_for(res, row)
    return {
        "score": res["score"], "band": res["band"],
        "summary": scoring.offer_term(res["score"], res["thin_file"], res["income_estimate"]),
        "offers": service.diverse_top_offers(offers, limit=14),
        "offers_total": len([o for o in offers if o.get("qualifies")]),
        "institutions_total": len(offers),
        "matching_basis": "Minimum score thresholds + consent scopes; institutions receive only a referral code.",
    }


@app.post("/api/borrower/offers/apply")
async def apply_offer(request: Request):
    row, _ = auth_borrower(request)
    service.require_scope(row, "offers")
    data = await read_json(request)
    institution = V.validate_text(data.get("institution"), "institution", 80)
    inst = db.q1("SELECT * FROM institutions WHERE name=?", (institution,))
    if not inst:
        raise APIError(404, "not_found", "Unknown institution")
    res = service.compute(row["id"])
    offers = service.offers_for(res, row, [inst])
    match = next((o for o in offers if o["qualifies"]), None)
    if not match:
        raise APIError(409, "not_qualified", "Your current score does not match this institution's offer yet.")
    ref = uuid.uuid4().hex[:10].upper()
    service.audit(f"borrower:{row['id']}", "offer.applied", {
        "institution": institution, "referral": ref, "score_at_apply": res["score"],
    })
    return {
        "ok": True, "referral": ref,
        "message": f"Referral sent to {institution}. They will contact you through your registered phone to complete KYC and sign.",
    }


# ---------------------------------------------------------------- consent + data rights

@app.post("/api/borrower/consent")
async def update_consent(request: Request):
    row, _ = auth_borrower(request)
    data = await read_json(request)
    scopes = {
        "score": bool(data.get("score", True)),
        "offers": bool(data.get("offers", bool(row["consent_offers"]))),
        "data_share": bool(data.get("data_share", bool(row["consent_data_share"]))),
    }
    if not scopes["score"]:
        raise APIError(400, "consent_required", "Score processing consent is required to keep a bureau file. To stop processing, file an erasure request.")
    service.grant_consent(row["id"], scopes)
    return {"ok": True, "consent": service.borrower_public(service.borrower_row(row["id"]))["consent"]}


@app.post("/api/borrower/data-request")
async def data_request(request: Request):
    row, _ = auth_borrower(request)
    data = await read_json(request)
    kind = str(data.get("kind", ""))
    rid = service.file_data_request(row["id"], kind, str(data.get("note", "")))
    return {"ok": True, "request_id": rid, "status": "received",
            "sla": "Statutory response window: 1 month (Proclamation 1321/2024)."}


@app.get("/api/borrower/export")
def borrower_export(request: Request):
    """Data portability (Art. 32): machine-readable copy of the personal file."""
    row, _ = auth_borrower(request)
    bid = row["id"]
    res = service.compute(bid)
    service.audit(f"borrower:{bid}", "data.exported", {})
    return {
        "format": "ESKOR portable export v1",
        "borrower": service.borrower_public(row, reveal_contact=True),
        "score": _score_payload(bid, res),
        "accounts": service.accounts_for(bid),
        "consents": [dict(r) for r in db.q("SELECT scope, granted, version, ts FROM consents WHERE borrower_id=? ORDER BY ts", (bid,))],
    }

# ---------------------------------------------------------------- photos (profile / business logo)

def _decode_image_payload(data: dict):
    """Accepts {"image_base64": "...", "mime": "image/jpeg"} or {"image_data_url": "data:image/jpeg;base64,..."}"""
    import base64 as _b64
    raw = data.get("image_base64") or ""
    mime = str(data.get("mime") or "").strip().lower()
    du = data.get("image_data_url") or ""
    if du.startswith("data:") and ";base64," in du:
        head, raw = du.split(";base64,", 1)
        mime = head[5:].strip().lower()
    if not raw:
        raise APIError(400, "validation_error", "image_base64 is required")
    try:
        blob = _b64.b64decode(raw, validate=True)
    except Exception:
        raise APIError(400, "validation_error", "image_base64 is not valid base64")
    if not mime:
        mime = "image/jpeg"
    return blob, mime


@app.get("/api/borrower/photo")
def get_borrower_photo(request: Request):
    """Returns the borrower's own photo bytes (or 404). Always private to the session."""
    row, _ = auth_borrower(request)
    blob, mime = service.get_photo("borrower", row["id"])
    if not blob:
        raise APIError(404, "no_photo", "No photo on file")
    from fastapi.responses import Response as _R
    return _R(content=blob, media_type=mime, headers={"Cache-Control": "private, max-age=60"})


@app.post("/api/borrower/photo")
async def set_borrower_photo(request: Request):
    """Upload a profile photo (base64 JSON). Or call /api/borrower/photo/fayda to pull the Fayda eKYC portrait."""
    row, _ = auth_borrower(request)
    data = await read_json(request, max_bytes=2_000_000)
    blob, mime = _decode_image_payload(data)
    info = service.set_photo("borrower", row["id"], blob, mime, src="upload")
    return {"ok": True, "photo": info}


@app.post("/api/borrower/photo/fayda")
async def borrow_fayda_photo(request: Request):
    """Simulated NIDP eKYC pull: takes the authenticated ID-card portrait from Fayda and stores it."""
    row, _ = auth_borrower(request)
    info = service.fayda_pull_photo(row)
    return {"ok": True, "photo": info}


@app.delete("/api/borrower/photo")
def delete_borrower_photo(request: Request):
    row, _ = auth_borrower(request)
    service.delete_photo("borrower", row["id"])
    return {"ok": True}


@app.get("/api/business/{biz_id}/photo")
def get_business_photo(request: Request, biz_id: int):
    row, _ = auth_borrower(request)
    _own_business_or_403(biz_id, row)
    blob, mime = service.get_photo("business", biz_id)
    if not blob:
        raise APIError(404, "no_photo", "No photo on file")
    from fastapi.responses import Response as _R
    return _R(content=blob, media_type=mime, headers={"Cache-Control": "private, max-age=60"})


@app.post("/api/business/{biz_id}/photo")
async def set_business_photo(request: Request, biz_id: int):
    row, _ = auth_borrower(request)
    _own_business_or_403(biz_id, row)
    data = await read_json(request, max_bytes=2_000_000)
    blob, mime = _decode_image_payload(data)
    info = service.set_photo("business", biz_id, blob, mime, src="upload")
    return {"ok": True, "photo": info}


@app.delete("/api/business/{biz_id}/photo")
def delete_business_photo(request: Request, biz_id: int):
    row, _ = auth_borrower(request)
    _own_business_or_403(biz_id, row)
    service.delete_photo("business", biz_id)
    return {"ok": True}


# ---------------------------------------------------------------- print-out (PDF report)

def _report_common(request: Request, lang: str):
    lang = lang if lang in ("en", "am", "om") else "en"
    import json as _json
    from .config import ROOT as _ROOT
    d = _json.loads((_ROOT / "backend" / "i18n.json").read_text(encoding="utf-8"))
    return lang, (d.get(lang) or d["en"])


@app.get("/api/borrower/report.pdf")
def borrower_report_pdf(request: Request, lang: str = "en"):
    """Printable A4 personal credit report: diagonal CONFIDENTIAL watermark + bureau stamp + photo."""
    from fastapi.responses import Response as _R
    from . import report_pdf
    row, _ = auth_borrower(request)
    bid = row["id"]
    service.ensure_due_dates(bid)
    lang, T = _report_common(request, lang)
    res = service.compute(bid)
    offer = scoring.offer_term(res["score"], res["thin_file"], res["income_estimate"])
    pub = service.borrower_public(row, reveal_contact=False)
    accounts = []
    now = time.time()
    for a in service.accounts_for(bid):
        d = dict(a)
        di = service.account_due_info(d) if d.get("next_due_ts") else None
        if di:
            d["next_due_str"] = time.strftime("%d %b", time.localtime(di["next_due_ts"]))
        accounts.append(d)
    factors = []
    for f in res["factors"]:
        label = T.get("f." + f["key"]) or f["label"]
        detail = f["detail"]
        if f.get("dcode"):
            k = "d." + f["dcode"]
            if k in T:
                detail = T[k]
                for kk, vv in (f.get("dargs") or {}).items():
                    detail = detail.replace("{" + kk + "}", f"{vv:,}" if isinstance(vv, int) and abs(vv) >= 1000 else str(vv))
        factors.append({"label": label, "weight": f["weight"], "score01": f["score01"],
                        "points": f["points"], "max_points": f["max_points"], "detail": detail,
                        "status": f["status"]})
    offers = service.diverse_top_offers(service.offers_for(res, row), limit=8)
    ins_amt = max(1000, int(offer.get("max_amount") or 20000))
    insurance = service.insurance_quotes(ins_amt, 24, res["score"])[:4]
    blob, mime = service.get_photo("borrower", bid)
    fin_last4 = pub["fayda_fin_masked"][-4:]
    OCC_KEY = {
        "Government employee": "occ.government", "Private sector employee": "occ.private", "Teacher": "occ.teacher",
        "Health worker": "occ.health", "Farmer": "occ.farmer", "Merchant / trader": "occ.merchant",
        "Driver": "occ.driver", "Daily laborer": "occ.laborer", "Student": "occ.student", "Other": "occ.other",
    }
    occ_label = T.get(OCC_KEY.get(row["occupation"], ""), row["occupation"])
    _nm = pii.open_name(row["full_name"], row["fin_bi"])
    _dob = pii.open_dob(row["date_of_birth"], row["fin_bi"])
    data = {
        "kind": "personal", "ref": "ESR-" + uuid.uuid4().hex[:8].upper(), "lang": lang, "t": T,
        "generated_at": now, "display_name": _nm,
        "subtitle": f"{T['rpt.fin']} ••••••••{fin_last4} · {row['city']}, {row['region']}",
        "subtitle2": f"{T['rpt.dob']} {_dob} · {T['rpt.occ']}: {occ_label}",
        "photo_bytes": blob, "photo_mime": mime,
        "score": {"score": res["score"], "band": res["band"], "thin_file": res["thin_file"],
                  "computed_at": res["computed_at"], "offer": offer},
        "band_label": T.get("band." + res["band"]["key"]) or res["band"]["label"],
        "offer_label": T.get(offer.get("lkey", "")) or offer.get("label"),
        "facts": [
            (T["rpt.fin"], "••••••••" + fin_last4),
            (T["rpt.dob"], _dob),
            (T["rpt.occ"], row["occupation"]),
            (T["rpt.city"], f"{row['city']} · {row['region']}"),
            (T["rpt.offers"], ""),
        ][:4],
        "factors": factors, "accounts": accounts, "offers": offers, "insurance": insurance,
        "anchor_hash": "",
    }
    data["anchor_hash"] = report_pdf.report_hash(data)
    pdf = report_pdf.build_report(data)
    service.audit(f"borrower:{bid}", "report.printed", {"kind": "personal", "lang": lang, "ref": data["ref"]})
    fname = f"eskor-credit-report-{data['ref']}.pdf"
    return _R(content=pdf, media_type="application/pdf",
              headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.get("/api/business/{biz_id}/report.pdf")
def business_report_pdf(request: Request, biz_id: int, lang: str = "en"):
    """Printable A4 business credit report with the business logo, stamp and watermark."""
    from fastapi.responses import Response as _R
    from . import report_pdf
    row, _ = auth_borrower(request)
    biz = _own_business_or_403(biz_id, row)
    lang, T = _report_common(request, lang)
    res = service.compute_business_score(biz_id)
    offer = biz_scoring.offer_term_business(res["score"], res["thin_file"], res["revenue"])
    accounts = []
    for a in service.business_accounts(biz_id):
        d = dict(a)
        accounts.append(d)
    factors = []
    for f in res["factors"]:
        label = T.get("bf." + f["key"]) or f["label"]
        detail = f["detail"]
        if f.get("dcode"):
            k = "d." + f["dcode"]
            if k in T:
                detail = T[k]
                for kk, vv in (f.get("dargs") or {}).items():
                    detail = detail.replace("{" + kk + "}", f"{vv:,}" if isinstance(vv, int) and abs(vv) >= 1000 else str(vv))
        factors.append({"label": label, "weight": f["weight"], "score01": f["score01"],
                        "points": f["points"], "max_points": f["max_points"], "detail": detail,
                        "status": f["status"]})
    offers = service.diverse_top_offers(service.business_offers(biz_id), limit=8)
    boffer = biz_scoring.offer_term_business(res["score"], res["thin_file"], res["revenue"])
    ins_amt = max(1000, int(boffer.get("max_amount") or 20000))
    insurance = service.insurance_quotes(ins_amt, 24, res["score"])[:4]
    blob, mime = service.get_photo("business", biz_id)
    now = time.time()
    tin_masked = "••••••" + biz["tin"][-4:]
    data = {
        "kind": "business", "ref": "ESR-" + uuid.uuid4().hex[:8].upper(), "lang": lang, "t": T,
        "generated_at": now, "display_name": biz["name"],
        "subtitle": f"{T['rpt.tin']} {tin_masked} · {T['rpt.lic']} {biz['license_no']}",
        "subtitle2": f"{T['rpt.owner']}: {pii.open_name(row['full_name'], row['fin_bi'])} · {biz['city']}, {biz['region']}",
        "photo_bytes": blob, "photo_mime": mime,
        "score": {"score": res["score"], "band": res["band"], "thin_file": res["thin_file"],
                  "computed_at": res["computed_at"], "offer": offer},
        "band_label": T.get("band." + res["band"]["key"]) or res["band"]["label"],
        "offer_label": T.get(offer.get("lkey", "")) or offer.get("label"),
        "facts": [
            (T["rpt.tin"], tin_masked),
            (T["rpt.lic"], biz["license_no"]),
            (T["rpt.sector"], T.get("sector." + biz["sector"]) or biz["sector"]),
            (T["rpt.est"], str(biz["established_year"])),
            (T["rpt.revenue"], f"{int(biz['monthly_revenue']):,} ETB · {biz['employees']} " + T["rpt.employees"]),
        ],
        "factors": factors, "accounts": accounts, "offers": offers, "insurance": insurance,
        "anchor_hash": "",
    }
    data["anchor_hash"] = report_pdf.report_hash(data)
    pdf = report_pdf.build_report(data)
    service.audit(f"borrower:{row['id']}", "report.printed", {"kind": "business", "business_id": biz_id, "lang": lang, "ref": data["ref"]})
    fname = f"eskor-business-report-{data['ref']}.pdf"
    return _R(content=pdf, media_type="application/pdf",
              headers={"Content-Disposition": f'attachment; filename="{fname}"'})


# ---------------------------------------------------------------- assessment requests (choose institution or all)

@app.get("/api/borrower/assessments")
def list_assessments(request: Request):
    row, _ = auth_borrower(request)
    return {"assessments": service.assessments_for(row["id"])}


@app.post("/api/borrower/assessments")
async def create_assessment(request: Request):
    """The borrower picks which institution assesses the file: one named institution, or ALL."""
    row, _ = auth_borrower(request)
    data = await read_json(request)
    scope = str(data.get("scope", "")).strip()
    inst_id = data.get("institution_id")
    purpose = str(data.get("purpose") or "loan_application")[:60]
    note = str(data.get("note") or "")[:300]
    biz_id = data.get("business_id")
    out = service.create_assessment(row, int(biz_id) if biz_id else None, scope, inst_id, purpose, note)
    return {"ok": True, "assessment": out}


@app.get("/api/borrower/assessments/{assessment_id}")
def get_assessment(request: Request, assessment_id: int):
    row, _ = auth_borrower(request)
    return {"assessment": service.assessment_get(row["id"], assessment_id)}

# ---------------------------------------------------------------- collateral-free loan insurance

@app.get("/api/borrower/insurance")
def borrower_insurance(request: Request, amount: int = 20000, term: int = 24, business_id: int = 0):
    """Credit-life insurance quotes for a collateral-free loan — from ALL NBE-licensed insurers,
    cheapest first, so the borrower can choose what each company would charge."""
    row, _ = auth_borrower(request)
    service.require_scope(row, "offers")
    amount = max(1000, min(20_000_000, int(amount)))
    term = max(3, min(60, int(term)))
    if business_id:
        biz = service.business_row(int(business_id))
        if biz["owner_id"] != row["id"]:
            raise APIError(403, "forbidden", "This business belongs to another owner.")
        score = service.compute_business_score(int(business_id))["score"]
    else:
        score = service.compute(row["id"])["score"]
    quotes = service.insurance_quotes(amount, term, score)
    return {
        "loan_amount": amount, "term_months": term, "score": score,
        "insurers_total": len(quotes),
        "quotes": quotes,
        "history": service.insurance_requests_for(row["id"]),
        "basis": "Indicative credit-life (loan-protection) premiums — real insurers file their own tariffs with the NBE.",
    }


@app.post("/api/borrower/insurance/request")
async def borrower_insurance_request(request: Request):
    """Share the insurance request with the NBE-licensed insurers: all of them, or one chosen company."""
    row, _ = auth_borrower(request)
    data = await read_json(request)
    scope = str(data.get("scope") or "all")
    out = service.create_insurance_request(
        row,
        int(data.get("loan_amount") or 0), int(data.get("term_months") or 0), scope,
        insurer_id=data.get("insurer_id"),
        business_id=data.get("business_id") or None,
    )
    return {"ok": True, "request": out,
            "message": ("Shared with all NBE-licensed insurance companies." if scope == "all"
                        else f"Shared with {out['insurer_name']}")}


@app.get("/api/institution/insurance-requests")
def institution_insurance_requests(request: Request):
    """Insurance-company portal: insurance requests shared with this company —
    direct ones (scope='insurer') plus every broadcast request (scope='all')."""
    inst = auth_institution(request)
    if inst["lender_type"] != "insurer":
        raise APIError(403, "forbidden", "Only NBE-licensed insurance companies can view insurance requests.")
    rows = db.q(
        "SELECT * FROM insurance_requests WHERE (insurer_id=? OR scope='all') ORDER BY created_at DESC, id DESC LIMIT 50",
        (inst["id"],))
    out = []
    for r in rows:
        d = service.insurance_request_public(r)
        d["routed_directly"] = r["insurer_id"] == inst["id"]
        out.append(d)
    return {"institution": inst["name"], "requests": out, "count": len(out)}


@app.get("/api/institution/insurance-quotes")
def institution_insurance_quotes(request: Request, amount: int = 20000, term: int = 24, borrower_id: int = 1):
    """Insurance company portal: the indicative premium THIS company would charge a borrower
    for a collateral-free loan of a given amount and term (score taken from the bureau file)."""
    inst = auth_institution(request)
    if inst["lender_type"] != "insurer":
        raise APIError(403, "forbidden", "Only NBE-licensed insurance companies can quote credit-life cover.")
    borrower = service.borrower_row(int(borrower_id))
    service.require_scope(borrower, "data_share")
    service.require_scope(borrower, "score")
    res = service.compute(int(borrower_id))
    quotes = service.insurance_quotes(amount, term, res["score"])
    mine = next((x for x in quotes if x["insurer_id"] == inst["id"]), None)
    service.audit(inst["name"], "insurance.quoted", {"borrower_id": int(borrower_id), "amount": amount, "term": term})
    return {"institution": inst["name"], "borrower_id": int(borrower_id),
            "score": res["score"], "quote": mine, "all_quotes": quotes}



# ---------------------------------------------------------------- repayment reminders + due dates

@app.get("/api/borrower/reminders")
def get_reminders(request: Request):
    row, _ = auth_borrower(request)
    bid = row["id"]
    service.ensure_due_dates(bid)
    return {
        "prefs": service.reminder_prefs(bid),
        "upcoming": service.upcoming_due(bid),
        "messages": service.sms_for_borrower(bid),
    }


@app.post("/api/borrower/reminders/prefs")
async def set_reminders(request: Request):
    row, _ = auth_borrower(request)
    data = await read_json(request)
    prefs = service.set_reminder_prefs(row["id"], bool(data.get("enabled", True)),
                                       int(data.get("days_before") or 5), str(data.get("lang") or "en"))
    return {"ok": True, "prefs": prefs}


@app.post("/api/borrower/reminders/test")
async def test_reminder(request: Request):
    """Send an immediate test reminder (to the simulated SMS inbox) so the flow can be seen."""
    row, _ = auth_borrower(request)
    bid = row["id"]
    service.ensure_due_dates(bid)
    up = service.upcoming_due(bid)
    if not up:
        raise APIError(400, "no_accounts", "No active installment to remind about")
    a = up[0]
    acct = db.q1("SELECT * FROM accounts WHERE id=?", (a["account_id"],))
    lang = service.reminder_prefs(bid).get("lang", "en")
    body = service.reminder_text(lang, dict(acct), max(0, a["days_until"]))
    now = time.time()
    phone = pii.open_phone(row["phone_enc"], row["fin_bi"]) if row["phone_enc"] else ""
    mid = db.run(
        "INSERT INTO sms_messages(borrower_id, phone_masked, body, kind, account_id, due_ts, scheduled_for,"
        " sent_at, status, created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (bid, service._mask_phone(phone), pii.seal_sms(body, bid, a["account_id"], a["next_due_ts"]),
         "test", a["account_id"], a["next_due_ts"], now, now, "sent", now),
    )
    service.audit(f"borrower:{bid}", "reminder.test_sent", {"account_id": a["account_id"], "message_id": mid})
    return {"ok": True, "message": {"id": mid, "body": body}, "upcoming": up[:3]}


@app.post("/api/borrower/reminders/ack")
async def ack_reminder(request: Request):
    """Mark a message read (prototype: no-op other than acknowledging in the inbox listing)."""
    row, _ = auth_borrower(request)
    data = await read_json(request)
    mid = int(data.get("message_id") or 0)
    db.run("UPDATE sms_messages SET status='sent' WHERE id=? AND borrower_id=?", (mid, row["id"]))
    return {"ok": True}



# ---------------------------------------------------------------- institution API

@app.post("/api/institutions/register")
async def register_institution(request: Request):
    """Prototype helper: NBE-licensed institutions get an API key here. (Production: licence check + mTLS.)"""
    data = await read_json(request)
    name = V.validate_text(data.get("name"), "name", 80)
    lt = V.validate_lender_type(data.get("lender_type"))
    if db.q1("SELECT 1 FROM institutions WHERE name=?", (name,)):
        raise APIError(409, "exists", "Institution already registered")
    key = new_api_key()
    iid = db.run(
        "INSERT INTO institutions(name, lender_type, api_key_hash, api_key_last4, created_at) VALUES(?,?,?,?,?)",
        (name, lt, keyed_hash("eskor.apikey.v1", key), key[-4:], time.time()),
    )
    service.audit("system", "institution.registered", {"institution_id": iid, "name": name})
    return {"institution": {"id": iid, "name": name, "lender_type": lt}, "api_key": key,
            "note": "Store this key once; only its keyed hash is kept server-side."}


@app.post("/api/ingest/account")
async def ingest_account(request: Request):
    """Institution reports an opened credit account for a borrower (by Fayda FIN).
    For business accounts also pass "tin" (10 digits) — the account lands on the
    business file and rescores the business instead of the person."""
    inst = auth_institution(request)
    data = await read_json(request)
    fin = V.validate_fin(data.get("fayda_fin"))
    borrower = service.borrower_by_fin(fin)
    if not borrower:
        raise APIError(404, "not_found", "Borrower not registered in the bureau")
    service.require_scope(borrower, "data_share")
    business = None
    if data.get("tin"):
        tin = V.validate_tin(data.get("tin"))
        brow = db.q1("SELECT * FROM businesses WHERE tin_bi=? AND owner_id=?",
                     (pii.tin_blind_index(tin), borrower["id"]))
        business = service._hydrate_business(brow) if brow else None
        if not business:
            raise APIError(404, "not_found", "Business with this TIN is not registered under this owner")
    product = V.validate_text(data.get("product"), "product", 40)
    principal = V.validate_amount(data.get("principal"), "principal")
    term = V.validate_term(data.get("term_months"))
    installment = V.validate_amount(data.get("installment"), "installment")
    util = float(data.get("utilization") or 0.0)
    balance = int(principal * max(0.0, min(1.2, util)))
    aid = db.run(
        "INSERT INTO accounts(borrower_id, business_id, institution_id, lender_name, lender_type, product, principal,"
        " balance, installment, term_months, opened_at, status, worst_dpd, days_since_open, on_time_rate)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (borrower["id"], business["id"] if business else None, inst["id"], inst["name"], inst["lender_type"],
         product, principal, balance, installment, term, time.time(), "active", 0, 0, 1.0),
    )
    if business:
        res = service.record_business_score(business["id"], reason="account ingested")
        service.audit(inst["name"], "business.account.ingested", {
            "business_id": business["id"], "account_id": aid, "product": product, "principal": principal,
        })
        return {"ok": True, "account_id": aid, "score_now": res["score"], "scope": "business"}
    res = service.record_score(borrower["id"], reason="account ingested")
    service.audit(inst["name"], "account.ingested", {
        "borrower_id": borrower["id"], "account_id": aid, "product": product, "principal": principal,
    })
    return {"ok": True, "account_id": aid, "score_now": res["score"], "scope": "personal"}


@app.post("/api/ingest/payment")
async def ingest_payment(request: Request):
    """Institution reports a payment or arrears signal. Score recalculates immediately."""
    inst = auth_institution(request)
    data = await read_json(request)
    fin = V.validate_fin(data.get("fayda_fin"))
    borrower = service.borrower_by_fin(fin)
    if not borrower:
        raise APIError(404, "not_found", "Borrower not registered in the bureau")
    service.require_scope(borrower, "data_share")
    account_id = int(data.get("account_id") or 0)
    acc = db.q1("SELECT * FROM accounts WHERE id=? AND borrower_id=?", (account_id, borrower["id"]))
    if not acc:
        raise APIError(404, "not_found", "Account not found for this borrower")
    kind = str(data.get("kind", "on_time"))
    if kind not in ("on_time", "late"):
        raise APIError(400, "validation_error", "kind must be on_time or late")
    amount = V.validate_amount(data.get("amount"), "amount")
    dpd = int(data.get("dpd") or 0)
    if kind == "late" and dpd not in (30, 60, 90):
        raise APIError(400, "validation_error", "dpd must be 30, 60 or 90 for late payments")
    now = time.time()
    biz_id = acc["business_id"]
    db.run("INSERT INTO payment_events(borrower_id, business_id, account_id, ts, kind, amount, dpd, institution_id)"
           " VALUES(?,?,?,?,?,?,?,?)", (borrower["id"], biz_id, account_id, now, kind, amount, dpd, inst["id"]))
    if kind == "on_time":
        new_bal = max(0, acc["balance"] - amount)
        db.run("UPDATE accounts SET balance=?, days_since_open=days_since_open+1, on_time_rate=? WHERE id=?",
               (new_bal, min(1.0, acc["on_time_rate"] + 0.015), account_id))
    else:
        db.run("UPDATE accounts SET worst_dpd=MAX(worst_dpd, ?), on_time_rate=? WHERE id=?",
               (dpd, max(0.0, acc["on_time_rate"] - 0.05), account_id))
    if biz_id:
        res = service.record_business_score(biz_id, reason=f"{kind} payment reported by {inst['name']}")
        service.audit(inst["name"], "business.payment.ingested", {
            "business_id": biz_id, "account_id": account_id, "kind": kind, "amount": amount, "dpd": dpd,
        })
        return {"ok": True, "score_now": res["score"], "band": res["band"], "scope": "business"}
    res = service.record_score(borrower["id"], reason=f"{kind} payment reported by {inst['name']}")
    service.audit(inst["name"], "payment.ingested", {
        "borrower_id": borrower["id"], "account_id": account_id, "kind": kind, "amount": amount, "dpd": dpd,
    })
    return {"ok": True, "score_now": res["score"], "band": res["band"], "scope": "personal"}


@app.get("/api/institution/borrower/{borrower_id}")
def institution_pull(request: Request, borrower_id: int):
    """Institution pulls a bureau report. Requires: valid key + data_share consent + score consent.
    Returns score + factors + masked identity. NEVER returns FIN or phone."""
    inst = auth_institution(request)
    borrower = service.borrower_row(borrower_id)
    service.require_scope(borrower, "data_share")
    service.require_scope(borrower, "score")
    res = service.compute(borrower_id)
    insts = db.q("SELECT * FROM institutions WHERE status='active' ORDER BY id")
    service.audit(inst["name"], "report.pulled", {"borrower_id": borrower_id, "score": res["score"]})
    return {
        "borrower": service.borrower_public(borrower),   # masked FIN, no phone
        "score": res["score"], "band": res["band"], "thin_file": res["thin_file"],
        "factors": res["factors"],
        "accounts_summary": [
            {k: a[k] for k in ("lender_name", "lender_type", "product", "status", "worst_dpd", "on_time_rate")}
            for a in service.accounts_for(borrower_id)
        ],
        "offer_indicators": [o for o in service.offers_for(res, borrower, insts) if o["institution"] == inst["name"]],
        "pulled_at": time.time(),
    }


@app.get("/api/institution/business/{biz_id}")
def institution_pull_business(request: Request, biz_id: int):
    """Institution pulls a business credit report (consent-gated by the owner's data_share scope)."""
    inst = auth_institution(request)
    biz = service.business_row(biz_id)
    owner = service.borrower_row(biz["owner_id"])
    service.require_scope(owner, "data_share")
    service.require_scope(owner, "score")
    res = service.compute_business_score(biz_id)
    insts = db.q("SELECT * FROM institutions WHERE status='active' ORDER BY id")
    service.audit(inst["name"], "business.report.pulled", {"business_id": biz_id, "score": res["score"]})
    return {
        "business": service.business_public(biz),   # TIN masked, owner name included
        "score": res["score"], "band": res["band"], "thin_file": res["thin_file"],
        "factors": res["factors"],
        "accounts_summary": [
            {k: a[k] for k in ("lender_name", "lender_type", "product", "status", "worst_dpd", "on_time_rate")}
            for a in service.business_accounts(biz_id)
        ],
        "offer_indicators": [o for o in service.business_offers(biz_id, insts) if o["institution"] == inst["name"]],
        "pulled_at": time.time(),
    }


@app.get("/api/institution/assessments")
def institution_assessments(request: Request):
    """Assessments routed to this institution: direct requests plus broadcast ('all') ones."""
    inst = auth_institution(request)
    out = []
    for a in service.institution_assessments(inst["id"]):
        out.append({
            "id": a["id"], "scope": a["scope"], "purpose": a["purpose"], "note": a["note"],
            "status": a["status"], "decision_ref": a["decision_ref"],
            "created_at": a["created_at"], "business_id": a["business_id"],
            "borrower_id": a["borrower_id"], "institution_name": a["institution_name"],
            "routed_directly": a["institution_id"] == inst["id"],
        })
    return {"institution": inst["name"], "assessments": out, "count": len(out)}


@app.get("/api/institution/referrals")
def institution_referrals(request: Request):
    inst = auth_institution(request)
    rows = db.q("SELECT * FROM audit_log WHERE action='offer.applied' ORDER BY seq DESC LIMIT 100")
    mine = []
    for r in rows:
        p = db.parse_payload(r["payload"])
        if isinstance(p, dict) and p.get("institution") == inst["name"]:
            mine.append({"referral": p.get("referral"), "score_at_apply": p.get("score_at_apply"), "ts": r["ts"]})
    return {"referrals": mine}


# ---------------------------------------------------------------- public transparency

@app.get("/api/audit")
def audit_tail(limit: int = 80):
    limit = V.validate_limit(limit, 80, 200)
    return {"entries": service.audit_export(limit)}


@app.get("/api/audit/verify")
def audit_verify():
    """Re-walk the entire chain, recompute every hash, and verify every Ed25519 seal."""
    from .security import audit_hash, verify_seal
    rows = db.q("SELECT * FROM audit_log ORDER BY seq")
    prev = "GENESIS"
    bad = []
    for r in rows:
        expected = audit_hash(prev, r["seq"], r["ts"], r["actor"], r["action"], r["payload"])
        if expected != r["hash"] or r["prev_hash"] != prev:
            bad.append(r["seq"])
        prev = r["hash"]
    seals = db.q("SELECT * FROM audit_seals ORDER BY seq")
    seals_bad = []
    for s in seals:
        if not verify_seal(s["sig"], s["seq"], s["ts"], s["hash"], s["prev"]):
            seals_bad.append(s["seq"])
    return {"entries": len(rows), "valid": len(bad) == 0, "tampered_seq": bad,
            "seals": len(seals), "seals_valid": len(seals_bad) == 0, "bad_seals": seals_bad,
            "signature": "Ed25519 over keyed-HMAC chain checkpoints (every 50 entries)"}


@app.get("/api/security/status")
def security_status():
    """Public transparency endpoint: cryptographic posture of this deployment.
    (No secrets: key ids, algorithms, counts and verification results only.)"""
    from . import security as sec
    from . import db as _db
    st = _db.encryption_status()
    # sealed-field coverage: every borrower/business personal field must be "e2." sealed
    b_rows = _db.q("SELECT fin_enc, full_name, date_of_birth, phone_enc FROM borrowers")
    sealed_b = sum(1 for r in b_rows if all(pii.is_sealed(r[k]) for k in
                   ("fin_enc", "full_name", "date_of_birth", "phone_enc") if r[k]))
    z_rows = _db.q("SELECT name, tin, license_no FROM businesses")
    sealed_z = sum(1 for r in z_rows if all(pii.is_sealed(r[k]) for k in ("name", "tin", "license_no") if r[k]))
    return {
        "at_rest": {
            **st,
            "field_layer": "AES-256-GCM per-field (context-bound AAD) with enveloped DEKs",
        },
        "field_coverage": {
            "borrowers_sealed": sealed_b, "borrowers_total": len(b_rows),
            "businesses_sealed": sealed_z, "businesses_total": len(z_rows),
            "demo_keys_sealed": bool(pii.is_sealed(_db.meta_get("demo_keys", "") or "")),
        },
        "keys": sec.key_registry_status(),
        "pin_hashing": "Argon2id (m=64 MiB, t=3, p=4) — legacy PBKDF2 hashes auto-upgrade on login",
        "audit": {"chain": "keyed HMAC-SHA256 hash chain",
                  "seals": "Ed25519 checkpoints every 50 entries",
                  "seals_count": _db.q1("SELECT COUNT(*) AS c FROM audit_seals")["c"]},
        "in_transit": "TLS terminated by the reverse proxy in front of uvicorn (TLS 1.2+; 1.3 preferred)",
        "standards": ["SQLCipher 4 (AES-256-CBC + HMAC-SHA512 page MAC)",
                      "AES-256-GCM (NIST SP 800-38D)", "HKDF-SHA256 (RFC 5869)",
                      "HMAC-SHA256 (FIPS 198-1)", "Ed25519 (FIPS 186-5)", "Argon2id (RFC 9106)",
                      "TLS 1.2/1.3"],
        "note": "Prototype hardening mapped to INSA Proclamation 1426/2026 and the NBE Information & Cybersecurity Directive. Production requires HSM/KMS, independent audit and pen-test (see docs/SECURITY.md).",
    }


@app.get("/api/scoring/model")
def scoring_model():
    from . import biz_scoring
    return {
        "scale": "1-100",
        "weights": scoring.WEIGHTS,
        "bands": [{"min": b[0], "max": b[1], "key": b[2], "label": b[3], "color": b[4]} for b in scoring.BANDS],
        "bands_note": "Scores below 40 without any credit account are labeled 'Thin file'.",
        "thin_file_score": 39,
        "business_weights": biz_scoring.WEIGHTS,
        "business_thin_file_score": biz_scoring.THIN_SCORE,
        "legal_basis": [
            "NBE Directive CRB-01-2012 (establishment and operation of credit reference bureaus)",
            "NBE Proclamation (2024) Art. 34 — credit reference system and credit bureaus",
            "Digital Identification Proclamation No. 1284/2023 (Fayda)",
            "Personal Data Protection Proclamation No. 1321/2024",
            "Business registration: Fayda owner identity + TIN + business licence number",
        ],
        "excluded_attributes": ["ethnicity", "religion", "health", "political opinion", "gender", "age", "disability"],
    }


@app.get("/api/scoring/whatif")
async def whatif(request: Request):
    """Borrower-side simulator? Public educational tool: what-if on a hypothetical profile."""
    return {"note": "Use POST /api/borrower/whatif (authenticated)."}


@app.post("/api/borrower/whatif")
async def borrower_whatif(request: Request):
    row, _ = auth_borrower(request)
    data = await read_json(request)
    bid = row["id"]
    accounts = service.accounts_for(bid)
    events = service.events_for(bid, 500)
    # hypotheticals: extra on-time payments n, or new loan installment amount
    extra = max(0, min(24, int(data.get("extra_on_time", 0) or 0)))
    new_installment = max(0, min(50000, int(data.get("new_installment", 0) or 0)))
    now = time.time()
    sim_events = list(events) + [
        {"ts": now - i * 86400, "kind": "on_time", "dpd": 0, "amount": 1000, "account_id": 0, "borrower_id": bid}
        for i in range(extra)
    ]
    sim_accounts = list(accounts)
    if new_installment:
        sim_accounts.append({
            "id": 0, "borrower_id": bid, "lender_name": "Simulated", "lender_type": "commercial_bank",
            "product": "personal_loan", "principal": new_installment * 12, "balance": new_installment * 12,
            "installment": new_installment, "term_months": 12, "opened_at": now, "status": "active",
            "worst_dpd": 0, "days_since_open": 0, "on_time_rate": 1.0,
        })
    sim = scoring.compute_score(row, sim_accounts, sim_events)
    cur = service.compute(bid)
    return {"current": cur["score"], "simulated": sim["score"],
            "delta": sim["score"] - cur["score"], "factors": sim["factors"]}


# ------------------------------------------------------- v2 rail API
# Mounted here, deliberately *before* the SPA catch-all below, so /api/rail/*
# wins the route match. Deferred import: rail_api imports helpers from this
# module, and both would deadlock at load time if either imported the other
# first.
from . import rail_api                      # noqa: E402
app.include_router(rail_api.router)


# ---------------------------------------------------------------- static frontend

if PUBLIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(PUBLIC_DIR / "assets")), name="assets")


@app.get("/")
def index():
    return FileResponse(str(PUBLIC_DIR / "index.html"))


@app.get("/{full_path:path}")
def spa(full_path: str):
    if full_path.startswith("api/"):
        raise APIError(404, "not_found", "Unknown API route")
    target = (PUBLIC_DIR / full_path).resolve()
    try:
        target.relative_to(PUBLIC_DIR.resolve())
    except ValueError:
        raise APIError(400, "bad_path", "Invalid path")
    if target.is_file():
        return FileResponse(str(target))
    return FileResponse(str(PUBLIC_DIR / "index.html"))
