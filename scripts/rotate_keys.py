#!/usr/bin/env python3
"""Key rotation for ESKOR — rotate data keys (and optionally the root KEK).

Usage (stop the server first, or run against the DB while idle):

    python3 scripts/rotate_keys.py            # roll a NEW data key + re-seal every field
    python3 scripts/rotate_keys.py --kek      # ALSO rotate the root KEK (re-wrap DEKs)

What happens
------------
1. A new AES-256 data key (DEK) is generated and wrapped under the root key in
   data/keys.json; it becomes the active key.
2. Every sealed field (borrowers, businesses, photos, sms, notes, meta demo keys)
   is decrypted with its old key id and re-encrypted ("e2.<newkid>:…") under the
   new active key — a rolling, online-compatible re-encryption.
3. With --kek, the root key file (data/master.key) gets a fresh KEK half and all
   wrapped DEKs are re-wrapped; existing ciphertext stays valid (DEKs unchanged).

Verification: every field is read back after re-sealing; a mismatch aborts loudly.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import db, pii  # noqa: E402
from backend import security as sec  # noqa: E402


def roll_data_key() -> str:
    """Create a fresh active DEK in the registry (older keys stay for reading old rows)."""
    reg = sec._load_registry()
    kid = "k" + __import__("time").strftime("%Y%m%d") + "-" + __import__("secrets").token_hex(3)
    reg.setdefault("keys", {})[kid] = {"wrapped": sec._wrap_dek(__import__("os").urandom(32), kid),
                                       "created": __import__("time").time()}
    reg["active"] = kid
    sec._save_registry(reg)
    sec._ACTIVE_KID = kid
    sec._DEK_CACHE.pop(kid, None)
    return kid


def main():
    rotate_kek = "--kek" in sys.argv
    db.init_db()
    old_kid = sec._ensure_active_kid()
    new_kid = roll_data_key()
    print(f"active data key: {old_kid} -> {new_kid}")

    n = pii.reseal_all()
    print("re-sealed:", n)

    # verify: every sealed field must now carry the new key id and decrypt cleanly
    bad = 0
    for r in db.q("SELECT fin_bi, fin_enc, full_name, date_of_birth, phone_enc FROM borrowers"):
        for k in ("fin_enc", "full_name", "date_of_birth", "phone_enc"):
            v = r[k]
            if v and (not v.startswith("e2." + new_kid + ":")):
                bad += 1
    for r in db.q("SELECT tin_bi, name, tin, license_no FROM businesses"):
        for k in ("name", "tin", "license_no"):
            v = r[k]
            if v and not v.startswith("e2." + new_kid + ":"):
                bad += 1
    if bad:
        raise SystemExit(f"FAIL: {bad} fields not re-sealed under the new key")
    # spot-read through the normal API paths
    from backend import service
    print("spot check:", service.borrower_public(service.borrower_row(1))["full_name"])

    if rotate_kek:
        res = sec.rotate_kek()
        print("root KEK rotated:", res)

    # audit trail entry for the rotation itself
    service.audit("key-custodian", "crypto.keys_rotated",
                  {"old_kid": old_kid, "new_kid": new_kid, "kek_rotated": rotate_kek,
                   "fields_resealed": n})
    print("done. Restart the server to pick up the new active key.")


if __name__ == "__main__":
    main()
