"""Rail API — the consent-and-analytics surfaces of v2.

Kept in its own module so `server.py`'s released route table stays untouched:
this router is mounted just before the SPA catch-all.

Two authoring rules matter here:

1. Every institution read goes through `rail.authorize_pull()`. No endpoint
   decides for itself whether consent exists — that is the only way the ledger
   and the answer stay in agreement.
2. A refusal is returned as a machine-readable reason plus the borrower-facing
   explanation, never as a bare 403. "E_REVOKED" is actionable; "Forbidden" is
   not.
"""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import config, db, rail, service, scoring
from .errors import APIError
from .server import auth_borrower, auth_institution, read_json, V

router = APIRouter()
DAY = 86400.0
DISPUTE_ACK = rail.DISPUTE_ACK_DAYS
DISPUTE_SLA = rail.DISPUTE_SLA_DAYS


# --------------------------------------------------------------- helpers

def _int(v, name: str, lo: int = 1, hi: int = 10 ** 9) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise APIError(400, "invalid_" + name, f"{name} must be an integer")
    if not (lo <= n <= hi):
        raise APIError(400, "invalid_" + name, f"{name} must be between {lo} and {hi}")
    return n


def ensure_terms(inst_id: int) -> dict:
    """Prototype onboarding, matching /api/institutions/register's convention.

    A real rail signs a membership agreement (rates, filing minimum, neutrality
    covenant) before any read happens. Until that contract flow exists, a first
    pull self-issues a *pilot* tier with a 180-day free-through window, so the
    give-to-get clock is real and does eventually bite. Delete this function to
    enforce contract-first onboarding.
    """
    row = db.q1("SELECT * FROM member_terms WHERE institution_id=?", (inst_id,))
    if row:
        return dict(row)
    now = time.time()
    db.run("""INSERT OR IGNORE INTO member_terms(institution_id, tier, free_through, joined,
              updated, neutrality_ack, min_filed_rows_90d, rate_origination, rate_servicing)
              VALUES(?,?,?,?,?,?,?,?,?)""",
           (inst_id, "pilot", now + 180 * DAY, now, now, now, 25, 45.0, 20.0))
    service.audit(f"institution:{inst_id}", "membership.pilot_auto", {"tier": "pilot"})
    return dict(db.q1("SELECT * FROM member_terms WHERE institution_id=?", (inst_id,)))


def _refuse(reason: str, http: int = 403):
    """Refusals carry their own explanation; the UI renders these verbatim."""
    raise APIError(http, reason.split(":")[0], _HUMAN.get(reason.split(":")[0], reason))


_HUMAN = {
    "E_NO_CONSENT": "No consent covers this request.",
    "E_REVOKED": "You withdrew this consent, so the data was not released.",
    "E_EXPIRED": "This consent had expired when the request was made.",
    "E_RECIPIENT": "That institution is not the one you consented to.",
    "E_PURPOSE": "Consent exists, but for a different purpose.",
    "E_PURPOSE_STANDING": "This purpose needs an explicit signed consent.",
    "E_SCOPE": "Some of the requested data was never included in your consent.",
    "E_SENSITIVE_ARTEFACT_REQUIRED":
        "Identity photos, phone and message data need separate written consent (Proclamation 1321/2024, Art. 9).",
    "E_SIGNATURE": "Stored consent failed its signature check. This is treated as a security incident.",
    "E_SUBJECT": "That consent belongs to a different file.",
    "E_STALE": "The file is too old to decide on. Ask your lender to refresh it.",
    "E_NOT_MEMBER": "That institution has no rail membership agreement.",
    "E_RECIPROCITY": "That institution is not filing its own data, so it cannot read yours.",
    "E_SLA": "A dispute on this record is overdue for correction.",
}


# ------------------------------------------------- borrower: consent state

