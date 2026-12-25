"""ESKOR rail — the consent-and-analytics layer.

This module is the whole point of the v2 model. ESKOR does not behave like a
credit bureau that owns a database of borrowers and rents it out; it behaves
like India's Account Aggregator (a data-blind consent rail) that additionally
relays to Ethiopia's Public Credit Registry under NBE Directive CRB-01-2012.

Four designs are combined here, each traceable to a jurisdiction that proved it
at scale (see docs/research/01-*.md):

  * BRAZIL  — positive data is collected on members by *default* (opt-out with
              notice), and negative records expire. `negative_cutoff()`,
              `member_terms.filing_basis`.
  * INDIA   — the consent artefact is a signed, machine-readable object with
              purpose, recipient, window, frequency, data-life and a notify URL,
              revocable at *part* granularity. `create_artefact()`,
              `revoke()`, `validate_for_release()`.
  * FICO    — revenue is a royalty per decision, so every release is metered
              against an entitlement. `log_inquiry()`, `invoice_summary()`.
  * USA     — every pull needs a permissible purpose, every adverse decision is
              explainable and reviewable, and disputes route back to the
              furnisher on a clock. `PURPOSES`, `open_dispute()`,
              `request_human_review()`.

Everything here is additive: it fails **closed**. If a check cannot be made, the
data does not flow.

Signature hygiene
-----------------
Artefact signatures use `security.sign_rail_payload()`, which prefixes a domain
constant (`eskor.rail.v1`) so a consent signature can never be replayed as an
audit seal, or vice versa. Reusing one signing oracle for two meanings is the
classic way to build a forgeable consent log.
"""
from __future__ import annotations

import hashlib
import json
import math
import secrets
import time
from typing import Any, Iterable

# ---------------------------------------------------------------- vocabulary

#: Permissible purposes. An institution may not pull for anything outside this
#: list, and the value is what the borrower was shown when they consented.
PURPOSES = {
    "origination",           # deciding whether to lend
    "account_management",    # servicing an existing exposure
    "collections",           # recovery after default
    "fraud",                 # identity/collusion checks
    "insurance",             # credit-life pricing (ESKOR has 18 NBE insurers)
    "kyc",                   # onboarding identity verification
    "tenant_screening",      # landlord/employer style checks
    "self",                  # the borrower's own view — always allowed, free
}

#: Data classes a consent can name. `sensitive` classes additionally require a
#: written, purpose-specific artefact: Proclamation 1321/2024 Art. 9 prohibits
#: processing sensitive personal data (biometric included) otherwise.
DATA_CLASSES = {
    "credit_conduct":  False,   # accounts, dpd, balances, limits
    "payment_events":  False,
    "inquiries":       False,   # who else looked — needed for velocity features
    "income_estimate": False,
    "business_records": False,
    "fayda_profile":   True,    # name/DOB/photo from the national ID
    "photo":           True,    # biometric image
    "phone":           True,
    "sms":             True,    # communications content/metadata (Art. 2(5))
}

SENSITIVE_CLASSES = {k for k, v in DATA_CLASSES.items() if v}
MAX_WINDOW_DAYS = 730        # how far back a lender may ask for history
MAX_LIFE_DAYS = 365          # how long the recipient may keep it
NEGATIVE_RETENTION_YEARS = 5  # Brazil CDC art. 43 analogue
PARTIAL_REVOCATION = True    # India para 20

DISPUTE_STATES = ["received", "acknowledged", "sent_to_furnisher", "verifying",
                  "corrected", "upheld", "closed"]
DISPUTE_SLA_DAYS = 30        # FCRA / India CIC dispute clock
DISPUTE_ACK_DAYS = 2


class RailError(Exception):
    """Raised when a rail operation must fail closed."""


def audit(actor: str, action: str, payload: str) -> None:
    """Append an event to the existing tamper-evident chain.

    Thin adapter onto `service.audit`, which owns the HMAC hash chain and the
    periodic Ed25519 seals — the rail must not grow a second, weaker audit log.
    Consent grants, revocations, dispute transitions and review requests all
    belong on the same chain as the data they concern.
    """
    from . import service
    service.audit(actor, action, json.loads(payload) if isinstance(payload, str) else payload)


def _now() -> float:
    return time.time()


def _day() -> float:
    return 86400.0


# ------------------------------------------------------------------ schema

