#!/usr/bin/env python3
"""ESKOR rail layer tests — consent artefacts, inquiry ledger, disputes, Art. 31.

These are the invariants that make the rail lawful to operate under Proclamation
1321/2024 and NBE Directive SBB/94/2025, so they are written as *refusals*:
every test asserts that data does NOT flow when it should not.

    ESKOR_DATA_DIR=/tmp/rail-test python3 scripts/rail_test.py

Run against a throwaway data directory; never point it at a live borrower file.
"""
import json
import os
import pathlib
import subprocess
import sys
import time

if __name__ == "__main__":
    ROOT = pathlib.Path(__file__).resolve().parents[1]
    os.environ.setdefault("ESKOR_DATA_DIR", "/tmp/rail-test")
    if os.environ["ESKOR_DATA_DIR"] == "/tmp/rail-test":
        subprocess.run(["rm", "-rf", "/tmp/rail-test"], check=False)
    sys.path.insert(0, str(ROOT))

from backend import db, rail, security, simulator          # noqa: E402

PASS, FAIL = 0, 0
DAY = 86400.0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def section(t):
    print(f"\n== {t} ==")


# ------------------------------------------------------------------ bootstrap
db.init_db()
try:
    simulator.seed()
except Exception as e:                                     # already seeded
    print(f"  (seed: {e})")
NOW = time.time()
BID = int(db.q1("SELECT id FROM borrowers ORDER BY id LIMIT 1")["id"])
IID = int(db.q1("SELECT id FROM institutions ORDER BY id LIMIT 1")["id"])
OTHER = int(db.q1("SELECT id FROM institutions ORDER BY id DESC LIMIT 1")["id"])
FIN_BI = db.q1("SELECT fin_bi FROM borrowers WHERE id=?", (BID,))["fin_bi"]
check("rail schema installed", db.q1(
    "SELECT name FROM sqlite_master WHERE name='consent_artefacts'") is not None)

# ------------------------------------------------------- 1. artefact issuance
section("1. consent artefact issuance and signature")
a = rail.create_artefact(BID, purpose="origination",
                         data_classes=["credit_conduct", "payment_events"],
                         recipient_id=IID, notify_url="https://rail.example/notify",
                         window_days=180, data_life_days=60, fin_bi=FIN_BI)
check("artefact issued with id", str(a["id"]).startswith("ca_"))
check("signature verifies", rail.verify_artefact(a["id"]))
check("classes stored sorted", json.loads(a["data_classes"]) == ["credit_conduct", "payment_events"])

# unbundled consent (Art. 8): a sensitive class cannot ride along
try:
    rail.create_artefact(BID, purpose="origination",
                         data_classes=["credit_conduct", "photo"],
                         recipient_id=IID, notify_url="https://rail.example/notify")
    check("sensitive class cannot be bundled", False, "no exception raised")
except rail.RailError as e:
    check("sensitive class cannot be bundled", "bundled" in str(e).lower() or "separately" in str(e).lower(), str(e))

b_ph = rail.create_artefact(BID, purpose="kyc", data_classes=["photo"],
                            recipient_id=IID, notify_url="https://rail.example/notify",
                            window_days=7, data_life_days=7)
check("sensitive class OK in its own artefact", rail.verify_artefact(b_ph["id"]))

for bad, kw in [("unknown purpose", dict(purpose="marketing")),
                ("unknown data class", dict(data_classes=["astrology"])),
                ("empty classes", dict(data_classes=[])),
                ("missing notify_url", dict(notify_url="rail.example")),
                ("window too long", dict(window_days=99999)),
                ("data-life too long", dict(data_life_days=99999)),
                ("bad frequency", dict(fetch_frequency="always"))]:
    try:
        rail.create_artefact(BID, purpose=kw.pop("purpose", "origination"),
                             data_classes=kw.pop("data_classes", ["credit_conduct"]),
                             recipient_id=IID,
                             notify_url=kw.pop("notify_url", "https://rail.example/notify"),
                             **kw)
        check(f"rejects {bad}", False, "no exception")
    except rail.RailError:
        check(f"rejects {bad}", True)

# ------------------------------------------------------- 2. tamper evidence
section("2. tamper evidence on stored consent")
db.run("UPDATE consent_artefacts SET purpose='fraud' WHERE id=?", (a["id"],))
check("silently edited purpose fails verification", rail.verify_artefact(a["id"]) is False)
ok, why, _ = rail.validate_for_release(a["id"], purpose="fraud", need_classes=["credit_conduct"],
                                       institution_id=IID, now=NOW)