@router.get("/api/rail/summary")
def rail_summary(request: Request):
    row, _ = auth_borrower(request)
    arts = db.q("""SELECT * FROM consent_artefacts WHERE borrower_id=?
                   ORDER BY created DESC LIMIT 50""", (row["id"],))
    active = [x for x in arts if float(x["expires"]) > time.time() and not x["revoked"]]
    return {
        "consents_active": len(active),
        "consents_total": len(arts),
        "pulled_last_30d": len(rail.who_seen("borrower", row["id"], limit=500)),
        "disputes_open": len(db.q("""SELECT id FROM disputes WHERE borrower_id=?
                                     AND state NOT IN ('corrected','upheld','closed')""",
                                  (row["id"],))),
        "reviews_pending": len(db.q("""SELECT id FROM automated_decisions WHERE borrower_id=?
                                       AND review_requested IS NOT NULL AND review_outcome IS NULL""",
                                    (row["id"],))),
        "rights": {
            "access": "Free, any format (Art. 25).",
            "objection": "Withdraw consent at any time; partial withdrawal is supported.",
            "erasure": "File a request; statutory response window is one month.",
            "review": "Any fully automated decline can be reviewed by a human (Art. 31).",
            "portability": "Machine-readable export (Art. 32) at /api/rail/export.json",
        },
    }


@router.get("/api/rail/consents")
def list_consents(request: Request):
    row, _ = auth_borrower(request)
    out = []
    for x in db.q("""SELECT * FROM consent_artefacts WHERE borrower_id=?
                     ORDER BY created DESC LIMIT 200""", (row["id"],)):
        inst = db.q1("SELECT name FROM institutions WHERE id=?", (int(x["recipient_id"] or 0),))
        out.append({
            "id": x["id"], "purpose": x["purpose"],
            "data_classes": json.loads(x["data_classes"]),
            "revoked_classes": json.loads(x["revoked_classes"] or "[]"),
            "institution": inst["name"] if inst else x["recipient_id"],
            "created": x["created"], "expires": x["expires"],
            "revoked": bool(x["revoked"]),
            "window_days": round((float(x["window_end"]) - float(x["window_start"])) / DAY)
                           if x["window_start"] and x["window_end"] else None,
            "data_life_days": x["data_life_days"],
            "fetch_frequency": x["fetch_frequency"],
            "state": ("revoked" if x["revoked"] else
                      "expired" if float(x["expires"]) <= time.time() else
                      "partial" if json.loads(x["revoked_classes"] or "[]") else "active"),
            "signature_valid": rail.verify_artefact(x["id"]),
        })
    return {"consents": out, "purposes": sorted(rail.PURPOSES),
            "classes": {k: ("sensitive" if v else "ordinary") for k, v in rail.DATA_CLASSES.items()}}


@router.post("/api/rail/consents")
async def grant_consent(request: Request):
    """Grant a signed artefact. Sensitive classes require an explicit written
    acknowledgement — consent bundled inside a general 'agree to terms' is void
    under Art. 8, so the API will not accept it either."""
    row, _ = auth_borrower(request)
    data = await read_json(request)
    service.rate_limit(f"consent:{row['id']}", 20, 600)
    inst_id = _int(data.get("institution_id"), "institution_id")
    inst = db.q1("SELECT * FROM institutions WHERE id=? AND status='active'", (inst_id,))
    if not inst:
        raise APIError(404, "not_found", "Unknown or inactive institution")
    classes = data.get("data_classes") or []
    if isinstance(classes, str):
        classes = [c.strip() for c in classes.split(",") if c.strip()]
    purpose = str(data.get("purpose", ""))
    sensitive = [c for c in classes if c in rail.SENSITIVE_CLASSES]
    if sensitive and not data.get("written_ack"):
        raise APIError(400, "written_consent_required",
                       f"{', '.join(sensitive)} is sensitive personal data and needs separate "
                       "written, purpose-specific consent (Proclamation 1321/2024, Art. 9). "
                       "Re-send with written_ack=true after displaying that consent text.")
    rec = rail.create_artefact(
        row["id"], purpose=purpose, data_classes=classes, recipient_id=inst_id,
        notify_url=str(data.get("notify_url", "")) or f"https://{inst['name']}/eskor/notify",
        window_days=_int(data.get("window_days", 180), "window_days", 1, rail.MAX_WINDOW_DAYS),
        data_life_days=_int(data.get("data_life_days", 60), "data_life_days", 1, rail.MAX_LIFE_DAYS),
        fetch_frequency=str(data.get("fetch_frequency", "once")))
    return {"ok": True, "consent": {k: rec[k] for k in
                                    ("id", "purpose", "data_classes", "expires", "created")},
            "receipt": {"institution": inst["name"],
                        "you_may": "Withdraw this at any time, in whole or per data class.",
                        "where": "This page, or /api/rail/consents"}}


