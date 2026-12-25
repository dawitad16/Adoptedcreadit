#!/usr/bin/env python3
"""Live HTTP test of the rail API — consent artefacts, strict pull, ledger,
disputes, Art. 31 review. Drives a running server (default :8000).

    ESKOR_BASE=http://127.0.0.1:8013 python3 scripts/rail_api_test.py
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("ESKOR_BASE", "http://127.0.0.1:8013").rstrip("/")
PASS = FAIL = 0


def call(method, path, body=None, token=None, key=None):
    req = urllib.request.Request(BASE + path, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Auth-Token", token)
    if key:
        req.add_header("X-API-Key", key)
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data=data, timeout=25) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        raw = e.read().decode() or "{}"
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, {"raw": raw[:200]}
    except Exception as e:                                  # noqa: BLE001
        return 0, {"error": str(e)}


def raw(path, token=None, key=None):
    """Non-JSON responses (the notice is text/plain, by design)."""
    req = urllib.request.Request(BASE + path)
    if token:
        req.add_header("X-Auth-Token", token)
    if key:
        req.add_header("X-API-Key", key)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status, r.read().decode(), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), {k.lower(): v for k, v in e.headers.items()}


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {str(detail)[:220]}")


print(f"rail API tests against {BASE}\n")

# ---- actors
st, demo = call("GET", "/api/demo/fins")
check("demo data available", st == 200 and demo.get("borrowers"), demo)
fin = demo["borrowers"][0]["fin"]
st, r = call("POST", "/api/borrowers/login", {"fayda_fin": fin, "pin": "1234"})
check("borrower login", st == 200 and r.get("token"), r)
tok = r.get("token", "")
borrower_id = r.get("borrower", {}).get("id")

SUF = f"{int(time.time() * 1000)}"          # re-runnable: fresh names each run
st, r = call("POST", "/api/institutions/register",
             {"name": f"Rail Test Bank {SUF}", "lender_type": "commercial_bank"})
check("institution registered", st == 200 and r.get("api_key"), r)
key = r.get("api_key", "")
inst_id = r.get("institution", {}).get("id")
st, r2 = call("POST", "/api/institutions/register",
              {"name": f"Rail Test MFIs {SUF}", "lender_type": "microfinance"})
key2, inst2 = r2.get("api_key", ""), r2.get("institution", {}).get("id")

# ---- policy surfaces
st, terms = call("GET", "/api/rail/terms")
check("GET /api/rail/terms", st == 200 and "purposes" in terms, terms)
check("terms publish the sensitive-class rule",
      terms.get("data_classes", {}).get("photo", {}).get("sensitive") is True, terms.get("data_classes"))
check("terms disclose pricing", terms.get("pricing_etb", {}).get("origination") == 45, terms.get("pricing_etb"))
st, s1 = call("GET", "/api/rail/stats")
check("GET /api/rail/stats is public", st == 200 and "artefacts_active" in s1, s1)

# ---- consent grant
st, c = call("POST", "/api/rail/consents",
             {"institution_id": inst_id, "purpose": "origination",
              "data_classes": ["credit_conduct", "payment_events"],
              "window_days": 180, "data_life_days": 60, "fetch_frequency": "once"},
             token=tok)
check("consent granted over HTTP", st == 200 and c.get("consent", {}).get("id"), c)
art = c.get("consent", {}).get("id", "")
check("grant returned a receipt", "you_may" in json.dumps(c.get("receipt", {})), c.get("receipt"))

st, bad = call("POST", "/api/rail/consents",
               {"institution_id": inst_id, "purpose": "origination",
                "data_classes": ["photo"]}, token=tok)
check("sensitive class refused without written ack",
      st == 400 and "written" in json.dumps(bad).lower(), bad)
st, ok_s = call("POST", "/api/rail/consents",
                {"institution_id": inst_id, "purpose": "kyc", "data_classes": ["photo"],
                 "window_days": 7, "data_life_days": 7, "written_ack": True}, token=tok)
check("sensitive class granted with written ack", st == 200, ok_s)
art_kyc = ok_s.get("consent", {}).get("id", "")

st, lst = call("GET", "/api/rail/consents", token=tok)
check("consents listed for the subject", st == 200 and len(lst.get("consents", [])) >= 2, lst)
check("listed consent reports signature validity",
      all(x.get("signature_valid") for x in lst.get("consents", [])), lst.get("consents"))

# ---- the strict pull
st, pull = call("GET", f"/api/rail/pull/borrower/{borrower_id}?purpose=origination&artefact={art}", key=key)
check("rail pull succeeds with a valid artefact",
      st == 200 and isinstance(pull.get("score"), int), pull)
if st == 200:
    rl = pull.get("rail", {})
    check("pull reports the consent basis", rl.get("basis") == "artefact", rl)
    check("pull emits both scales",
          isinstance(pull.get("score_institution_scale"), int) and
          300 <= pull["score_institution_scale"] <= 900, pull.get("score_institution_scale"))
    check("pull lists released classes", rl.get("released_classes"), rl)
    check("pull carries the metered price", rl.get("price_etb") == 45, rl)
    check("pull carries an inquiry id", isinstance(rl.get("inquiry_id"), int), rl)
    check("pull carries reason codes", isinstance(pull.get("reason_codes"), list), pull.get("reason_codes"))
    check("pull never leaks the FIN or phone",
          fin not in json.dumps(pull) and not pull.get("borrower", {}).get("phone"),
          json.dumps(pull)[:160])
    check("standing notice duty flagged off for artefact path",
          rl.get("notice_required") is False, rl)

st, nopull = call("GET", f"/api/rail/pull/borrower/{borrower_id}?purpose=origination", key=key)
# Brazil's opt-out default: origination is allowed on the standing enrolment, so
# the pull succeeds and the notification duty is raised instead.
check("standing enrolment serves an artefact-free origination read",
      st == 200 and nopull.get("rail", {}).get("basis") == "standing", f"{st} {nopull}")
check("artefact-free read raises the notice duty",
      nopull.get("rail", {}).get("notice_required") is True, nopull.get("rail"))
check("artefact-free read bills at the origination rate",
      nopull.get("rail", {}).get("price_etb") == 45, nopull.get("rail"))
st, wrongp = call("GET",
                  f"/api/rail/pull/borrower/{borrower_id}?purpose=fraud&artefact={art}", key=key)
check("purpose mismatch refused", st == 403 and "E_PURPOSE" in json.dumps(wrongp), wrongp)
st, other = call("GET",
                 f"/api/rail/pull/borrower/{borrower_id}?purpose=origination&artefact={art}", key=key2)
check("a different institution cannot use someone else's consent",
      st == 403 and "E_RECIPIENT" in json.dumps(other), other)

# ---- standing (opt-out) path + notification duty
st, serv = call("GET",
                f"/api/rail/pull/borrower/{borrower_id}?purpose=account_management", key=key)
check("standing enrolment permits servicing read",
      st == 200 and serv.get("rail", {}).get("basis") == "standing", f"{st} {serv}")
if st == 200:
    check("standing read flags the notice duty",
          serv["rail"].get("notice_required") is True, serv["rail"])
    check("standing read never releases sensitive classes",
          not (set(serv["rail"].get("released_classes", [])) & {"photo", "phone", "sms", "fayda_profile"}),
          serv["rail"].get("released_classes"))
st, sens = call("GET",
                f"/api/rail/pull/borrower/{borrower_id}?purpose=origination&classes=photo", key=key)
check("sensitive class without an artefact is refused over HTTP",
      st == 403 and "SENSITIVE" in json.dumps(sens), sens)

# ---- who-seen ledger
st, seen = call("GET", "/api/rail/seen", token=tok)
check("subject can enumerate every read", st == 200 and len(seen.get("seen", [])) >= 4, seen)
check("refusals appear in the ledger too",
      any(x.get("refusal") for x in seen.get("seen", [])),
      [x.get("refusal") for x in seen.get("seen", [])])
check("ledger names the purpose",
      all(x.get("purpose") for x in seen.get("seen", [])), seen.get("seen", [])[:1])

# ---- billing follows the ledger
st, inv = call("GET", "/api/rail/invoices", key=key)
check("invoice derives from billable inquiries only",
      st == 200 and inv.get("total_etb", 0) > 0, inv)
_billable = [x for x in seen.get("seen", [])
             if x.get("institution_id") == inst_id and not x.get("refusal")]
_refused = [x for x in seen.get("seen", [])
            if x.get("institution_id") == inst_id and x.get("refusal")]
# this institution was refused twice (unconsented sensitive class, purpose
# mismatch); the E_RECIPIENT row belongs to the second institution, not ours
check("refusals by this institution are in its own ledger view", len(_refused) >= 2,
      [x.get("refusal") for x in seen.get("seen", [])])
check("refusals from other members are visible to the subject too",
      any("E_RECIPIENT" in (x.get("refusal") or "") for x in seen.get("seen", [])),
      [x.get("refusal") for x in seen.get("seen", [])])
check("invoice totals only the billable rows",
      sum(l["count"] for l in inv.get("lines", [])) == len(_billable),
      f"invoice={sum(l['count'] for l in inv.get('lines', []))} billable={len(_billable)}")
check("every ledger row names the institution",
      all(x.get("institution") for x in seen.get("seen", [])), seen.get("seen", [])[:1])

# ---- disputes
st, d = call("POST", "/api/rail/disputes",
             {"field": "account:1", "claim": "This account is not mine.",
              "institution_id": inst_id}, token=tok)
check("dispute opened", st == 200 and d.get("dispute", {}).get("id"), d)
did = d.get("dispute", {}).get("id", "")
check("dispute states the SLA", d.get("must_be_resolved_by"), d)
st, after = call("GET", f"/api/rail/pull/borrower/{borrower_id}?purpose=origination&artefact={art}", key=key)
check("disputed line excluded from the next pull",
      st == 200 and after.get("rail", {}).get("disputed_lines_excluded", 0) >= 1,
      after.get("rail") if st == 200 else after)
st, dv = call("POST", f"/api/rail/disputes/{did}/state", {"state": "acknowledged"}, key=key)
check("furnisher can advance its own dispute", st == 200, dv)
st, badadv = call("POST", f"/api/rail/disputes/{did}/state", {"state": "nonsense"}, key=key)
check("invalid dispute state rejected", st >= 400, badadv)

# ---- give-to-get
st, ent = call("GET", "/api/rail/entitlements", key=key2)
check("entitlements reported", st == 200 and "filed_90d" in ent, ent)
check("pilot tier is currently free", ent.get("free") is True, ent)
st, f = call("POST", "/api/rail/filings",
             {"subject_ref": "tok_abc", "record_kind": "positive",
              "payload": {"balance": 12000, "dpd": 0}}, key=key2)
check("record filed", st == 200 and f.get("ok"), f)
st, fl = call("GET", "/api/rail/filings", key=key2)
check("filings enumerated", st == 200 and fl.get("by_kind"), fl)

# ---- Art. 31 + adverse-action notice through the API
st, dec = call("GET", "/api/rail/decisions", token=tok)
check("decision log readable", st == 200, dec)
_ok_reads = [x for x in seen.get("seen", [])
             if x.get("institution_id") == inst_id and not x.get("refusal") and x.get("id")]
iq = _ok_reads[0]["id"] if _ok_reads else None
st, lg = call("POST", "/api/rail/decisions",
              {"borrower_id": borrower_id, "inquiry_id": iq, "outcome": "decline",
               "band": "poor", "score_emitted": 38,
               "reason_codes": ["ph_late", "ut_pct"]}, key=key)
check("institution can log its automated decision", st == 200 and lg.get("decision_id"), lg)
check("the rail hands back the notice it owes", "ADVERSE ACTION NOTICE" in json.dumps(lg), str(lg)[:140])
check("notice names the main criteria", "Main criteria" in lg.get("notice", ""), str(lg.get("notice", ""))[:120])
check("notice states the Art. 31 route", "/review" in lg.get("notice", "") and "Human review" in lg.get("notice", ""),
      lg.get("notice", "")[:200])
check("decline carries a review right", lg.get("review_right") is True, lg)
check("notice digest returned", len(lg.get("notice_hash", "")) == 64, lg.get("notice_hash"))
did_dec = lg.get("decision_id", "")
import hashlib
st, ntext, nhdr = raw(f"/api/rail/decisions/{did_dec}/notice", token=tok)
check("subject can retrieve the notice as text",
      st == 200 and "ADVERSE ACTION NOTICE" in ntext, f"{st} {ntext[:120]}")
check("notice reproduces byte-identically",
      hashlib.sha256(ntext.encode()).hexdigest() == lg.get("notice_hash"),
      f"stored={lg.get('notice_hash')} recomputed={hashlib.sha256(ntext.encode()).hexdigest()}")
check("rail attests the digest in a header",
      nhdr.get("x-notice-digest-matches") == "true", list(nhdr)[:6])
st2, ntext2, _ = raw(f"/api/rail/decisions/{did_dec}/notice", token=tok)
check("a second fetch is identical (no live-file drift)", ntext == ntext2, ntext2[:90])
# log in as a DIFFERENT borrower and try to read this notice
_fin_b = None
for _b in demo["borrowers"][1:]:
    _st, _r = call("POST", "/api/borrowers/register", {}) if False else (0, {})
    break
_st, _lst = call("GET", "/api/demo/borrowers")
_alt = [b for b in _lst.get("borrowers", []) if b.get("id") != borrower_id]
if _alt:
    _fin_alt = _alt[0].get("fin") or _alt[0].get("fayda_fin")
    _st2, _r2 = call("POST", "/api/borrowers/login", {"fayda_fin": _fin_alt, "pin": "1234"})
    _tok_alt = _r2.get("token", "")
    if _st2 == 200 and _tok_alt:
        st3, _, _ = raw(f"/api/rail/decisions/{did_dec}/notice", token=_tok_alt)
        check("another subject cannot read someone else's notice", st3 in (401, 404), st3)
    else:
        check("another subject cannot read someone else's notice",
              raw(f"/api/rail/decisions/{did_dec}/notice", token="")[0] == 401, "no second session")
else:
    check("another subject cannot read someone else's notice",
          raw(f"/api/rail/decisions/{did_dec}/notice", token="")[0] == 401, "unauthenticated -> 401")
st, rvt = call("POST", f"/api/rail/decisions/{did_dec}/review", token=tok)
check("Art. 31 human review request accepted", st == 200 and rvt.get("ok"), rvt)
st, dl = call("GET", "/api/rail/decisions", token=tok)
_mine = [x for x in dl.get("decisions", []) if x["id"] == did_dec]
check("decision now shows review queued", _mine and _mine[0]["review_requested"], _mine)
st, un = call("POST", "/api/rail/decisions",
              {"borrower_id": borrower_id, "outcome": "decline", "score_emitted": 20}, key=key)
check("a decision with no linked read is refused", st == 400 and "unlinked" in json.dumps(un), un)
st, forg = call("POST", "/api/rail/decisions",
                {"borrower_id": borrower_id, "inquiry_id": iq, "outcome": "decline",
                 "score_emitted": 20}, key=key2)
check("cannot log a decision against another lender's read",
      st == 403 and "E_LINKAGE" in json.dumps(forg), forg)
st, appr = call("POST", "/api/rail/decisions",
                {"borrower_id": borrower_id, "inquiry_id": iq, "outcome": "approve",
                 "band": "excellent", "score_emitted": 94, "reason_codes": ["ph_clean"]}, key=key)
check("approved decisions carry no review right", appr.get("review_right") is False, appr)
st, norvt = call("POST", f"/api/rail/decisions/{appr.get('decision_id','x')}/review", token=tok)
check("review cannot be requested on an approval", st >= 400, norvt)
st, badout = call("POST", "/api/rail/decisions",
                  {"borrower_id": borrower_id, "inquiry_id": iq, "outcome": "maybe"}, key=key)
check("unknown decision outcome rejected", st == 400, badout)

# ---- revocation ends the flow
st, rv = call("POST", f"/api/rail/consents/{art}/revoke", {"data_classes": ["payment_events"]}, token=tok)
check("partial revocation accepted", st == 200 and "payment_events" in json.dumps(rv), rv)
st, p2 = call("GET",
              f"/api/rail/pull/borrower/{borrower_id}?purpose=origination&artefact={art}"
              f"&classes=payment_events", key=key)
check("withdrawn class is now refused", st == 403 and "E_SCOPE" in json.dumps(p2), p2)
st, rv2 = call("POST", f"/api/rail/consents/{art}/revoke", {}, token=tok)
check("full revocation accepted", st == 200, rv2)
st, p3 = call("GET", f"/api/rail/pull/borrower/{borrower_id}?purpose=origination&artefact={art}", key=key)
check("revoked consent blocks the pull", st == 403 and "E_REVOKED" in json.dumps(p3), p3)

# ---- portability + summary
st, ex = call("GET", "/api/rail/export.json", token=tok)
check("Art. 32 export carries consents and ledger",
      st == 200 and "consents" in ex and "inquiries" in ex, list(ex)[:8] if st == 200 else ex)
check("export is machine-labelled", ex.get("document") == "eskor.rail.portability.v1", ex.get("document"))
st, sm = call("GET", "/api/rail/summary", token=tok)
check("summary counts active consents", st == 200 and "consents_active" in sm, sm)
st, st2 = call("GET", "/api/rail/stats")
check("stats reflect the traffic", st2.get("inquiries_30d", 0) >= 6, st2)

# ---- auth boundaries
st, _ = call("GET", "/api/rail/consents")
check("consents require a borrower session", st == 401, st)
st, _ = call("GET", "/api/rail/invoices")
check("invoices require an institution key", st == 401, st)
st, _ = call("GET", f"/api/rail/pull/borrower/{borrower_id}")
check("pull requires an API key", st == 401, st)
st, kyc = call("GET", f"/api/rail/pull/borrower/{borrower_id}?purpose=kyc&artefact={art_kyc}", key=key)
check("kyc artefact can be honoured for its own purpose",
      st == 200 and kyc.get("rail", {}).get("purpose") == "kyc", f"{st} {kyc}")

print(f"\nRAIL API TESTS: {PASS} passed, {FAIL} failed")
print("RAIL API OK" if not FAIL else "RAIL API FAILED")
sys.exit(1 if FAIL else 0)