check("tampered artefact is refused", (not ok) and why.startswith("E_SIGNATURE"), why)
db.run("UPDATE consent_artefacts SET purpose='origination' WHERE id=?", (a["id"],))
check("restored original verifies again", rail.verify_artefact(a["id"]))

# ------------------------------------------------- 3. domain separation
section("3. signature domain separation")
payload = rail.canonical_json({"id": "x", "purpose": "origination"})
rsig = security.sign_rail_payload(payload)
ssig = security.sign_seal(1, 1000.0, "hash", "prev")
check("rail sig is not a valid audit seal", security.verify_seal(rsig, 1, 1000.0, "hash", "prev") is False)
check("audit seal is not a valid rail sig", security.verify_rail_payload(ssig, payload) is False)
check("rail sig verifies against its own payload", security.verify_rail_payload(rsig, payload))
check("rail sig rejects a changed payload", security.verify_rail_payload(rsig, payload + b" ") is False)

# ----------------------------------------------------- 4. the release gate
section("4. release gate (fail-closed)")
cases = [
    ("allows the consented combination", dict(artefact_id=a["id"], purpose="origination",
     need_classes=["credit_conduct"], institution_id=IID), True, "ok"),
    ("self access needs no artefact", dict(artefact_id=None, purpose="self",
     need_classes=["credit_conduct"], institution_id=IID), True, "self_access"),
    ("refuses with no artefact", dict(artefact_id=None, purpose="origination",
     need_classes=["credit_conduct"], institution_id=IID), False, "E_NO_CONSENT"),
    ("refuses a different institution", dict(artefact_id=a["id"], purpose="origination",
     need_classes=["credit_conduct"], institution_id=OTHER), False, "E_RECIPIENT"),
    ("refuses a different purpose", dict(artefact_id=a["id"], purpose="collections",
     need_classes=["credit_conduct"], institution_id=IID), False, "E_PURPOSE"),
    ("refuses an unconsented class", dict(artefact_id=a["id"], purpose="origination",
     need_classes=["credit_conduct", "income_estimate"], institution_id=IID), False, "E_SCOPE"),
    ("refuses after expiry", dict(artefact_id=a["id"], purpose="origination",
     need_classes=["credit_conduct"], institution_id=IID,
     now=NOW + 400 * DAY), False, "E_EXPIRED"),
    ("refuses an unknown purpose", dict(artefact_id=a["id"], purpose="marketing",
     need_classes=["credit_conduct"], institution_id=IID), False, "E_UNKNOWN_PURPOSE"),
    ("refuses an unknown class", dict(artefact_id=a["id"], purpose="origination",
     need_classes=["astrology"], institution_id=IID), False, "E_UNKNOWN_CLASS"),
    ("refuses a nonexistent artefact", dict(artefact_id="ca_nope", purpose="origination",
     need_classes=["credit_conduct"], institution_id=IID), False, "E_NO_CONSENT"),
]
for name, kw, want_ok, want_reason in cases:
    now = kw.pop("now", NOW)
    ok, why, _ = rail.validate_for_release(**kw, now=now)
    check(name, ok is want_ok and why.startswith(want_reason), f"{ok}/{why}")

# ------------------------------------------- 4b. the composite authoriser
section("4b. authorize_pull: the one decision point")
BR = lambda: db.q1("SELECT * FROM borrowers WHERE id=?", (BID,))
db.run("INSERT OR REPLACE INTO member_terms(institution_id, tier, free_through, joined,"
       " updated, neutrality_ack, min_filed_rows_90d) VALUES(?,?,?,?,?,?,?)",
       (IID, "anchor", NOW + 365 * DAY, NOW, NOW, NOW, 1))
r_art = rail.authorize_pull(borrower_row=BR(), institution_id=IID, purpose="origination",
                            artefact_id=a["id"], need_classes=["credit_conduct"], now=NOW)
check("artefact basis reported", r_art["ok"] and r_art["basis"] == "artefact", str(r_art))
check("artefact path releases consented classes",
      r_art["released"] == ["credit_conduct"], str(r_art))
r_std = rail.authorize_pull(borrower_row=BR(), institution_id=IID,
                            purpose="account_management", now=NOW)
check("standing enrolment authorises ordinary classes",
      r_std["ok"] and r_std["basis"] == "standing" and
      set(r_std["released"]) <= set(rail.STANDING_CLASSES), str(r_std))
check("standing path never releases sensitive classes",
      not (set(r_std["released"]) & rail.SENSITIVE_CLASSES), str(r_std["released"]))
r_sens = rail.authorize_pull(borrower_row=BR(), institution_id=IID, purpose="origination",
                             need_classes=["photo"], now=NOW)