@router.post("/api/rail/consents/{artefact_id}/revoke")
async def revoke_consent(request: Request, artefact_id: str):
    row, _ = auth_borrower(request)
    rec = rail.get_artefact(artefact_id)
    if not rec or int(rec["borrower_id"]) != int(row["id"]):
        raise APIError(404, "not_found", "No such consent on your file")
    data = await read_json(request)
    drop = data.get("data_classes") or None
    if isinstance(drop, str):
        drop = [c.strip() for c in drop.split(",") if c.strip()]
    out = rail.revoke(artefact_id, drop_classes=drop)
    return {"ok": True, "revoked": not drop, "revoked_classes": json.loads(out["revoked_classes"] or "[]"),
            "still_shared": [c for c in json.loads(out["data_classes"])
                             if c not in set(json.loads(out["revoked_classes"] or "[]"))]}


# --------------------------------------- borrower: who has seen my file

@router.get("/api/rail/seen")
def who_seen(request: Request):
    row, _ = auth_borrower(request)
    rows = rail.who_seen("borrower", row["id"], limit=200)
    for r in rows:
        r["human"] = _HUMAN.get((r.get("refusal") or "").split(":")[0], "")
    return {"seen": rows,
            "note": "Every read of your file, including the ones that were refused. "
                    "One free statutory report per institution per year (India's rule, adopted here)."}


@router.get("/api/rail/export.json")
def export_rail(request: Request):
    """Art. 32 portability: consent + ledger + disputes + decisions, machine-readable."""
    row, _ = auth_borrower(request)
    sid = row["id"]
    return JSONResponse(
        content={
            "document": "eskor.rail.portability.v1",
            "generated_at": time.time(),
            "subject": {"type": "borrower", "opaque_ref": db.q1(
                "SELECT fin_bi FROM borrowers WHERE id=?", (sid,))["fin_bi"]},
            "consents": [dict(r) for r in db.q(
                "SELECT id,purpose,data_classes,revoked_classes,recipient_id,created,expires,"
                "revoked,window_start,window_end,data_life_days,fetch_frequency "
                "FROM consent_artefacts WHERE borrower_id=?", (sid,))],
            "inquiries": rail.who_seen("borrower", sid, limit=1000),
            "disputes": [dict(r) for r in db.q(
                "SELECT id,field,state,claim,opened,ack_by,due_by,closed,outcome "
                "FROM disputes WHERE borrower_id=?", (sid,))],
            "automated_decisions": [dict(r) for r in db.q(
                "SELECT id,institution_id,score_emitted,band,reason_codes,outcome,ts,"
                "review_requested,review_outcome FROM automated_decisions WHERE borrower_id=?", (sid,))],
            "rights": {"controller": "ESKOR Credit Intelligence",
                       "supervisor": "Ethiopian Data Supervisory Authority (Proclamation 1321/2024)",
                       "response_window": "1 month", "breach_notice": "72 hours"},
        },
        headers={"Content-Disposition": 'attachment; filename="eskor-rail-export.json"'})


# -------------------------------------- disputes (borrower + furnisher)

@router.post("/api/rail/disputes")
async def open_dispute(request: Request):
    row, _ = auth_borrower(request)
    data = await read_json(request)
    field = V.validate_text(data.get("field"), "field", 80)
    claim = V.validate_text(data.get("claim"), "claim", 1000)
    inst_id = data.get("institution_id")
    d = rail.open_dispute(row["id"], field=field, claim=claim,
                          furnisher_institution_id=_int(inst_id, "institution_id") if inst_id else None)
    return {"ok": True, "dispute": d,
            "you_should_hear_by": d["ack_by"], "must_be_resolved_by": d["due_by"],
            "effect": "The disputed line is excluded from your score until this is resolved."}