RAIL_SCHEMA = """
CREATE TABLE IF NOT EXISTS consent_artefacts (
    id TEXT PRIMARY KEY,                 -- 'ca_<random>'
    borrower_id INTEGER NOT NULL,
    fin_bi TEXT,                         -- blind index of the Fayda FIN at signing time
    purpose TEXT NOT NULL,
    data_classes TEXT NOT NULL,          -- JSON array, ordered (part of the signature)
    recipient_kind TEXT NOT NULL,        -- 'institution' | 'insurer' | 'self'
    recipient_id INTEGER,
    window_start REAL,
    window_end REAL,
    fetch_frequency TEXT NOT NULL DEFAULT 'once',   -- once|daily|on_application
    data_life_days INTEGER NOT NULL,
    notify_url TEXT NOT NULL,
    created REAL NOT NULL,
    expires REAL NOT NULL,
    revoked REAL,
    revoked_classes TEXT,                -- JSON array of classes dropped early
    signature TEXT NOT NULL,             -- base64url Ed25519 over canonical_json
    version TEXT NOT NULL DEFAULT 'eskor.consent.v1',
    FOREIGN KEY(borrower_id) REFERENCES borrowers(id)
);
CREATE INDEX IF NOT EXISTS idx_artefact_borrower ON consent_artefacts(borrower_id, created DESC);
CREATE INDEX IF NOT EXISTS idx_artefact_recipient ON consent_artefacts(recipient_id, purpose);

CREATE TABLE IF NOT EXISTS inquiries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artefact_id TEXT,                    -- NULL is legal only for purpose='self'
    subject_type TEXT NOT NULL,          -- 'borrower' | 'business'
    subject_id INTEGER NOT NULL,
    institution_id INTEGER NOT NULL,
    purpose TEXT NOT NULL,
    released_classes TEXT,               -- exactly what left the rail (billing + audit)
    suppressed_classes TEXT,             -- what was withheld and why
    data_age_days REAL,                  -- staleness of what was served
    latency_ms INTEGER,
    billable INTEGER NOT NULL DEFAULT 1,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_inq_subject ON inquiries(subject_type, subject_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_inq_inst ON inquiries(institution_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_inq_artefact ON inquiries(artefact_id);

CREATE TABLE IF NOT EXISTS disputes (
    id TEXT PRIMARY KEY,
    borrower_id INTEGER NOT NULL,
    subject_type TEXT NOT NULL DEFAULT 'borrower',
    subject_id INTEGER NOT NULL,
    field TEXT NOT NULL,                 -- 'account:<id>' | 'payment:<id>' | ...
    claim TEXT NOT NULL,
    evidence_note TEXT,
    state TEXT NOT NULL DEFAULT 'received',
    furnisher_institution_id INTEGER,    -- routed to source, India/FCRA style
    opened REAL NOT NULL,
    ack_by REAL, due_by REAL, closed REAL,
    outcome TEXT,
    rescoring_required INTEGER NOT NULL DEFAULT 1,
    notified_institution_ids TEXT        -- prior pullers told about the correction
);
CREATE INDEX IF NOT EXISTS idx_dispute_state ON disputes(state, due_by);

CREATE TABLE IF NOT EXISTS automated_decisions (
    id TEXT PRIMARY KEY,
    borrower_id INTEGER NOT NULL,
    institution_id INTEGER NOT NULL,
    artefact_id TEXT,
    inquiry_id INTEGER,
    score_emitted INTEGER,               -- 300-900 form
    band TEXT,
    reason_codes TEXT NOT NULL,          -- JSON array, ordered
    outcome TEXT NOT NULL,               -- 'approve' | 'decline' | 'refer' | 'price'
    notice_hash TEXT,                    -- sha256 of the adverse-action notice
    review_requested REAL,               -- Art. 31: human intervention
    reviewed_by TEXT,
    reviewed_at REAL,
    review_outcome TEXT,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ad_review ON automated_decisions(review_requested, reviewed_at);

CREATE TABLE IF NOT EXISTS member_terms (
    institution_id INTEGER PRIMARY KEY,
    tier TEXT NOT NULL DEFAULT 'pilot',  -- pilot|member|anchor
    filing_basis TEXT NOT NULL DEFAULT 'contract',  -- 'contract' | 'legal_obligation'
    collection_mode TEXT NOT NULL DEFAULT 'opt_out',
    joined REAL NOT NULL,
    free_through REAL,                   -- the year-one anchor-lender grant
    rate_origination REAL NOT NULL DEFAULT 45.0,    -- ETB per metered pull
    rate_servicing REAL NOT NULL DEFAULT 20.0,
    monitoring_contract INTEGER NOT NULL DEFAULT 0,
    neutrality_ack REAL,                 -- signed acknowledgement of non-lending
    min_filed_rows_90d INTEGER NOT NULL DEFAULT 1,
    updated REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS pcr_filings (                          -- NBE relay
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    institution_id INTEGER NOT NULL,
    subject_type TEXT NOT NULL,
    subject_ref TEXT NOT NULL,           -- opaque token; no plaintext identity here
    payload_enc TEXT NOT NULL,           -- sealed; the rail cannot read it
    record_kind TEXT NOT NULL,           -- 'positive' | 'negative'
    asof REAL NOT NULL,
    filed REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',   -- queued|accepted|rejected
    pcr_ref TEXT,
    reject_reason TEXT,
    UNIQUE(institution_id, subject_ref, record_kind, asof)
);
CREATE INDEX IF NOT EXISTS idx_filing_state ON pcr_filings(status, filed);
"""


def ensure_schema(conn) -> None:
    conn.executescript(RAIL_SCHEMA)


# ------------------------------------------------------- canonicalisation

def canonical_json(obj: Any) -> bytes:
    """Deterministic bytes for signing.

    Sorted keys and no whitespace, so the signature survives any storage or
    transport reformat. Floats are the classic footgun, so callers pass ints and
    pre-formatted strings; any float that does arrive is pinned to 3 decimals.
    """
    return json.dumps(_pin(obj), sort_keys=True, separators=(",", ":")).encode("utf8")