check("sensitive class without an artefact is refused",
      (not r_sens["ok"]) and r_sens["reason"] == "E_SENSITIVE_ARTEFACT_REQUIRED", str(r_sens))
r_kyc = rail.authorize_pull(borrower_row=BR(), institution_id=IID, purpose="kyc", now=NOW)
check("purpose outside the standing set needs an artefact",
      (not r_kyc["ok"]) and r_kyc["reason"] == "E_PURPOSE_STANDING", str(r_kyc))
other_row = db.q1("SELECT * FROM borrowers WHERE id<>? LIMIT 1", (BID,))
if other_row:
    r_sub = rail.authorize_pull(borrower_row=other_row, institution_id=IID,
                                purpose="origination", artefact_id=a["id"],
                                need_classes=["credit_conduct"], now=NOW)
    check("a valid artefact cannot be replayed onto another subject",
          (not r_sub["ok"]) and r_sub["reason"] == "E_SUBJECT", str(r_sub))
r_norec = rail.authorize_pull(borrower_row=BR(), institution_id=999,
                              purpose="account_management", now=NOW)
check("non-member institution is refused",
      (not r_norec["ok"]) and r_norec["reason"].startswith("E_NOT_MEMBER"), str(r_norec))
check("self access sees every class", rail.authorize_pull(
    borrower_row=BR(), institution_id=IID, purpose="self", now=NOW)["released"]
    == sorted(rail.DATA_CLASSES))
check("latest_data_ts reads payment_events.ts",
      isinstance(rail.latest_data_ts("borrower", BID), float))
biz_id = int(db.q1("SELECT id FROM businesses ORDER BY id LIMIT 1")["id"])
r_thin = rail.authorize_pull(borrower_row=BR(), institution_id=IID, purpose="origination",
                             artefact_id=a["id"], subject_type="business",
                             subject_id=biz_id, now=NOW)
check("thin files are flagged, not refused",
      "thin_file" in r_thin and not r_thin.get("reason", "").startswith("E_STALE"), str(r_thin))
# a member whose free-through grant has expired and who has filed nothing
db.run("INSERT OR REPLACE INTO member_terms(institution_id, tier, free_through, joined,"
       " updated, neutrality_ack, min_filed_rows_90d) VALUES(?,?,?,?,?,?,?)",
       (OTHER, "standard", NOW - DAY, NOW - 400 * DAY, NOW, NOW, 25))
a_oth = rail.create_artefact(BID, purpose="origination", data_classes=["credit_conduct"],
                             recipient_id=OTHER, notify_url="https://r/n", now=NOW)
r_rec = rail.authorize_pull(borrower_row=BR(), institution_id=OTHER, purpose="origination",
                            artefact_id=a_oth["id"], need_classes=["credit_conduct"], now=NOW)
check("member that files nothing is refused",
      (not r_rec["ok"]) and "E_RECIPROCITY" in r_rec["reason"], str(r_rec))
# consent and membership both still good; only the file has gone past its limit
r_stale = rail.authorize_pull(borrower_row=BR(), institution_id=IID, purpose="origination",
                              artefact_id=a["id"], need_classes=["credit_conduct"],
                              now=NOW + 120 * DAY)
check("file whose newest record is past the limit is refused",
      (not r_stale["ok"]) and r_stale["reason"] == "E_STALE", str(r_stale))
check("consent checks precede entitlement checks",
      rail.authorize_pull(borrower_row=BR(), institution_id=OTHER, purpose="origination",
                          artefact_id=a["id"], need_classes=["credit_conduct"],
                          now=NOW)["reason"].startswith("E_RECIPIENT"))

# ------------------------------------------------ 5. revocation granularity
section("5. revocation (India para 20)")
c = rail.create_artefact(BID, purpose="account_management",
                         data_classes=["credit_conduct", "payment_events", "inquiries"],
                         recipient_id=IID, notify_url="https://rail.example/notify")
rail.revoke(c["id"], drop_classes=["inquiries"], now=NOW)
ok1, _, _ = rail.validate_for_release(c["id"], purpose="account_management",
                                      need_classes=["credit_conduct"], institution_id=IID, now=NOW)
ok2, why2, _ = rail.validate_for_release(c["id"], purpose="account_management",
                                         need_classes=["inquiries"], institution_id=IID, now=NOW)
check("consented class still flows after partial revoke", ok1)
check("dropped class is refused", (not ok2) and why2.startswith("E_SCOPE"), why2)
check("other classes unaffected", rail.validate_for_release(
    c["id"], purpose="account_management", need_classes=["payment_events"],
    institution_id=IID, now=NOW)[0])