@router.get("/api/rail/disputes")
def list_disputes(request: Request):
    row, _ = auth_borrower(request)
    return {"disputes": [dict(r) for r in db.q(
        "SELECT * FROM disputes WHERE borrower_id=? ORDER BY opened DESC LIMIT 100", (row["id"],))],
        "sla_days": rail.DISPUTE_SLA_DAYS, "ack_days": rail.DISPUTE_ACK_DAYS}


@router.get("/api/rail/decisions")
def list_decisions(request: Request):
    row, _ = auth_borrower(request)
    out = []
    for r in db.q("SELECT * FROM automated_decisions WHERE borrower_id=? ORDER BY ts DESC LIMIT 100",
                  (row["id"],)):
        inst = db.q1("SELECT name FROM institutions WHERE id=?", (r["institution_id"],))
        out.append({**{k: r[k] for k in ("id", "score_emitted", "band", "outcome", "ts",
                                         "review_requested", "review_outcome", "reviewed_at")},
                    "reason_codes": json.loads(r["reason_codes"] or "[]"),
                    "institution": inst["name"] if inst else r["institution_id"],
                    "review_right": r["outcome"] == "decline"})
    return {"decisions": out}


@router.post("/api/rail/decisions/{decision_id}/review")
def ask_review(request: Request, decision_id: str):
    """Art. 31: not to be subject to a solely automated decision."""
    row, _ = auth_borrower(request)
    d = db.q1("SELECT * FROM automated_decisions WHERE id=?", (decision_id,))
    if not d or int(d["borrower_id"]) != int(row["id"]):
        raise APIError(404, "not_found", "No such decision on your file")
    service.rate_limit(f"review:{row['id']}", 10, 3600)
    out = rail.request_human_review(decision_id)
    inst = db.q1("SELECT name FROM institutions WHERE id=?", (d["institution_id"],))
    return {"ok": True, "decision_id": decision_id, "state": "queued",
            "must_be_reviewed_by": out["review_requested"] + 14 * DAY,
            "message": f"Your decline by {inst['name'] if inst else 'the lender'} is queued for human "
                       "review with the reasons you were given and any evidence you add."}


# ---------------------------------------- institution: the strict pull

def _pull_common(request: Request, subject_type: str, subject_id: int):
    inst = auth_institution(request)
    ensure_terms(int(inst["id"]))
    purpose = request.query_params.get("purpose", "origination")
    artefact_id = request.query_params.get("artefact") or None
    need = request.query_params.get("classes")
    need = [c.strip() for c in need.split(",") if c.strip()] if need else None

    if subject_type == "business":
        biz = service.business_row(subject_id)
        borrower = service.borrower_row(biz["owner_id"])
        res = service.compute_business_score(subject_id)
        accounts = service.business_accounts(subject_id)
        public = service.business_public(biz)
    else:
        borrower = service.borrower_row(subject_id)
        biz = None
        res = service.compute(subject_id)
        accounts = service.accounts_for(subject_id)
        public = service.borrower_public(borrower)

    auth = rail.authorize_pull(
        borrower_row=borrower, institution_id=int(inst["id"]), purpose=purpose,
        artefact_id=artefact_id, need_classes=need, subject_type=subject_type,
        subject_id=subject_id)

    disputed = rail.disputed_lines(subject_type, subject_id)
    # Disputed lines are excluded, not deleted: the furnisher still sees that a
    # line exists and is contested, which is what stops a "corrected" record
    # from silently returning next month.
    def keep(a):
        return f"account:{a['id']}" not in disputed if "id" in a.keys() else True
    shown = [a for a in accounts if keep(a)]
    hidden = len(accounts) - len(shown)

    age = auth["data_age_days"]
    inquiry_id = rail.log_inquiry(
        subject_type=subject_type, subject_id=subject_id, institution_id=int(inst["id"]),
        purpose=purpose, artefact_id=artefact_id, released=auth["released"],
        data_age_days=age, billable=auth["ok"],
        suppressed=None if auth["ok"] else auth["reason"])

    if not auth["ok"]:
        rail.audit(actor=f"institution:{inst['id']}", action="rail.refused",
                   payload=json.dumps({"subject": subject_id, "purpose": purpose,
                                       "reason": auth["reason"], "inquiry_id": inquiry_id}))
        _refuse(auth["reason"], http=451 if auth["reason"].startswith("E_SIGNATURE") else 403)

    inv = rail.invoice_summary(int(inst["id"]), time.time() - DAY, time.time() + DAY)
    price = next((l["unit_etb"] for l in inv["lines"] if l["purpose"] == purpose), None)
    return {
        "subject": public,
        "score": res["score"], "band": res["band"], "thin_file": res["thin_file"],
        "score_institution_scale": scoring.to_institution_scale(res["score"]),
        "factors": res["factors"],
        "reason_codes": [f.get("dcode") or f.get("code") for f in res["factors"]
                         if (f.get("dcode") or f.get("code"))][:5],
        "accounts_summary": [
            {k: a[k] for k in ("lender_name", "lender_type", "product", "status",
                               "worst_dpd", "on_time_rate") if k in a.keys()}
            for a in shown],
        "pulled_at": time.time(),
        "rail": {
            "basis": auth["basis"], "purpose": purpose, "artefact_id": artefact_id,
            "released_classes": auth["released"], "withheld_classes": auth["withheld"],
            "data_age_days": age, "freshness_limit_days": rail.FRESHNESS_MAX_DAYS.get(purpose),
            "disputed_lines_excluded": hidden,
            "inquiry_id": inquiry_id, "price_etb": price,
            "notice_required": auth["basis"] == "standing",
            "adverse_action": "If this pull leads to a decline, a written notice with the main "
                              "criteria and a human-review route is owed to the subject.",
        },
    }


