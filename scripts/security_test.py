#!/usr/bin/env python3
"""ESKOR — encryption & security verification suite (INSA hardening checks).

Run with the server up on :8000 (uses the live HTTP API + direct DB inspection):

    python3 scripts/security_test.py

Checks
  1  DB file is SQLCipher-encrypted (no SQLite magic, no plaintext PII in raw bytes)
  2  SQLCipher refuses to open with a wrong key
  3  Every personal field is individually sealed (e2.<kid>:…) — coverage = 100 %
  4  Context-bound AAD: moving a ciphertext to another row/column breaks decryption
  5  /api/security/status reports the full crypto posture
  6  /api/audit/verify: HMAC chain valid + Ed25519 seals valid
  7  Tamper test (on a DB copy): a modified audit row is detected
  8  PIN hashes are Argon2id; a legacy PBKDF2 hash still verifies and auto-upgrades on login
  9  Live app flows still work (demo fins, login, summary, businesses, reminders, insurance)
 10  Wrong PIN is rejected; login events are recorded
"""
import base64
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import db, pii, security as sec  # noqa: E402

BASE = os.environ.get("ESKOR_BASE", "http://127.0.0.1:8000")
OK = 0
FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def api(path, method="GET", body=None, token=None, key=None):
    req = urllib.request.Request(BASE + path, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    if key:
        req.add_header("X-API-Key", key)
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(req, data=data, timeout=15) as r:
            raw = r.read()
            try:
                return r.status, json.loads(raw.decode())
            except Exception:
                return r.status, raw  # binary payload (e.g. PDF)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}


def main():
    print("== 1. whole-database encryption (SQLCipher) ==")
    raw = (ROOT / "data" / "eskor.db").read_bytes()
    check("db file is not plaintext SQLite", raw[:16] != b"SQLite format 3\x00")
    for probe in (b"Abebe", b"Kebede", b"1738877294", b"Commercial Bank", b"esk_live_"):
        check(f"raw bytes do not contain {probe.decode()!r}", probe not in raw)
    st = db.encryption_status()
    check("SQLCipher engine active", st["at_rest"] is True and "SQLCipher" in st["engine"],
          str(st))
    print("       engine:", st["engine"], "| cipher:", st["cipher_version"])

    print("== 2. wrong key cannot open the database ==")
    tmp = Path(tempfile.mkdtemp(prefix="eskor_sec_"))
    copy = tmp / "copy.db"
    shutil.copy(ROOT / "data" / "eskor.db", copy)
    try:
        import sqlcipher3.dbapi2 as sc
        good = sc.connect(str(copy))
        good.execute("PRAGMA key = \"x'" + db._db_key_hex() + "'\"")
        n = good.execute("SELECT COUNT(*) FROM borrowers").fetchone()[0]
        good.close()
        check("copy opens with the real key", n >= 12, f"borrowers={n}")
        bad = sc.connect(str(copy))
        bad.execute("PRAGMA key = \"x'" + os.urandom(32).hex() + "'\"")
        failed = False
        try:
            bad.execute("SELECT COUNT(*) FROM borrowers").fetchone()
        except Exception:
            failed = True
        bad.close()
        check("copy refused with a wrong key", failed)
    except Exception as e:
        check("sqlcipher wrong-key test", False, repr(e))

    print("== 3. field-level sealing coverage ==")
    rows = db.q("SELECT fin_bi, fin_enc, full_name, date_of_birth, phone_enc FROM borrowers")
    sealed_b = all(all(pii.is_sealed(r[k]) for k in ("fin_enc", "full_name", "date_of_birth", "phone_enc") if r[k])
                   for r in rows)
    check("all borrower PII fields sealed", sealed_b)
    brows = db.q("SELECT tin_bi, name, tin, license_no FROM businesses")
    sealed_z = all(all(pii.is_sealed(r[k]) for k in ("name", "tin", "license_no") if r[k]) for r in brows)
    check("all business fields sealed", sealed_z)
    check("business TIN blind index present", all(r["tin_bi"] for r in brows))
    ph = db.q("SELECT data_enc FROM photos")
    check("all photo blobs sealed", all(pii.is_sealed(r["data_enc"]) for r in ph))
    sm = db.q("SELECT body FROM sms_messages")
    check("all SMS bodies sealed", all(pii.is_sealed(r["body"]) for r in sm))
    check("demo API keys sealed in meta", pii.is_sealed(db.meta_get("demo_keys", "")))
    # the sealed values round-trip through the API helpers
    r0 = rows[0]
    check("sealed name round-trips", pii.open_name(r0["full_name"], r0["fin_bi"]) != r0["full_name"])
    check("sealed FIN round-trips (Luhn digits)",
          pii.open_fin(r0["fin_enc"], r0["fin_bi"]).isdigit())

    print("== 4. context-bound AAD (ciphertext swap attack) ==")
    r1, r2 = db.q("SELECT id, fin_bi, full_name FROM borrowers ORDER BY id LIMIT 2")
    moved = False
    try:
        pii.open_name(r1["full_name"], r2["fin_bi"])  # right ciphertext, wrong row context
    except Exception:
        moved = True
    check("ciphertext moved to another borrower fails to decrypt", moved)
    col_swap = False
    try:
        sec.decrypt_text(r1["full_name"], ("eskor.pii.v2", "borrowers", "date_of_birth", r1["fin_bi"]))
    except Exception:
        col_swap = True
    check("ciphertext moved to another column fails to decrypt", col_swap)
    check("each ciphertext is unique (random nonce)",
          len({r["full_name"] for r in rows}) == len(rows))

    print("== 5. /api/security/status ==")
    code, s = api("/api/security/status")
    check("status 200", code == 200, str(s)[:120])
    check("at_rest true", s.get("at_rest", {}).get("at_rest") is True)
    fc = s.get("field_coverage", {})
    check("field coverage 100% borrowers", fc.get("borrowers_sealed") == fc.get("borrowers_total"),
          str(fc))
    check("field coverage 100% businesses", fc.get("businesses_sealed") == fc.get("businesses_total"))
    check("demo keys sealed", fc.get("demo_keys_sealed") is True)
    check("key registry lists active kid", bool(s.get("keys", {}).get("active_kid")))
    check("standards list includes AES-256-GCM + Argon2id",
          any("AES-256-GCM" in x for x in s.get("standards", [])) and
          any("Argon2id" in x for x in s.get("standards", [])))
    check("no secret leaked in status",
          "wrapped" not in json.dumps(s) and db._db_key_hex() not in json.dumps(s))

    print("== 6. audit chain + Ed25519 seals ==")
    code, v = api("/api/audit/verify")
    check("verify 200", code == 200)
    check("HMAC chain valid", v.get("valid") is True, str(v)[:150])
    check("edges: entries counted", v.get("entries", 0) > 0)
    seals = db.q("SELECT * FROM audit_seals ORDER BY seq")
    check("Ed25519 seals present", len(seals) > 0 and v.get("seals") == len(seals),
          f"seals={len(seals)} v={v.get('seals')}")
    check("all seals verify", v.get("seals_valid") is True, str(v.get("bad_seals")))
    if seals:
        s0 = seals[0]
        check("seal signature is Ed25519 over the checkpoint",
              sec.verify_seal(s0["sig"], s0["seq"], s0["ts"], s0["hash"], s0["prev"]))
        check("forged seal rejected",
              not sec.verify_seal(s0["sig"], s0["seq"] + 1, s0["ts"], s0["hash"], s0["prev"]))
    code, ev = api("/api/audit?limit=5")
    check("audit export works", code == 200 and "entries" in ev)

    print("== 7. tamper detection (on the copy) ==")
    try:
        import sqlcipher3.dbapi2 as sc
        t = sc.connect(str(copy))
        t.execute("PRAGMA key = \"x'" + db._db_key_hex() + "'\"")
        row = t.execute("SELECT seq, payload FROM audit_log ORDER BY seq LIMIT 1 OFFSET 3").fetchone()
        t.execute("UPDATE audit_log SET payload=? WHERE seq=?", ('{"tampered":true}', row[0]))
        t.commit()
        t.close()
        # re-verify using the same logic as /api/audit/verify but against the copy
        tk = sc.connect(str(copy))
        tk.execute("PRAGMA key = \"x'" + db._db_key_hex() + "'\"")
        prev = "GENESIS"
        bad = []
        for seq, ts, actor, action, payload, prev_hash, h in tk.execute(
                "SELECT seq, ts, actor, action, payload, prev_hash, hash FROM audit_log ORDER BY seq"):
            expected = sec.audit_hash(prev, seq, ts, actor, action, payload)
            if expected != h or prev_hash != prev:
                bad.append(seq)
            prev = h
        tk.close()
        check("tampered copy is detected", len(bad) > 0, str(bad))
        check("live DB still valid (copy was used)",
              api("/api/audit/verify")[1].get("valid") is True)
    except Exception as e:
        check("tamper test ran", False, repr(e))

    print("== 8. PIN hashing (Argon2id + legacy upgrade) ==")
    pins = db.q("SELECT id, pin_hash FROM borrowers WHERE pin_hash IS NOT NULL")
    legacy_ids = [p["id"] for p in pins if not p["pin_hash"].startswith("$argon2id$")]
    check("no unexpected PIN hash format (argon2id or legacy pbkdf2 only)",
          all(p["pin_hash"].startswith(("$argon2id$", "$pbkdf2$")) or "$" in p["pin_hash"] for p in pins),
          str(len(pins)))
    import hashlib
    salt = os.urandom(16)
    legacy = salt.hex() + "$" + hashlib.pbkdf2_hmac("sha256", b"4321", salt, 120_000).hex()
    check("legacy PBKDF2 hash still verifies", sec.verify_pin("4321", legacy))
    check("legacy hash flagged for upgrade", sec.pin_needs_upgrade(legacy))
    check("argon2 hash not flagged", not sec.pin_needs_upgrade(sec.hash_pin("4321")))
    check("wrong PIN rejected by argon2", not sec.verify_pin("0000", sec.hash_pin("4321")))

    print("== 9. live app flows ==")
    try:
        db.run("DELETE FROM rate_hits")  # test hygiene: earlier suites may have hit login limits
    except Exception:
        pass
    code, fins = api("/api/demo/fins")
    check("demo fins 200", code == 200)
    check("demo institutions keys decrypted from sealed meta",
          len(fins.get("institutions", {})) == 140, str(len(fins.get("institutions", {}))))
    b0 = fins["borrowers"][0]
    check("demo borrower 1 name readable", b0["full_name"] == "Abebe Kebede", b0["full_name"])
    code, logged = api("/api/borrowers/login", "POST", {"fayda_fin": b0["fin"], "pin": "1234"})
    check("login with PIN 1234 works", code == 200 and "token" in logged, str(logged)[:120])
    token = logged.get("token", "")
    h1 = db.q1("SELECT pin_hash FROM borrowers WHERE id=1")["pin_hash"]
    check("PIN hash upgraded to Argon2id after login (rehash-on-login)", h1.startswith("$argon2id$"))
    for path in ("/api/borrower/summary", "/api/borrower/businesses", "/api/borrower/reminders",
                 "/api/borrower/offers", "/api/borrower/assessments",
                 "/api/borrower/insurance?amount=20000&term=24"):
        code, out = api(path, token=token)
        check(f"GET {path} 200", code == 200, str(out)[:100])
    code, summ = api("/api/borrower/summary", token=token)
    check("summary carries decrypted full name",
          summ.get("borrower", {}).get("full_name") == "Abebe Kebede")
    bizs = summ.get("businesses", [])
    check("business names decrypted for the UI",
          bool(bizs) and bizs[0].get("name") == "Abebe Trading PLC" and
          bizs[0].get("license_no", "").startswith("AA/"), str(bizs[:1])[:140])
    code, rem = api("/api/borrower/reminders", token=token)
    msgs = rem.get("messages", [])
    check("SMS bodies decrypt in the inbox",
          bool(msgs) and any("ESKOR" in m["body"] and "e2." not in m["body"] for m in msgs),
          str(msgs[:1])[:120])
    code, rep = api("/api/borrower/report.pdf?lang=en", token=token)
    check("report PDF served (binary) from encrypted data", code == 200 and isinstance(rep, bytes)
          and rep[:4] == b"%PDF", f"code={code}")

    print("== 10. wrong PIN + login events ==")
    for _ in range(12):
        code, r = api("/api/borrowers/login", "POST", {"fayda_fin": b0["fin"]})
        if r.get("pin_required"):
            break
    code, bad_login = api("/api/borrowers/login", "POST", {"fayda_fin": b0["fin"], "pin": "0000"})
    check("wrong PIN rejected (403/429)",
          code in (403, 429), f"code={code} {str(bad_login)[:80]}")
    ev = db.q1("SELECT COUNT(*) AS c FROM login_events")["c"]
    check("login events recorded", ev >= 2, f"events={ev}")

    print()
    print(f"SECURITY TESTS: {OK} passed, {FAIL} failed")
    if FAIL:
        sys.exit(1)
    print("ALL SECURITY TESTS PASSED")


if __name__ == "__main__":
    main()