try:
    rail.revoke(c["id"], drop_classes=["photo"], now=NOW)
    check("cannot revoke a class never granted", False, "no exception")
except rail.RailError:
    check("cannot revoke a class never granted", True)
rail.revoke(c["id"], now=NOW)
ok3, why3, _ = rail.validate_for_release(c["id"], purpose="account_management",
                                         need_classes=["credit_conduct"],
                                         institution_id=IID, now=NOW)
check("full revocation stops everything", (not ok3) and why3.startswith("E_REVOKED"), why3)

# ------------------------------------------------------- 6. inquiry ledger
section("6. inquiry ledger, who-seen, billing")
iid1 = rail.log_inquiry(subject_type="borrower", subject_id=BID, institution_id=IID,
                        purpose="origination", artefact_id=a["id"],
                        released=["credit_conduct"], data_age_days=2.0, latency_ms=40, now=NOW)
iid2 = rail.log_inquiry(subject_type="borrower", subject_id=BID, institution_id=IID,
                        purpose="account_management", artefact_id=None,
                        released=[], suppressed="E_NO_CONSENT", billable=False, now=NOW + 1)
check("inquiry ids returned", iid1 > 0 and iid2 > iid1)
seen = rail.who_seen("borrower", BID)
check("borrower can enumerate who saw the file", len(seen) >= 2 and
      all("purpose" in s for s in seen))
db.run("INSERT OR REPLACE INTO member_terms(institution_id, tier, free_through, joined,"
       " updated, neutrality_ack) VALUES(?,?,?,?,?,?)", (IID, "anchor", NOW + 365 * DAY, NOW, NOW, NOW))
inv = rail.invoice_summary(IID, NOW - DAY, NOW + DAY)
check("invoice counts only billable rows",
      sum(l["count"] for l in inv["lines"]) == 1, json.dumps(inv))
check("invoice priced in ETB from member terms",
      inv["total_etb"] == 45.0, str(inv["total_etb"]))

# -------------------------------------------------------- 7. entitlements
section("7. give-to-get reciprocity")
g = rail.check_give_to_get(IID, now=NOW)
check("free-through anchor member may pull before filing", g["allowed"] and g["free"], str(g))
g2 = rail.check_give_to_get(OTHER, now=NOW)
check("unknown institution has no entitlement", g2["allowed"] is False, str(g2))
db.run("UPDATE member_terms SET free_through=? WHERE institution_id=?", (NOW - DAY, IID))
g3 = rail.check_give_to_get(IID, now=NOW)
check("expired grant + no filings is refused", g3["allowed"] is False and
      "E_RECIPROCITY" in g3["reason"], str(g3))
db.run("INSERT INTO pcr_filings(institution_id, subject_type, subject_ref, payload_enc,"
       " record_kind, asof, filed) VALUES(?,?,?,?,?,?,?)",
       (IID, "borrower", "tok_1", "e2.x:zz", "positive", NOW, NOW))
check("filing 1 record restores entitlement", rail.check_give_to_get(IID, now=NOW)["allowed"])

# ---------------------------------------------------------- 8. disputes
section("8. dispute workflow with a 30-day clock")
d = rail.open_dispute(BID, field="account:1", claim="This loan is not mine",
                      furnisher_institution_id=IID, now=NOW)
check("dispute opens with ack and due deadlines",
      abs((d["due_by"] - d["opened"]) - 30 * DAY) < 1 and
      abs((d["ack_by"] - d["opened"]) - 2 * DAY) < 1)
check("disputed line is visible to scoring", "account:1" in rail.disputed_lines("borrower", BID))
for st in ("acknowledged", "sent_to_furnisher", "verifying"):
    d = rail.advance_dispute(d["id"], st, now=NOW)
check("state machine advances", d["state"] == "verifying")
try:
    rail.advance_dispute(d["id"], "resolved", now=NOW)
    check("rejects an unknown state", False)
except rail.RailError:
    check("rejects an unknown state", True)
d = rail.advance_dispute(d["id"], "corrected", outcome="removed", notified=[IID, OTHER], now=NOW)
check("correction records prior pullers notified",
      json.loads(d["notified_institution_ids"]) == sorted([IID, OTHER]))
check("resolved line leaves the disputed set", "account:1" not in rail.disputed_lines("borrower", BID))
late = rail.open_dispute(BID, field="account:2", claim="wrong balance", now=NOW)
try:
    rail.advance_dispute(late["id"], "verifying", now=NOW + 40 * DAY)
    check("past-SLA advance is refused", False, "no exception")