@router.get("/api/rail/pull/borrower/{borrower_id}")
def rail_pull_borrower(request: Request, borrower_id: int):
    """Rail-native bureau read. Fails closed on any consent defect."""
    return _pull_common(request, "borrower", _int(borrower_id, "borrower_id"))


@router.get("/api/rail/pull/business/{biz_id}")
def rail_pull_business(request: Request, biz_id: int):
    return _pull_common(request, "business", _int(biz_id, "biz_id"))


# ------------------------------- institution: entitlements, billing, filing

@router.get("/api/rail/entitlements")
def entitlements(request: Request):
    inst = auth_institution(request)
    ensure_terms(int(inst["id"]))
    g = rail.check_give_to_get(int(inst["id"]))
    return {"institution": inst["name"], **g,
            "rule": "You may read as much as you file. Free-through grants expire; "
                    "after that, non-filing means no access."}


@router.get("/api/rail/invoices")
def invoices(request: Request):
    inst = auth_institution(request)
    ensure_terms(int(inst["id"]))
    now = time.time()
    since = _int(request.query_params.get("since", now - 30 * DAY), "since", 0, 10 ** 13)
    until = _int(request.query_params.get("until", now + DAY), "until", 0, 10 ** 13)
    return rail.invoice_summary(int(inst["id"]), since, until)


@router.get("/api/rail/filings")
def filings_status(request: Request):
    inst = auth_institution(request)
    rows = db.q("""SELECT record_kind, COUNT(*) AS n, MAX(filed) AS last_filed
                   FROM pcr_filings WHERE institution_id=? GROUP BY record_kind""", (inst["id"],))
    pending = db.q1("""SELECT COUNT(*) AS c FROM pcr_filings
                       WHERE institution_id=? AND filed IS NULL""", (inst["id"],))["c"]
    return {"by_kind": [dict(r) for r in rows], "pending": pending,
            "note": "Payloads are sealed by the filing institution; the rail relays "
                    "them to the NBE's PCR and cannot read them."}


