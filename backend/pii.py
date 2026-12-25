"""Field-level encryption for personal data — layer 2 of the at-rest defence.

Even though the whole database file is encrypted by SQLCipher (layer 1), every
sensitive field is ALSO individually sealed with AES-256-GCM under the active data
key, with **context-bound AAD** (Additional Authenticated Data):

    AAD = ("eskor.pii.v2", table, column, natural-row-key)

Consequences (all verified in scripts/security_test.py):
  * copying a ciphertext to another row or another column makes it FAIL to decrypt
    (the AAD no longer matches) — a database-level "sealed envelope";
  * the DEK is independent of the SQLCipher key, so a leaked DB key alone still
    leaves the personal fields unreadable;
  * ciphertexts are "e2.<kid>:<b64>" — the key id travels with the value, which makes
    key rotation (`rotate_keys.py`) a rolling re-encryption.

Legacy values (plaintext rows or "v1" ciphertext written by the earlier release)
are still readable via the open_* helpers, and `migrate()` re-seals them once.

Natural row keys used in the AAD
  borrowers   -> fin_bi   (keyed blind index of the Fayda FIN — unique, deterministic)
  businesses  -> tin_bi   (keyed blind index of the TIN — added for this release)
  photos      -> f"{owner_type}:{owner_id}"
  sms_messages-> f"{borrower_id}:{account_id}:{due_ts}"
  assessments -> row id
  data_requests -> row id
  meta        -> "demo_keys"
"""
from .security import encrypt_text, decrypt_text, blind_index, keyed_hash

ENC_PREFIX = "e2."


def is_sealed(value) -> bool:
    return isinstance(value, str) and value.startswith(ENC_PREFIX)


def _aad(*parts):
    return ("eskor.pii.v2",) + tuple(str(p) for p in parts)


def _open_any(token: str, aad=None) -> str:
    """Decrypt v2 (AAD-bound) / legacy v1 / return plaintext untouched."""
    if token is None:
        return ""
    if not isinstance(token, str):
        return token
    if is_sealed(token):
        return decrypt_text(token, aad) if aad is not None else decrypt_text(token)
    try:
        return decrypt_text(token)  # legacy v1 ciphertext (no kid, old AAD)
    except Exception:
        return token  # plaintext row written before this release


# ------------------------------------------------------------------ borrowers
# The natural row key for a borrower is the (keyed) FIN blind index — unique,
# deterministic, and known before the row's integer id exists.

def seal_fin(fin: str, fin_bi: str) -> str:
    return encrypt_text(fin, _aad("borrowers", "fin_enc", fin_bi))


def open_fin(token: str, fin_bi: str) -> str:
    return _open_any(token, _aad("borrowers", "fin_enc", fin_bi))


def seal_phone(phone: str, fin_bi: str) -> str:
    return encrypt_text(phone, _aad("borrowers", "phone_enc", fin_bi))


def open_phone(token: str, fin_bi: str) -> str:
    if not token:
        return ""
    return _open_any(token, _aad("borrowers", "phone_enc", fin_bi))


def seal_name(name: str, fin_bi: str) -> str:
    return encrypt_text(name, _aad("borrowers", "full_name", fin_bi))


def open_name(token: str, fin_bi: str) -> str:
    return _open_any(token, _aad("borrowers", "full_name", fin_bi))


def seal_dob(dob: str, fin_bi: str) -> str:
    return encrypt_text(dob, _aad("borrowers", "date_of_birth", fin_bi))


def open_dob(token: str, fin_bi: str) -> str:
    return _open_any(token, _aad("borrowers", "date_of_birth", fin_bi))


# ------------------------------------------------------------------ businesses
# Natural key: the TIN blind index (also the uniqueness handle — ciphertext is
# random so `tin` itself can no longer serve lookups).

def tin_blind_index(tin: str) -> str:
    return keyed_hash("eskor.tin.v1", tin)


def seal_tin(tin: str, tin_bi: str) -> str:
    return encrypt_text(tin, _aad("businesses", "tin", tin_bi))


def open_tin(token: str, tin_bi: str) -> str:
    return _open_any(token, _aad("businesses", "tin", tin_bi))


def seal_biz_name(name: str, tin_bi: str) -> str:
    return encrypt_text(name, _aad("businesses", "name", tin_bi))


def open_biz_name(token: str, tin_bi: str) -> str:
    return _open_any(token, _aad("businesses", "name", tin_bi))


def seal_licence(lic: str, tin_bi: str) -> str:
    return encrypt_text(lic, _aad("businesses", "license_no", tin_bi))