def _pin(v):
    if isinstance(v, float):
        return float(f"{v:.3f}")
    if isinstance(v, dict):
        return {k: _pin(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_pin(x) for x in v]
    return v


def artefact_bytes(rec: dict) -> bytes:
    """The exact bytes that were signed. Kept as a pure function of the fields so
    verification never depends on column order or JSON parsing quirks."""
    core = {
        "v": rec.get("version") or "eskor.consent.v1",
        "id": rec["id"],
        "borrower_id": int(rec["borrower_id"]),
        "purpose": rec["purpose"],
        "data_classes": json.loads(rec["data_classes"]) if isinstance(rec["data_classes"], str) else rec["data_classes"],
        "recipient_kind": rec["recipient_kind"],
        "recipient_id": rec["recipient_id"],
        "window_start": rec["window_start"],
        "window_end": rec["window_end"],
        "fetch_frequency": rec["fetch_frequency"],
        "data_life_days": int(rec["data_life_days"]),
        "notify_url": rec["notify_url"],
        "created": rec["created"],
        "expires": rec["expires"],
    }
    return canonical_json(core)


# ------------------------------------------------------------------- create

def create_artefact(borrower_id: int, *, purpose: str, data_classes: Iterable[str],
                    recipient_kind: str = "institution", recipient_id: int | None = None,
                    window_days: int = 365, fetch_frequency: str = "once",
                    data_life_days: int = 90, notify_url: str,
                    fin_bi: str | None = None, now: float | None = None) -> dict:
    """Issue and sign a consent artefact (India AA para 17, adapted to PDP Art. 8).

    Consent must be specific and unbundled, so *purpose* and *data_classes* are
    mandatory and are what the borrower was actually shown. Sensitive classes
    require their own artefact — never piggy-backed onto a credit pull.
    """
    from . import security as sec

    if purpose not in PURPOSES:
        raise RailError(f"unknown purpose {purpose!r}")
    if purpose == "self" and recipient_kind != "self":
        raise RailError("purpose='self' requires recipient_kind='self'")
    if recipient_kind != "self" and recipient_id is None:
        raise RailError(f"recipient_kind={recipient_kind!r} requires a recipient_id")

    classes = sorted(set(data_classes))
    if not classes:
        raise RailError("a consent artefact must name at least one data class")
    unknown = [c for c in classes if c not in DATA_CLASSES]
    if unknown:
        raise RailError(f"unknown data classes: {unknown}")
    if any(DATA_CLASSES[c] for c in classes) and len(classes) > 1 and purpose != "kyc":
        # A sensitive class bundled with ordinary credit data is exactly what
        # Art. 8 forbids ("cannot be bundled with other terms").
        raise RailError(
            "sensitive data classes must be consented separately "
            f"(got {classes}); issue a second artefact for "
            f"{[c for c in classes if DATA_CLASSES[c]]}")

    if not notify_url or not notify_url.startswith(("http://", "https://")):
        raise RailError("notify_url is mandatory and must be absolute (para 17)")
    if int(window_days) < 1 or int(window_days) > MAX_WINDOW_DAYS:
        raise RailError(f"window_days must be 1..{MAX_WINDOW_DAYS}")
    if int(data_life_days) < 1 or int(data_life_days) > MAX_LIFE_DAYS:
        raise RailError(f"data_life_days must be 1..{MAX_LIFE_DAYS}")
    if fetch_frequency not in ("once", "daily", "on_application"):
        raise RailError("fetch_frequency must be once|daily|on_application")

    from . import db
    now = now if now is not None else _now()
    aid = "ca_" + secrets.token_urlsafe(16)
    created = round(now, 3)
    expires = round(now + int(window_days) * _day(), 3)
    rec = {
        "v": "eskor.consent.v1", "id": aid, "borrower_id": int(borrower_id),
        "purpose": purpose, "data_classes": classes,
        "recipient_kind": recipient_kind,
        "recipient_id": int(recipient_id) if recipient_id is not None else None,
        "window_start": created, "window_end": expires,
        "fetch_frequency": fetch_frequency, "data_life_days": int(data_life_days),
        "notify_url": notify_url, "created": created, "expires": expires,
    }
    sig = sec.sign_rail_payload(canonical_json(rec))
    db.run("""INSERT INTO consent_artefacts(id, borrower_id, fin_bi, purpose, data_classes,
              recipient_kind, recipient_id, window_start, window_end, fetch_frequency,
              data_life_days, notify_url, created, expires, signature, version)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'eskor.consent.v1')""",
           (aid, borrower_id, fin_bi, purpose, json.dumps(classes), recipient_kind,
            rec["recipient_id"], created, expires, fetch_frequency, data_life_days,
            notify_url, created, expires, sig))
    audit(actor=f"borrower:{borrower_id}", action="consent.grant",
             payload=json.dumps({"artefact": aid, "purpose": purpose, "classes": classes,
                                 "recipient": recipient_id, "expires": expires}))
    return get_artefact(aid)


def get_artefact(artefact_id: str) -> dict | None:
    from . import db
    r = db.q1("SELECT * FROM consent_artefacts WHERE id=?", (artefact_id,))
    return dict(r) if r else None


def verify_artefact(artefact_id: str) -> bool:
    """Cryptographic tamper check on a stored consent (para 21: verifiable)."""
    from . import security as sec
    rec = get_artefact(artefact_id)
    if not rec:
        return False
    return sec.verify_rail_payload(rec["signature"], artefact_bytes(rec))


def revoke(artefact_id: str, *, drop_classes: Iterable[str] | None = None,
           now: float | None = None) -> dict:
    """Withdraw consent, wholly or at part granularity (India para 20).

    Revocation is not retro-active deletion of what was already lawfully served —
    that is the recipient's data_life_days obligation — but it stops every future
    release, and it is logged so a dispute can be settled from the record.
    """
    from . import db
    rec = get_artefact(artefact_id)
    if not rec:
        raise RailError("no such artefact")
    now = now if now is not None else _now()
    if drop_classes is None:
        db.run("UPDATE consent_artefacts SET revoked=? WHERE id=? AND revoked IS NULL",
               (round(now, 3), artefact_id))
    else:
        dropped = set(drop_classes)
        have = set(json.loads(rec["data_classes"]))
        bad = sorted(c for c in dropped if c not in have)
        if bad:
            raise RailError(f"artefact never covered {bad}")
        already = set(json.loads(rec["revoked_classes"] or "[]"))
        db.run("UPDATE consent_artefacts SET revoked_classes=? WHERE id=?",
               (json.dumps(sorted(already | dropped)), artefact_id))
    audit(actor=f"borrower:{rec['borrower_id']}", action="consent.revoke",
             payload=json.dumps({"artefact": artefact_id, "dropped": list(drop_classes) if drop_classes else "ALL"}))
    return get_artefact(artefact_id)


# ------------------------------------------------------------- release gate

def validate_for_release(artefact_id: str | None, *, purpose: str, need_classes: Iterable[str],
                         institution_id: int, now: float | None = None) -> tuple[bool, str, dict | None]:
    """The single gate every data release must pass. Fails closed.

    Returns (allowed, reason, artefact). Reasons are machine-readable so the API
    can hand a borrower a specific explanation instead of a 403.
    """
    now = now if now is not None else _now()
    need = sorted(set(need_classes))
    if purpose not in PURPOSES:
        return False, f"E_UNKNOWN_PURPOSE:{purpose}", None
    unknown = [c for c in need if c not in DATA_CLASSES]
    if unknown:
        return False, f"E_UNKNOWN_CLASS:{unknown[0]}", None

    if purpose == "self":
        return True, "self_access", None      # Art. 25: access is free of charge

    if not artefact_id:
        return False, "E_NO_CONSENT:an artefact id is required", None
    rec = get_artefact(artefact_id)
    if not rec:
        return False, "E_NO_CONSENT:unknown artefact", None

    from . import security as sec
    if not sec.verify_rail_payload(rec["signature"], artefact_bytes(rec)):
        # A stored consent that no longer verifies is a breach indicator, not a
        # routing detail. Refuse and say so loudly.
        return False, "E_SIGNATURE:consent artefact failed verification", rec
    if rec["recipient_kind"] != "institution" or int(rec["recipient_id"] or -1) != int(institution_id):
        return False, "E_RECIPIENT:consent was granted to a different institution", rec
    if rec["purpose"] != purpose:
        return False, f"E_PURPOSE:consent is for {rec['purpose']!r}, not {purpose!r}", rec
    if float(rec["expires"]) <= now:
        return False, "E_EXPIRED:consent lapsed", rec
    if rec["revoked"]:
        return False, "E_REVOKED:consent withdrawn", rec

    dropped = set(json.loads(rec["revoked_classes"] or "[]"))
    granted = [c for c in json.loads(rec["data_classes"]) if c not in dropped]
    missing = [c for c in need if c not in granted]
    if missing:
        return False, f"E_SCOPE:not consented: {','.join(missing)}", rec
    return True, "ok", rec


# --- the standing (opt-out) path ------------------------------------------ #
# Cadastro Positivo's legal shape: once a subject is enrolled, ordinary credit
# conduct may be supplied and pulled under that enrolment, with notice and an
# opt-out — no per-query artefact. Brazil's opt-out default is what makes the
# book deep enough to score; India's artefact is what makes it auditable.
# Both are honoured here: a pull may carry a signed artefact (strict path) or
# rely on the standing enrolment recorded pre-rail (this path).
#
# Sensitive classes are NEVER on the standing path. PDP Art. 9 requires
# separate, written, purpose-specific consent for biometric and communications
# data, so photo / phone / sms / fayda_profile always demand an artefact.
STANDING_ALLOWED_PURPOSES = {
    "origination", "account_management", "collections", "insurance", "fraud",
}
STANDING_CLASSES = ("credit_conduct", "payment_events", "inquiries")


def latest_data_ts(subject_type: str, subject_id: int) -> float | None:
    """Newest event on the file — the input to the freshness limit.

    Business accounts are rows of `accounts` keyed by business_id (there is no
    separate table), and the event timestamp column is `ts`, not `created_at`.
    """
    from . import db
    if subject_type == "business":
        ev = db.q1("SELECT MAX(ts) AS t FROM payment_events WHERE business_id=?", (subject_id,))
        ac = db.q1("SELECT MAX(opened_at) AS t FROM accounts WHERE business_id=?", (subject_id,))
    else:
        ev = db.q1("SELECT MAX(ts) AS t FROM payment_events WHERE borrower_id=?", (subject_id,))
        ac = db.q1("SELECT MAX(opened_at) AS t FROM accounts WHERE borrower_id=?", (subject_id,))
    vals = [float(r["t"]) for r in (ev, ac) if r and r["t"]]
    return max(vals) if vals else None


def authorize_pull(*, borrower_row, institution_id: int, purpose: str,
                   artefact_id: str | None = None,
                   need_classes: Iterable[str] | None = None,
                   subject_type: str = "borrower", subject_id: int | None = None,
                   enforce_reciprocity: bool = True,
                   enforce_freshness: bool = True,
                   now: float | None = None) -> dict:
    """The single decision point: may this data leave the rail right now?

    Resolution order, each step fail-closed:
      1. purpose and classes must be known (else E_UNKNOWN_*)
      2. self access is free and needs no artefact (Art. 25)
      3. a supplied artefact is verified, then scoped (strict path)
      4. with no artefact, the standing enrolment may authorise ordinary
         credit classes only, never sensitive ones (opt-out path)
      5. reciprocity: a member that files nothing cannot read (give-to-get)
      6. freshness: stale data is refused for decisions that need it current

    Returns {"ok": bool, "basis": str, "reason": str, "released": [...],
             "withheld": [...], "data_age_days": float|None}.
    """
    now = _now() if now is None else now
    need = list(need_classes) if need_classes is not None else None
    out = {"ok": False, "basis": "none", "reason": "", "released": [],
           "withheld": [], "data_age_days": None, "purpose": purpose,
           "artefact_id": artefact_id}

    if purpose not in PURPOSES:
        out["reason"] = "E_UNKNOWN_PURPOSE"
        return out
    if need is not None:
        unknown = [c for c in need if c not in DATA_CLASSES]
        if unknown:
            out["reason"] = "E_UNKNOWN_CLASS"
            out["withheld"] = unknown
            return out
    sid = subject_id if subject_id is not None else borrower_row["id"]

    if purpose == "self":
        # Art. 25 access: the subject's own view is not limited by what a
        # lender consented to, and it is free of charge.
        out.update(ok=True, basis="self_access", reason="ok", released=sorted(DATA_CLASSES))
        return out

    if artefact_id:
        if need is None:
            # No explicit request: the artefact itself defines the scope, so a
            # two-class consent is not refused for omitting a third.
            rec0 = get_artefact(artefact_id)
            if not rec0:
                out["reason"] = "E_NO_CONSENT:unknown artefact"
                return out
            need = [c for c in json.loads(rec0["data_classes"])
                    if c not in set(json.loads(rec0["revoked_classes"] or "[]"))]
            if not need:
                out["reason"] = "E_REVOKED:every class in this consent was withdrawn"
                return out
        ok, reason, rec = validate_for_release(
            artefact_id, purpose=purpose, need_classes=need,
            institution_id=institution_id, now=now)
        if ok and int(rec["borrower_id"]) != int(borrower_row["id"]):
            # The artefact is genuine and correctly scoped but belongs to a
            # different subject — presenting it here is an attack, not a bug.
            return {**out, "ok": False, "basis": "none", "reason": "E_SUBJECT",
                    "released": [], "withheld": sorted(need)}
        if not ok:
            out["reason"] = reason
            out["withheld"] = _unsent(need, rec)
            return out
        out.update(ok=True, basis="artefact", reason="ok", released=sorted(need))
    else:
        if need is None:
            need = list(STANDING_CLASSES)
        if purpose not in STANDING_ALLOWED_PURPOSES:
            out["reason"] = "E_PURPOSE_STANDING"
            return out
        if not borrower_row["consent_data_share"] or not borrower_row["consent_score"]:
            out["reason"] = "E_NO_CONSENT"
            return out
        sens = [c for c in need if c in SENSITIVE_CLASSES]
        if sens:
            out["reason"] = "E_SENSITIVE_ARTEFACT_REQUIRED"
            out["withheld"] = sens
            return out
        allowed = set(STANDING_CLASSES)
        out.update(ok=True, basis="standing", reason="ok",
                   released=sorted(c for c in need if c in allowed),
                   withheld=sorted(c for c in need if c not in allowed))

    # reciprocity — the rail is a commons, not a shop window
    if enforce_reciprocity:
        g = check_give_to_get(institution_id, now=now)
        if not g["allowed"]:
            out.update(ok=False, basis="none", reason=g["reason"], released=[],
                       withheld=sorted(need))
            return out

    # freshness — a 14-month-old file is not a decision input
    ts = latest_data_ts(subject_type, sid)
    age = data_age_days(ts, now=now)
    out["data_age_days"] = None if age is None else round(age, 2)
    out["thin_file"] = age is None
    # An empty file is not "stale", it is thin. Refusing it would lock out the
    # new-to-credit population the rail exists to reach — India's AA numbers
    # show exactly that failure when rails are tuned only for the already-scored.
    # So: no data -> release the identity envelope and report thin_file=true.
    if enforce_freshness and age is not None and not fresh_enough(purpose, age):
        out.update(ok=False, basis="none", reason="E_STALE", released=[],
                   withheld=sorted(need))
        return out
    return out


def _unsent(need, rec):
    """Which requested classes a verified artefact does not cover."""
    if not rec:
        return sorted(need)
    have = set(json.loads(rec["data_classes"])) - set(json.loads(rec["revoked_classes"] or "[]"))
    return sorted(c for c in need if c not in have)


def log_inquiry(*, subject_type: str, subject_id: int, institution_id: int, purpose: str,
                artefact_id: str | None, released: Iterable[str], suppressed: str | None = None,
                data_age_days: float | None = None, latency_ms: int | None = None,
                billable: bool = True, now: float | None = None) -> int:
    """Record the pull: compliance evidence, the billable event, and the
    borrower's 'who saw my file' list. One row does all three jobs."""
    from . import db
    now = now if now is not None else _now()
    db.run("""INSERT INTO inquiries(artefact_id, subject_type, subject_id, institution_id,
              purpose, released_classes, suppressed_classes, data_age_days, latency_ms,
              billable, ts) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
           (artefact_id, subject_type, int(subject_id), int(institution_id), purpose,
            json.dumps(sorted(set(released))), suppressed,
            round(float(data_age_days), 2) if data_age_days is not None else None,
            latency_ms, 1 if billable else 0, round(now, 3)))
    row = db.q1("SELECT last_insert_rowid() AS i")
    return int(row["i"])


def who_seen(subject_type: str, subject_id: int, limit: int = 50) -> list[dict]:
    """The borrower's 'who saw my file' list.

    Refused reads are included on purpose. A ledger that only records successes
    cannot answer the question a data subject actually asks — "why was I turned
    down, and who looked?" — and it is the refused rows that evidence the gate
    working. (US bureau practice records every inquiry, granted or not; India's
    AA logs the notification, not just the delivery.)
    """
    from . import db
    rows = db.q("""SELECT i.id, i.ts, i.purpose, i.released_classes, i.suppressed_classes,
                          i.billable, i.data_age_days, i.artefact_id, i.institution_id,
                          n.name, n.lender_type
                   FROM inquiries i LEFT JOIN institutions n ON n.id=i.institution_id
                   WHERE i.subject_type=? AND i.subject_id=?
                   ORDER BY i.ts DESC LIMIT ?""", (subject_type, int(subject_id), int(limit)))
    out = []
    for r in rows:
        d = dict(r)
        d["released"] = json.loads(d.pop("released_classes") or "[]")
        d["refusal"] = d.pop("suppressed_classes")
        d["billable"] = bool(d["billable"])
        d["institution"] = d.pop("name") or f"institution:{d['institution_id']}"
        out.append(d)
    return out


# ----------------------------------------------------------- entitlements

def check_give_to_get(institution_id: int, now: float | None = None) -> dict:
    """Reciprocity, enforced in schema rather than in a PDF (report 2 §5.4).

    A member may pull only as far as it files. India got coverage by legislating
    membership; a private rail has to contract for it, and this is that clause as
    code. Pilot/free-through members are exempt until their grant expires.
    """
    from . import db
    now = now if now is not None else _now()
    terms = db.q1("SELECT * FROM member_terms WHERE institution_id=?", (institution_id,))
    filed = db.q1("""SELECT COUNT(*) AS c FROM pcr_filings
                     WHERE institution_id=? AND filed > ?""",
                  (institution_id, now - 90 * _day()))["c"]
    pulled = db.q1("""SELECT COUNT(*) AS c FROM inquiries
                      WHERE institution_id=? AND ts > ? AND billable=1""",
                   (institution_id, now - 90 * _day()))["c"]
    if not terms:
        # No contract, no access. Note this is deliberately NOT "allowed if they
        # filed": an un-onboarded institution must not inherit entitlements by
        # pushing records, which is how a bureau gets contaminated by a broker.
        return {"allowed": False, "reason": "E_NOT_MEMBER:no membership terms on file",
                "filed_90d": filed, "pulled_90d": pulled, "free": False}
    free = bool(terms["free_through"] and float(terms["free_through"]) > now)
    need = int(terms["min_filed_rows_90d"] or 0)
    ratio_ok = filed >= need or free
    return {
        "allowed": ratio_ok,
        "reason": "ok" if ratio_ok else f"E_RECIPROCITY:filed {filed} rows in 90d, need {need}",
        "filed_90d": filed, "pulled_90d": pulled, "free": free,
        "tier": terms["tier"], "collection_mode": terms["collection_mode"],
        "filing_basis": terms["filing_basis"],
        # India's free annual read, applied to the consumer side of the ledger.
        "rate_origination_etb": float(terms["rate_origination"]),
    }


def invoice_summary(institution_id: int, since: float, until: float) -> dict:
    """Usage-based billing derived purely from the inquiry ledger."""
    from . import db
    terms = db.q1("SELECT * FROM member_terms WHERE institution_id=?", (institution_id,))
    rows = db.q("""SELECT purpose, COUNT(*) AS n FROM inquiries
                   WHERE institution_id=? AND ts BETWEEN ? AND ? AND billable=1
                   GROUP BY purpose""", (institution_id, since, until))
    rate_o = float(terms["rate_origination"]) if terms else 45.0
    rate_s = float(terms["rate_servicing"]) if terms else 20.0
    lines, total = [], 0.0
    for r in rows:
        price = rate_o if r["purpose"] in ("origination", "insurance") else rate_s
        amount = int(r["n"]) * price
        lines.append({"purpose": r["purpose"], "count": int(r["n"]),
                      "unit_etb": price, "amount_etb": round(amount, 2)})
        total += amount
    return {"institution_id": institution_id, "from": since, "to": until,
            "lines": lines, "total_etb": round(total, 2)}


# ---------------------------------------------------------------- disputes

def open_dispute(borrower_id: int, *, field: str, claim: str, subject_type: str = "borrower",
                 subject_id: int | None = None, furnisher_institution_id: int | None = None,
                 evidence_note: str | None = None, now: float | None = None) -> dict:
    """PDP Art. 27 (rectification) as a routed state machine with a clock —
    not the mailbox `data_requests` was."""
    from . import db
    now = now if now is not None else _now()
    did = "ds_" + secrets.token_urlsafe(12)
    db.run("""INSERT INTO disputes(id, borrower_id, subject_type, subject_id, field, claim,
              evidence_note, state, furnisher_institution_id, opened, ack_by, due_by)
              VALUES(?,?,?,?,?,?,?, 'received', ?, ?, ?, ?)""",
           (did, borrower_id, subject_type, subject_id or borrower_id, field, claim,
            evidence_note, furnisher_institution_id, round(now, 3),
            round(now + DISPUTE_ACK_DAYS * _day(), 3),
            round(now + DISPUTE_SLA_DAYS * _day(), 3)))
    audit(actor=f"borrower:{borrower_id}", action="dispute.open",
             payload=json.dumps({"id": did, "field": field}))
    return dict(db.q1("SELECT * FROM disputes WHERE id=?", (did,)))


def advance_dispute(dispute_id: str, to: str, *, outcome: str | None = None,
                    notified: Iterable[int] | None = None, now: float | None = None) -> dict:
    from . import db
    if to not in DISPUTE_STATES:
        raise RailError(f"bad state {to!r}")
    d = db.q1("SELECT * FROM disputes WHERE id=?", (dispute_id,))
    if not d:
        raise RailError("no such dispute")
    now = now if now is not None else _now()
    if now > float(d["due_by"]) and to not in ("closed", "upheld", "corrected"):
        # Past SLA the file line must be suppressed, not merely late: FCRA blocks
        # the item when the furnisher cannot verify it in time.
        db.run("UPDATE disputes SET state='verifying' WHERE id=?", (dispute_id,))
        raise RailError("E_SLA:dispute past its 30-day clock; suppress the disputed line")
    db.run("""UPDATE disputes SET state=?, closed=?, outcome=?, notified_institution_ids=?
              WHERE id=?""",
           (to, round(now, 3) if to in ("corrected", "upheld", "closed") else None,
            outcome, json.dumps(sorted(set(notified))) if notified else None, dispute_id))
    audit(actor="system", action="dispute.state",
             payload=json.dumps({"id": dispute_id, "state": to, "outcome": outcome}))
    return dict(db.q1("SELECT * FROM disputes WHERE id=?", (dispute_id,)))


def disputed_lines(subject_type: str, subject_id: int) -> set[str]:
    """Fields currently under dispute — scoring must exclude these until resolved."""
    from . import db
    rows = db.q("""SELECT field FROM disputes WHERE subject_type=? AND subject_id=?
                   AND state IN ('received','acknowledged','sent_to_furnisher','verifying')""",
                (subject_type, int(subject_id)))
    return {r["field"] for r in rows}


def overdue_disputes(now: float | None = None) -> list[dict]:
    from . import db
    now = now if now is not None else _now()
    return [dict(r) for r in db.q("""SELECT * FROM disputes WHERE due_by < ?
                                      AND state NOT IN ('corrected','upheld','closed')""",
                                   (round(now, 3),))]


# ------------------------------------------------- Art. 31: human review

def record_automated_decision(*, borrower_id: int, institution_id: int, inquiry_id: int | None,
                              artefact_id: str | None, score_emitted: int, band: str,
                              reason_codes: Iterable[str], outcome: str,
                              notice_text: str | None = None, now: float | None = None) -> dict:
    from . import db
    now = now if now is not None else _now()
    did = "ad_" + secrets.token_urlsafe(12)
    notice_hash = hashlib.sha256(notice_text.encode()).hexdigest() if notice_text else None
    db.run("""INSERT INTO automated_decisions(id, borrower_id, institution_id, artefact_id,
              inquiry_id, score_emitted, band, reason_codes, outcome, notice_hash, ts)
              VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
           (did, borrower_id, institution_id, artefact_id, inquiry_id, int(score_emitted), band,
            json.dumps(list(reason_codes)), outcome, notice_hash, round(now, 3)))
    return dict(db.q1("SELECT * FROM automated_decisions WHERE id=?", (did,)))


def request_human_review(decision_id: str, now: float | None = None) -> dict:
    """PDP Art. 31: a person has the right not to be subject to a decision based
    solely on automated processing, and to have it considered by a human."""
    from . import db
    now = now if now is not None else _now()
    d = db.q1("SELECT * FROM automated_decisions WHERE id=?", (decision_id,))
    if not d:
        raise RailError("no such decision")
    if d["outcome"] != "decline":
        raise RailError("only declined decisions carry a review right")
    db.run("UPDATE automated_decisions SET review_requested=? WHERE id=?",
           (round(now, 3), decision_id))
    audit(actor=f"borrower:{d['borrower_id']}", action="decision.review_request",
             payload=json.dumps({"id": decision_id}))
    return dict(db.q1("SELECT * FROM automated_decisions WHERE id=?", (decision_id,)))


def close_human_review(decision_id: str, *, reviewed_by: str, outcome: str,
                       now: float | None = None) -> dict:
    from . import db
    now = now if now is not None else _now()
    if outcome not in ("upheld", "reversed", "referred"):
        raise RailError("review outcome must be upheld|reversed|referred")
    db.run("""UPDATE automated_decisions SET reviewed_by=?, reviewed_at=?, review_outcome=?
              WHERE id=? AND review_requested IS NOT NULL""",
           (reviewed_by, round(now, 3), outcome, decision_id))
    return dict(db.q1("SELECT * FROM automated_decisions WHERE id=?", (decision_id,)))


# ------------------------------------------------------ Brazil-style hygiene

def negative_cutoff(ts: float, now: float | None = None, years: int = NEGATIVE_RETENTION_YEARS) -> bool:
    """True if a negative record is past its retention window and must drop out
    of scoring and reports (Brazil CDC art. 43: 5 years, written notice)."""
    now = now if now is not None else _now()
    return float(ts) < now - years * 365 * _day()


def data_age_days(latest_event_ts: float | None, now: float | None = None) -> float | None:
    if latest_event_ts is None:
        return None
    now = now if now is not None else _now()
    return max(0.0, (now - float(latest_event_ts)) / _day())


# Maximum age of the newest record for a pull to be honoured.
#
# These are set to the reporting cadence the market can actually deliver, not to
# what a real-time bureau would prefer. Ethiopian banks report to the NBE's
# Public Credit Registry in monthly batches (CRB-01-2012), and India's AA
# ecosystem runs on account-statement cycles, so a file whose newest record is
# two weeks old is *normal*, not stale. A 7-day rule here would refuse the
# majority of legitimate originations and quietly push lenders back to asking
# borrowers for PDFs. Tighten these as feeds move to weekly or event-driven
# (Michu/Efoytya-scale digital lenders already report per NBE digital-loan
# rules, so those members can be contracted to shorter limits).
FRESHNESS_MAX_DAYS = {
    "origination": 45,        # one monthly reporting cycle + grace
    "insurance": 45,
    "account_management": 90, # servicing tolerates a quarter
    "collections": 60,        # but not a year: nobody is chased on stale balances
    "fraud": 7,               # fraud is the one purpose that needs near-live data
    "kyc": 180,               # identity attributes age slowly
    "self": 3650,             # Art. 25 access is never refused for staleness
}


def fresh_enough(purpose: str, age_days: float | None) -> bool:
    """Staleness is a product defect and a fairness defect: a score built on a
    400-day-old file is not the borrower's file. Refuse rather than mis-price."""
    if age_days is None:
        return False
    limit = FRESHNESS_MAX_DAYS.get(purpose)
    return True if limit is None else age_days <= limit


# ------------------------------------------------------------------ stats

def rail_stats(now: float | None = None) -> dict:
    """Rail health as the regulator and the board would both want to see it."""
    from . import db
    now = now if now is not None else _now()
    d30 = now - 30 * _day()
    def count(sql: str, p=()) -> int:
        """q1() returns a sqlite Row, which has no .get(); index defensively."""
        row = db.q1(sql, p)
        try:
            return int(row["c"]) if row is not None else 0
        except (IndexError, KeyError, TypeError, ValueError):
            return 0
    q = count
    ages = [r["data_age_days"] for r in db.q(
        "SELECT data_age_days FROM inquiries WHERE ts > ? AND data_age_days IS NOT NULL", (d30,))]
    return {
        "artefacts_active": q("SELECT COUNT(*) AS c FROM consent_artefacts WHERE expires > ? AND revoked IS NULL", (round(now, 3),)),
        "artefacts_revoked": q("SELECT COUNT(*) AS c FROM consent_artefacts WHERE revoked IS NOT NULL"),
        "artefacts_partial": q("SELECT COUNT(*) AS c FROM consent_artefacts WHERE revoked_classes IS NOT NULL AND revoked IS NULL"),
        "sensitive_artefacts": q("SELECT COUNT(*) AS c FROM consent_artefacts WHERE data_classes LIKE '%photo%' OR data_classes LIKE '%fayda_profile%'"),
        "inquiries_30d": q("SELECT COUNT(*) AS c FROM inquiries WHERE ts > ?", (d30,)),
        "inquiries_refused_30d": q("SELECT COUNT(*) AS c FROM inquiries WHERE ts > ? AND billable = 0", (d30,)),
        "median_data_age_days": (sorted(ages)[len(ages) // 2] if ages else None),
        "disputes_open": q("SELECT COUNT(*) AS c FROM disputes WHERE state NOT IN ('corrected','upheld','closed')"),
        "disputes_overdue": len(overdue_disputes(now)),
        "reviews_pending": q("SELECT COUNT(*) AS c FROM automated_decisions WHERE review_requested IS NOT NULL AND reviewed_at IS NULL"),
        "filings_pending": q("SELECT COUNT(*) AS c FROM pcr_filings WHERE status='queued'"),
    }