@router.post("/api/rail/filings")
async def file_record(request: Request):
    """Submit one PCR-bound record. `payload` is encrypted by the sender before
    it reaches us when `sealed=true`; otherwise the rail seals it here."""
    inst = auth_institution(request)
    ensure_terms(int(inst["id"]))
    data = await read_json(request)
    from .pii import seal_note
    subject_ref = V.validate_text(data.get("subject_ref"), "subject_ref", 64)
    kind = str(data.get("record_kind", "positive"))
    if kind not in ("positive", "negative", "settlement"):
        raise APIError(400, "invalid_record_kind", "record_kind must be positive|negative|settlement")
    payload = data.get("payload")
    pre = str(data.get("payload_enc") or "")
    asof = float(data.get("asof", time.time()))
    fid = db.run("""INSERT INTO pcr_filings(institution_id, subject_type, subject_ref, payload_enc,
                    record_kind, asof, filed) VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(institution_id, subject_ref, record_kind, asof) DO NOTHING""",
                 (int(inst["id"]), str(data.get("subject_type", "borrower")), subject_ref,
                  pre, kind, asof, time.time()))
    if fid and not pre:
        # Sealed on arrival under the row's own id so the ciphertext is bound to
        # this record; the rail still cannot read it back without the DEK.
        db.run("UPDATE pcr_filings SET payload_enc=? WHERE id=?",
               (seal_note(json.dumps(payload, sort_keys=True), "pcr_filings", int(fid)), int(fid)))
    service.audit(f"institution:{inst['id']}", "pcr.filed",
                  {"subject_ref": subject_ref, "kind": kind})
    return {"ok": True, "filing_id": fid, "counts_toward_reciprocity": fid is not None,
            "retention": "Negative records drop out of scoring after "
                         f"{rail.NEGATIVE_RETENTION_YEARS} years (Brazil CDC art. 43 analogue)."}


@router.post("/api/rail/disputes/{dispute_id}/state")
async def advance_dispute(request: Request, dispute_id: str):
    """Furnisher-side workflow. Every transition is ledgered; the 30-day clock is
    enforced here rather than in a service-level agreement nobody reads."""
    inst = auth_institution(request)
    d0 = db.q1("SELECT * FROM disputes WHERE id=?", (dispute_id,))
    if not d0:
        raise APIError(404, "not_found", "No such dispute")
    if d0["furnisher_institution_id"] and int(d0["furnisher_institution_id"]) != int(inst["id"]):
        raise APIError(403, "E_RECIPIENT", "This dispute is assigned to another furnisher")
    data = await read_json(request)
    to = str(data.get("state", ""))
    prior = [int(r["institution_id"]) for r in db.q(
        """SELECT DISTINCT institution_id FROM inquiries
           WHERE subject_type=? AND subject_id=? AND ts < ? AND billable=1""",
        (d0["subject_type"], d0["subject_id"], d0["opened"]))] if to == "corrected" else None
    d = rail.advance_dispute(dispute_id, to, outcome=data.get("outcome"), notified=prior)
    return {"ok": True, "dispute": d, "notified_institutions": len(prior or [])}


# -------------------------------- Art. 31 + adverse-action notice evidence

_DCODE_RE = r'"d\.([a-z_0-9]+)":\s*"((?:[^"\\]|\\.)*)"'
_DCODES: dict[str, str] | None = None


def dcodes() -> dict[str, str]:
    """Reason-code sentences, read from the same i18n table the UI uses, so the
    notice and the screen can never drift apart. Falls back to raw codes if the
    asset file is absent (e.g. backend-only image)."""
    global _DCODES
    if _DCODES is not None:
        return _DCODES
    import re
    out: dict[str, str] = {}
    try:
        src = (config.ROOT / "public" / "assets" / "i18n.js").read_text(encoding="utf-8")
        en = src.split("am: {", 1)[0] if "am: {" in src else src
        for code, txt in re.findall(_DCODE_RE, en):
            out[code] = txt.replace("\\'", "'").strip()
    except Exception:                                        # noqa: BLE001
        out = {}
    _DCODES = out
    return out