def open_licence(token: str, tin_bi: str) -> str:
    return _open_any(token, _aad("businesses", "license_no", tin_bi))


# ------------------------------------------------------------------ photos

def seal_photo(b64: str, owner_type: str, owner_id: int) -> str:
    return encrypt_text(b64, _aad("photos", "data_enc", f"{owner_type}:{owner_id}"))


def open_photo(token: str, owner_type: str, owner_id: int) -> str:
    return _open_any(token, _aad("photos", "data_enc", f"{owner_type}:{owner_id}"))


# ------------------------------------------------------------------ free-text notes

def seal_note(text: str, table: str, row_id: int) -> str:
    return encrypt_text(text, _aad(table, "note", row_id))


def open_note(token: str, table: str, row_id: int) -> str:
    if not token:
        return token
    return _open_any(token, _aad(table, "note", row_id))


# ------------------------------------------------------------------ sms bodies

def seal_sms(body: str, borrower_id: int, account_id, due_ts) -> str:
    return encrypt_text(body, _aad("sms_messages", "body", f"{borrower_id}:{account_id}:{due_ts}"))


def open_sms(token: str, borrower_id: int, account_id, due_ts) -> str:
    return _open_any(token, _aad("sms_messages", "body", f"{borrower_id}:{account_id}:{due_ts}"))


# ------------------------------------------------------------------ meta

def seal_meta(value: str, key: str = "demo_keys") -> str:
    return encrypt_text(value, _aad("meta", key))


def open_meta(token: str, key: str = "demo_keys") -> str:
    return _open_any(token, _aad("meta", key))


# ------------------------------------------------------------------ migration / rotation


def migrate() -> dict:
    """Idempotent sweep: seal every plaintext or legacy-v1 personal field.
    Returns counts of re-sealed values. Safe to call on every boot."""
    from . import db
    n = {"borrowers": 0, "businesses": 0, "photos": 0, "sms": 0, "notes": 0, "meta": 0}

    # --- borrowers
    for r in db.q("SELECT * FROM borrowers"):
        fin_bi = r["fin_bi"]
        sets, args = [], []
        if r["fin_enc"] and not is_sealed(r["fin_enc"]):
            sets.append("fin_enc=?"); args.append(seal_fin(open_fin(r["fin_enc"], fin_bi), fin_bi))
        if r["phone_enc"] and not is_sealed(r["phone_enc"]):
            sets.append("phone_enc=?"); args.append(seal_phone(open_phone(r["phone_enc"], fin_bi), fin_bi))
        if r["full_name"] and not is_sealed(r["full_name"]):
            sets.append("full_name=?"); args.append(seal_name(open_name(r["full_name"], fin_bi), fin_bi))
        if r["date_of_birth"] and not is_sealed(r["date_of_birth"]):
            sets.append("date_of_birth=?"); args.append(seal_dob(open_dob(r["date_of_birth"], fin_bi), fin_bi))
        if sets:
            args.append(r["id"])
            db.run(f"UPDATE borrowers SET {','.join(sets)} WHERE id=?", args)
            n["borrowers"] += 1

    # --- businesses (tin_bi column is added by db._MIGRATIONS; backfill if missing)
    cols = {c["name"] for c in db.q("PRAGMA table_info(businesses)")}
    for r in db.q("SELECT * FROM businesses"):
        tin_bi = r["tin_bi"] if "tin_bi" in cols and r["tin_bi"] else None
        sets, args = [], []
        if not tin_bi:
            tin_plain = open_tin(r["tin"], "") if not is_sealed(r["tin"]) else None
            if tin_plain:
                tin_bi = tin_blind_index(tin_plain)
                sets.append("tin_bi=?"); args.append(tin_bi)
        if not tin_bi:
            continue
        if r["tin"] and not is_sealed(r["tin"]):
            sets.append("tin=?"); args.append(seal_tin(open_tin(r["tin"], tin_bi), tin_bi))
        if r["name"] and not is_sealed(r["name"]):
            sets.append("name=?"); args.append(seal_biz_name(open_biz_name(r["name"], tin_bi), tin_bi))
        if r["license_no"] and not is_sealed(r["license_no"]):
            sets.append("license_no=?"); args.append(seal_licence(open_licence(r["license_no"], tin_bi), tin_bi))
        if sets:
            args.append(r["id"])
            db.run(f"UPDATE businesses SET {','.join(sets)} WHERE id=?", args)
            n["businesses"] += 1

    # --- photos
    for r in db.q("SELECT owner_type, owner_id, data_enc FROM photos"):
        if r["data_enc"] and not is_sealed(r["data_enc"]):
            new = seal_photo(open_photo(r["data_enc"], r["owner_type"], r["owner_id"]), r["owner_type"], r["owner_id"])
            db.run("UPDATE photos SET data_enc=? WHERE owner_type=? AND owner_id=?",
                   (new, r["owner_type"], r["owner_id"]))
            n["photos"] += 1

    # --- sms
    for r in db.q("SELECT id, borrower_id, account_id, due_ts, body FROM sms_messages"):
        if r["body"] and not is_sealed(r["body"]):
            new = seal_sms(open_sms(r["body"], r["borrower_id"], r["account_id"], r["due_ts"]),
                           r["borrower_id"], r["account_id"], r["due_ts"])
            db.run("UPDATE sms_messages SET body=? WHERE id=?", (new, r["id"]))
            n["sms"] += 1

    # --- notes
    for table in ("assessments", "data_requests"):
        for r in db.q(f"SELECT id, note FROM {table}"):
            if r["note"] and not is_sealed(r["note"]):
                db.run(f"UPDATE {table} SET note=? WHERE id=?",
                       (seal_note(open_note(r["note"], table, r["id"]), table, r["id"]), r["id"]))
                n["notes"] += 1

    # --- demo api keys in meta
    raw = db.meta_get("demo_keys")
    if raw and not is_sealed(raw):
        db.meta_set("demo_keys", seal_meta(raw, "demo_keys"))
        n["meta"] += 1
    return n