except rail.RailError as e:
    check("past-SLA advance is refused", "E_SLA" in str(e), str(e))
check("overdue disputes are enumerable",
      any(x["id"] == late["id"] for x in rail.overdue_disputes(NOW + 40 * DAY)))

# ------------------------------------------------------- 9. Article 31
section("9. automated decisions and human review (Art. 31)")
dec = rail.record_automated_decision(borrower_id=BID, institution_id=IID, inquiry_id=iid1,
                                     artefact_id=a["id"], score_emitted=410, band="poor",
                                     reason_codes=["PH-01", "UT-02"], outcome="decline",
                                     notice_text="Declined. Main criteria: 30-89 DPD, utilisation.",
                                     now=NOW)
check("notice hash persisted", len(dec["notice_hash"] or "") == 64)
check("review right opens on a decline",
      rail.request_human_review(dec["id"], now=NOW)["review_requested"] is not None)
done = rail.close_human_review(dec["id"], reviewed_by="underwriter:1", outcome="reversed", now=NOW + DAY)
check("review closes with an outcome", done["review_outcome"] == "reversed")
appr = rail.record_automated_decision(borrower_id=BID, institution_id=IID, inquiry_id=None,
                                      artefact_id=None, score_emitted=780, band="excellent",
                                      reason_codes=["PH-00"], outcome="approve", now=NOW)
try:
    rail.request_human_review(appr["id"], now=NOW)
    check("review right is limited to declined decisions", False, "no exception")
except rail.RailError:
    check("review right is limited to declined decisions", True)
try:
    rail.close_human_review(dec["id"], reviewed_by="x", outcome="maybe", now=NOW)
    check("rejects an unknown review outcome", False)
except rail.RailError:
    check("rejects an unknown review outcome", True)

# ------------------------------------------------- 10. Brazil-style hygiene
section("10. retention and freshness")
check("negative record within 5 years is retained",
      rail.negative_cutoff(NOW - 4 * 365 * DAY, now=NOW) is False)
check("negative record past 5 years expires",
      rail.negative_cutoff(NOW - 6 * 365 * DAY, now=NOW) is True)
check("data age computed", abs(rail.data_age_days(NOW - 3 * DAY, now=NOW) - 3) < 0.01)
check("origination tolerates a monthly reporting cycle", rail.fresh_enough("origination", 12.0))
check("origination refuses data past a quarter", rail.fresh_enough("origination", 60.0) is False)
check("account management tolerates 12d", rail.fresh_enough("account_management", 12.0) is True)
check("fraud still needs near-live data", rail.fresh_enough("fraud", 12.0) is False)
check("missing data is never fresh", rail.fresh_enough("origination", None) is False)

# ---------------------------------------------------------- 11. statistics
section("11. rail stats")
# `c` above ended fully revoked, so it must count as revoked, not partial.
# Issue a artefact that is ONLY partially withdrawn to test the distinction.
pc = rail.create_artefact(BID, purpose="collections",
                          data_classes=["credit_conduct", "payment_events"],
                          recipient_id=IID, notify_url="https://rail.example/notify", now=NOW)
rail.revoke(pc["id"], drop_classes=["payment_events"], now=NOW)
st = rail.rail_stats(NOW)
for k in ("artefacts_active", "artefacts_revoked", "artefacts_partial", "sensitive_artefacts",
          "inquiries_30d", "median_data_age_days", "disputes_open", "disputes_overdue",
          "reviews_pending", "filings_pending"):
    check(f"stat present: {k}", k in st, str(sorted(st)))
check("active artefacts counted", st["artefacts_active"] >= 2, str(st["artefacts_active"]))
check("partial revocations counted separately", st["artefacts_partial"] >= 1, str(st))

# ----------------------------------------------------- 12. audit chain links
section("12. rail events are on the tamper-evident chain")
acts = [r["action"] for r in db.q("SELECT action FROM audit_log WHERE action LIKE 'consent.%' OR action LIKE 'dispute.%' OR action LIKE 'decision.%'")]
for want in ("consent.grant", "consent.revoke", "dispute.open", "dispute.state", "decision.review_request"):
    check(f"audit chain has {want}", want in acts, str(acts))
ver = db.q1("SELECT COUNT(*) AS c FROM audit_seals")["c"]
check("seals table still usable", ver >= 0)

print(f"\nRAIL TESTS: {PASS} passed, {FAIL} failed")
print("ALL RAIL INVARIANTS HOLD" if FAIL == 0 else "RAIL TESTS FAILED")
sys.exit(1 if FAIL else 0)