def build_notice(d: dict, inst_name: str) -> str:
    """Render the adverse-action notice a lender owes the subject.

    Built only from fields frozen at decision time (score, band, reason codes,
    outcome, timestamp), never from live file state: a notice is a historical
    document, and re-rendering it against today's file would silently rewrite
    what the borrower was told. That is also what makes `notice_hash` mean
    something — see `decision_notice`, which reports whether the digest still
    reproduces.
    """
    codes = json.loads(d["reason_codes"] or "[]")
    table = dcodes()
    criteria = []
    for c in codes:
        raw = table.get(c, "")
        try:
            line = raw.format(**(d.get("dargs") or {}))
        except (KeyError, IndexError, ValueError):
            line = raw

        criteria.append(line or f"code {c}")
    if not criteria:
        criteria = [f"the lender's own policy cut-offs against a score of {d['score_emitted']}"]
    return "\n".join([
        "ADVERSE ACTION NOTICE / የአሉታዊ ውሳኔ ማሳወቂያ / Beeksisaa Murtii Negatiivii",
        "",
        f"Lender: {inst_name}",
        f"Date of decision: {time.strftime('%Y-%m-%d', time.localtime(float(d['ts'])))}",
        f"Outcome: {str(d['outcome']).upper()}",
        f"Score considered: {d['score_emitted']} / 100  (band: {d['band']}; "
        f"institutional scale: {scoring.to_institution_scale(int(d['score_emitted']))})",
        f"Consent reference: {d['artefact_id'] or 'standing positive-registration arrangement'}",
        f"Ledger reference: {d['inquiry_id'] or d['id']}",
        "",
        "Main criteria:",
        *[f"  - {c}" for c in criteria],
        "",
        "The data was released to this lender by the ESKOR consent-and-analytics rail.",
        "This rail does not make the credit decision and does not know the lender's policy",
        "thresholds; it records what was released, under which consent, and to whom.",
        "",
        "Your rights under Proclamation 1321/2024:",
        "  1. Access (Art. 25) - free of charge, in a clear form.",
        "  2. Human review (Art. 31) - this decision relied on an automated score. You may",
        f"     require a person to consider it: POST /api/rail/decisions/{d['id']}/review,",
        "     or use the 'Ask for human review' control at #/rail.",
        "  3. Rectification and dispute - the rail must acknowledge within "
        f"{DISPUTE_ACK} days and resolve within {DISPUTE_SLA} days. A disputed line is",
        "     excluded from your score until it is resolved.",
        "  4. Withdraw consent - at any time, in whole or one data class at a time.",
        f"  5. Portability (Art. 32) - GET /api/rail/export.json.",
        "",
        "Every institution that has read your file is listed at GET /api/rail/seen,",
        "including reads that were refused.",
        "",
        f"Complaints: the supervisory authority established under Proclamation 1321/2024,",
        "and the National Bank of Ethiopia for credit-reporting matters.",
    ])


@router.post("/api/rail/decisions")
async def log_decision(request: Request):
    """An institution records the automated decision it took on a rail pull and
    receives back the notice text it must send. This is what turns Art. 31 from a
    promise into a workflow: the review right only exists if the decline is in
    the rail."""
    inst = auth_institution(request)
    ensure_terms(int(inst["id"]))
    data = await read_json(request)
    borrower_id = _int(data.get("borrower_id"), "borrower_id")
    outcome = str(data.get("outcome", ""))
    if outcome not in ("approve", "decline", "refer"):
        raise APIError(400, "invalid_outcome", "outcome must be approve|decline|refer")
    inquiry_id = data.get("inquiry_id")
    artefact_id = data.get("artefact_id") or None
    if not inquiry_id and not artefact_id:
        # A decision must trace to a read. Otherwise the ledger stops being the
        # account of what happened and becomes a place to write history.
        raise APIError(400, "unlinked_decision",
                       "a decision must reference the inquiry_id (or artefact_id) of the pull it followed")
    if inquiry_id:
        _int(inquiry_id, "inquiry_id")
        row = db.q1("SELECT * FROM inquiries WHERE id=?", (int(inquiry_id),))
        if not row or int(row["institution_id"]) != int(inst["id"]) or int(row["subject_id"]) != borrower_id:
            raise APIError(403, "E_LINKAGE", "that inquiry is not a read you made of this file")
        if row["billable"] != 1:
            raise APIError(403, "E_LINKAGE", "that read was refused, so no decision can rest on it")
    band = str(data.get("band", "")) or "unknown"
    codes = data.get("reason_codes") or []
    if isinstance(codes, str):
        codes = [c.strip() for c in codes.split(",") if c.strip()]
    sc = _int(data.get("score_emitted", 0), "score_emitted", 0, 100)
    d = rail.record_automated_decision(
        borrower_id=borrower_id, institution_id=int(inst["id"]),
        inquiry_id=int(inquiry_id) if inquiry_id else None, artefact_id=artefact_id,
        score_emitted=sc, band=band, reason_codes=codes, outcome=outcome,
        notice_text=str(data.get("notice_text") or ""))
    inst_row = db.q1("SELECT name FROM institutions WHERE id=?", (inst["id"],))
    text = build_notice(d, inst_row["name"] if inst_row else str(inst["id"]))
    # Bind the digest to the rendered bytes. record_automated_decision() hashed
    # whatever the caller passed, but the caller cannot know the decision id and
    # timestamp that the renderer embeds, so the authoritative digest is taken
    # here — afterwards the subject's copy is byte-for-byte checkable.
    import hashlib
    digest = hashlib.sha256(text.encode()).hexdigest()
    db.run("UPDATE automated_decisions SET notice_hash=? WHERE id=?", (digest, d["id"]))
    d["notice_hash"] = digest
    service.audit(f"institution:{inst['id']}", "decision.logged",
                  {"decision_id": d["id"], "borrower_id": borrower_id, "outcome": outcome})
    return {"ok": True, "decision_id": d["id"], "notice_hash": d["notice_hash"],
            "notice": text, "review_right": outcome == "decline",
            "subject_can": "request human review at /api/rail/decisions/%s/review" % d["id"]}