def reseal_all(new_kid: str | None = None) -> dict:
    """Re-encrypt every sealed field under the active (new) data key — used by
    scripts/rotate_keys.py. Reads each value with its own key id, writes with the
    active one. Returns counts per table."""
    from . import db
    n = {"borrowers": 0, "businesses": 0, "photos": 0, "sms": 0, "notes": 0, "meta": 0}
    for r in db.q("SELECT * FROM borrowers"):
        fin_bi = r["fin_bi"]
        new = (seal_fin(open_fin(r["fin_enc"], fin_bi), fin_bi),
               seal_name(open_name(r["full_name"], fin_bi), fin_bi),
               seal_dob(open_dob(r["date_of_birth"], fin_bi), fin_bi),
               seal_phone(open_phone(r["phone_enc"], fin_bi), fin_bi) if r["phone_enc"] else r["phone_enc"])
        db.run("UPDATE borrowers SET fin_enc=?, full_name=?, date_of_birth=?, phone_enc=? WHERE id=?",
               (*new, r["id"]))
        n["borrowers"] += 1
    for r in db.q("SELECT * FROM businesses"):
        tin_bi = r["tin_bi"]
        if not tin_bi:
            continue
        db.run("UPDATE businesses SET tin=?, name=?, license_no=? WHERE id=?",
               (seal_tin(open_tin(r["tin"], tin_bi), tin_bi),
                seal_biz_name(open_biz_name(r["name"], tin_bi), tin_bi),
                seal_licence(open_licence(r["license_no"], tin_bi), tin_bi), r["id"]))
        n["businesses"] += 1
    for r in db.q("SELECT owner_type, owner_id, data_enc FROM photos"):
        db.run("UPDATE photos SET data_enc=? WHERE owner_type=? AND owner_id=?",
               (seal_photo(open_photo(r["data_enc"], r["owner_type"], r["owner_id"]),
                           r["owner_type"], r["owner_id"]), r["owner_type"], r["owner_id"]))
        n["photos"] += 1
    for r in db.q("SELECT id, borrower_id, account_id, due_ts, body FROM sms_messages"):
        db.run("UPDATE sms_messages SET body=? WHERE id=?",
               (seal_sms(open_sms(r["body"], r["borrower_id"], r["account_id"], r["due_ts"]),
                         r["borrower_id"], r["account_id"], r["due_ts"]), r["id"]))
        n["sms"] += 1
    for table in ("assessments", "data_requests"):
        for r in db.q(f"SELECT id, note FROM {table}"):
            if r["note"]:
                db.run(f"UPDATE {table} SET note=? WHERE id=?",
                       (seal_note(open_note(r["note"], table, r["id"]), table, r["id"]), r["id"]))
                n["notes"] += 1
    raw = db.meta_get("demo_keys")
    if raw:
        db.meta_set("demo_keys", seal_meta(open_meta(raw, "demo_keys"), "demo_keys"))
        n["meta"] += 1
    return n