@router.get("/api/rail/decisions/{decision_id}/notice")
def decision_notice(request: Request, decision_id: str):
    """The subject's copy of the notice. Reproducible by construction: same
    stored fields in, same bytes out — and `digest_matches` says whether the
    digest recorded at decision time still agrees."""
    row, _ = auth_borrower(request)
    d = db.q1("SELECT * FROM automated_decisions WHERE id=?", (decision_id,))
    if not d or int(d["borrower_id"]) != int(row["id"]):
        raise APIError(404, "not_found", "No such decision on your file")
    inst = db.q1("SELECT name FROM institutions WHERE id=?", (d["institution_id"],))
    text = build_notice(dict(d), inst["name"] if inst else str(d["institution_id"]))
    import hashlib
    from fastapi.responses import PlainTextResponse
    same = hashlib.sha256(text.encode()).hexdigest() == (d["notice_hash"] or "")
    return PlainTextResponse(text, headers={
        "Content-Disposition": f'attachment; filename="adverse-action-{decision_id}.txt"',
        "X-Notice-Digest-Matches": "true" if same else "false",
    })


# --------------------------------------------------- public transparency

@router.get("/api/rail/stats")
def stats():
    """No auth: the rail's own numbers are the regulator's dashboard and the
    sales page at the same time. Contains no personal data."""
    return rail.rail_stats(time.time())


@router.get("/api/rail/terms")
def terms():
    """The whole policy, as data. A lender can integrate against this instead of
    a PDF, and a borrower can read exactly what they agreed to."""
    return {
        "purposes": sorted(rail.PURPOSES),
        "data_classes": {k: {"sensitive": bool(v) } for k, v in rail.DATA_CLASSES.items()},
        "standing_consent_allows_purposes": sorted(rail.STANDING_ALLOWED_PURPOSES),
        "standing_consent_never_allows": sorted(rail.SENSITIVE_CLASSES),
        "max_window_days": rail.MAX_WINDOW_DAYS,
        "max_data_life_days": rail.MAX_LIFE_DAYS,
        "negative_retention_years": rail.NEGATIVE_RETENTION_YEARS,
        "dispute_ack_days": rail.DISPUTE_ACK_DAYS,
        "dispute_sla_days": rail.DISPUTE_SLA_DAYS,
        "freshness_max_days": rail.FRESHNESS_MAX_DAYS,
        "partial_revocation": rail.PARTIAL_REVOCATION,
        "pricing_etb": {"origination": 45, "insurance": 45, "servicing": 20,
                        "self": 0, "currency_note": "ETB per billable read, from member_terms"},
        "law": {
            "consent": "Proclamation 1321/2024 Art. 8 — free, informed, specific, active; not bundleable",
            "sensitive": "Art. 9 — separate written purpose-specific consent",
            "access": "Art. 25", "portability": "Art. 32", "review": "Art. 31",
            "breach": "Arts. 43-44 — 72 hours to the supervisory authority",
            "localisation": "Art. 22 and NBE SBB/94/2025 Part 5 — data stays in Ethiopia",
            "credit_bureau": "NBE CRB-01-2012 — the rail relays to the NBE's Public Credit Registry",
        },
    }
