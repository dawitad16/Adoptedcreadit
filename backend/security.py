"""Security primitives — INSA-grade cryptographic core for ESKOR.

Aligned with Ethiopia's INSA guidance and the NBE Information & Cybersecurity
Directive expectations for financial institutions (encryption of customer data at
rest and in transit, strong key management, tamper-evident audit, strong hashing):

CIPHERS IN USE (all NIST/FIPS-approved primitives, no home-grown crypto):
  * AES-256-GCM   (FIPS 197 + SP 800-38D)  — every sensitive field, the database
                                               itself (SQLCipher 4) and the DEK wrap
  * HKDF-SHA256   (SP 800-56C / RFC 5869)  — derives per-purpose subkeys
  * HMAC-SHA256   (FIPS 198-1)             — blind indexes + legacy audit chain
  * SHA-256       (FIPS 180-4)             — digests, content hashes
  * Ed25519       (FIPS 186-5)             — audit-chain seals (digital signatures)
  * Argon2id      (RFC 9106)               — PIN hashing (memory-hard, OWASP params)

KEY ARCHITECTURE — envelope encryption with rotation:
  data/master.key   root key file (32-byte KEK + 32-byte HMAC key + Ed25519 seed)
                    chmod 600, read into memory at boot only.
  data/keys.json    key registry (envelope-encrypted DEKs):
                    every DEK is 32 random bytes, wrapped with AES-256-GCM under a
                    KEK derived via HKDF from the root key with AAD "eskor.kek.v1|kid".
  Ciphertext format:  "e2.<kid>:<b64(nonce || AESGCM(plaintext, AAD))>"
                    AAD binds every ciphertext to its context (table, column, row id)
                    so a ciphertext copied to another row/column FAILS to decrypt —
                    the database equivalent of a sealed envelope.

BACKWARD COMPATIBILITY: ciphertext written by the earlier release ("v1", no kid) is
still readable, and `rotate_keys()` re-encrypts everything under a fresh DEK.

THE HONEST CAVEAT (kept everywhere): no system is "unpenetrable". This is a
hardened prototype — production needs an HSM/KMS with FIPS 140-3 validation per
INSA requirements, independent penetration testing and an INSA-licensed audit.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .config import KEY_PATH, TOKEN_TTL

# --------------------------------------------------------------------------- keys
# Root key file layout (data/master.key, 98 bytes, chmod 600):
#   [0:32]   KEK material (HKDF input for wrapping DEKs)
#   [32:64]  HMAC key (blind indexes, legacy audit chain, tokens)
#   [64:96]  Ed25519 seed for audit-chain seals      (added in v2)
#   [96]     format byte 0x02                        (added in v2)
# Files written by the previous release are 64 bytes ([0:64] as above) and are
# transparently upgraded on first use: v2 bytes are APPENDED so the old key
# halves stay identical (existing ciphertexts and hashes remain valid).

_ROOT = None          # dict with KEK, HMAC, ED seed, version
_DEK_CACHE = {}       # kid -> 32-byte DEK
_KEYS_FILE = KEY_PATH.parent / "keys.json"
_ACTIVE_KID = None
_AAD_V1 = b"eskor-v1"
_MASTER_FMT = 0x02


def _ensure_keys():
    """Load (or create) the root key file, upgrading a v1 file in place."""
    global _ROOT
    if _ROOT is not None:
        return
    if KEY_PATH.exists():
        raw = KEY_PATH.read_bytes()
        if len(raw) >= 97 and raw[96] == _MASTER_FMT:
            kek, hmac_key, ed_seed = raw[:32], raw[32:64], raw[64:96]
        else:
            # v1 file (64 bytes): append the Ed25519 seal key + format byte.
            kek, hmac_key = raw[:32], raw[32:64]
            existing_ed = raw[64:96] if len(raw) >= 96 else None
            ed_seed = existing_ed if existing_ed and any(existing_ed) else os.urandom(32)
            with open(KEY_PATH, "ab") as f:
                f.write(ed_seed + bytes([_MASTER_FMT]))
            try:
                os.chmod(KEY_PATH, 0o600)
            except OSError:
                pass
        _ROOT = {"kek": kek, "hmac": hmac_key, "ed_seed": ed_seed}
        return
    kek, hmac_key, ed_seed = os.urandom(32), os.urandom(32), os.urandom(32)
    KEY_PATH.write_bytes(kek + hmac_key + ed_seed + bytes([_MASTER_FMT]))
    try:
        os.chmod(KEY_PATH, 0o600)
    except OSError:
        pass
    _ROOT = {"kek": kek, "hmac": hmac_key, "ed_seed": ed_seed}


def key_fingerprint() -> str:
    """Short public identifier of the master key set (safe to show in a status page)."""
    _ensure_keys()
    return hashlib.sha256(b"eskor.kfp.v1" + _ROOT["kek"] + _ROOT["ed_seed"]).hexdigest()[:16]


def _kek_for(kid: str) -> bytes:
    _ensure_keys()
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b"eskor.kek.v1|" + kid.encode()).derive(_ROOT["kek"])


# ------------------------------------------------------------------ DEK registry

def _load_registry() -> dict:
    if _KEYS_FILE.exists():
        try:
            return json.loads(_KEYS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {"keys": {}}
    return {"keys": {}}


def _save_registry(reg: dict):
    tmp = _KEYS_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(reg, indent=1), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(_KEYS_FILE)


def _wrap_dek(dek: bytes, kid: str) -> str:
    nonce = os.urandom(12)
    ct = AESGCM(_kek_for(kid)).encrypt(nonce, dek, b"eskor.dek.v1|" + kid.encode())
    return base64.urlsafe_b64encode(nonce + ct).decode()


def _unwrap_dek(wrapped: str, kid: str) -> bytes:
    raw = base64.urlsafe_b64decode(wrapped.encode())
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(_kek_for(kid)).decrypt(nonce, ct, b"eskor.dek.v1|" + kid.encode())


def _ensure_active_kid() -> str:
    """Return the active key id, creating the registry + first DEK on first use."""
    global _ACTIVE_KID
    if _ACTIVE_KID:
        return _ACTIVE_KID
    _ensure_keys()
    reg = _load_registry()
    if not reg["keys"]:
        kid = "k" + time.strftime("%Y%m%d") + "-" + secrets.token_hex(3)
        reg = {"active": kid, "keys": {kid: {"wrapped": _wrap_dek(os.urandom(32), kid),
                                             "created": time.time()}}}
        _save_registry(reg)
    _ACTIVE_KID = reg.get("active") or next(iter(reg["keys"]))
    return _ACTIVE_KID


def _dek(kid: str) -> bytes:
    if kid in _DEK_CACHE:
        return _DEK_CACHE[kid]
    reg = _load_registry()
    entry = (reg.get("keys") or {}).get(kid)
    if not entry:
        raise ValueError(f"unknown data key {kid!r}")
    dek = _unwrap_dek(entry["wrapped"], kid)
    _DEK_CACHE[kid] = dek
    return dek


def key_registry_status() -> dict:
    """Public view of the key registry for the security/status endpoint."""
    kid = _ensure_active_kid()
    reg = _load_registry()
    return {
        "active_kid": kid,
        "keys": [{"kid": k, "created": v["created"],
                  "active": k == kid} for k, v in sorted((reg.get("keys") or {}).items())],
        "kdf": "HKDF-SHA256 wrap of AES-256-GCM data keys (envelope encryption)",
        "master_key_fingerprint": key_fingerprint(),
        "seal_key": "Ed25519 (audit-chain seals)",
    }


def rotate_kek(new_kek: bytes | None = None):
    """Re-wrap every DEK under a fresh root KEK. Ciphertext stays valid because the
    DEKs themselves are unchanged — only the envelope is re-sealed."""
    _ensure_keys()
    reg = _load_registry()
    new_kek = new_kek or os.urandom(32)
    # re-wrap with the new KEK: temporarily swap, wrap, restore on failure
    old = _ROOT["kek"]
    _ROOT["kek"] = new_kek
    try:
        for kid, v in (reg.get("keys") or {}).items():
            raw = base64.urlsafe_b64decode(v["wrapped"].encode())
            # unwrap with OLD kek (stored under old), then re-wrap under new
            _ROOT["kek"] = old
            dek = _unwrap_dek(v["wrapped"], kid)
            _ROOT["kek"] = new_kek
            v["wrapped"] = _wrap_dek(dek, kid)
            v["rewrapped"] = time.time()
        _save_registry(reg)
        # persist the new root key file: keep HMAC + Ed25519, replace KEK half
        KEY_PATH.write_bytes(new_kek + _ROOT["hmac"] + _ROOT["ed_seed"] + bytes([_MASTER_FMT]))
        try:
            os.chmod(KEY_PATH, 0o600)
        except OSError:
            pass
        _ROOT["kek"] = new_kek
        return {"ok": True, "rewrapped": len(reg.get("keys") or {})}
    except Exception:
        _ROOT["kek"] = old
        raise


# ------------------------------------------------------------------ field crypto
# Format: "e2.<kid>:<b64(nonce||ct)>"   (AES-256-GCM, 96-bit nonce, AAD = context)
# Legacy v1 ciphertext (no "e2." prefix) is still decrypted (see _decrypt_v1).

def _aad(aad) -> bytes:
    if aad is None:
        return b""
    if isinstance(aad, bytes):
        return aad
    if isinstance(aad, (tuple, list)):
        return b"eskor.aad.v2|" + "|".join(str(x) for x in aad).encode()
    return b"eskor.aad.v2|" + str(aad).encode()


_AAD_DEFAULT = b"eskor-v1"


def _eff_aad(aad) -> bytes:
    return _aad(aad) if aad is not None else _AAD_DEFAULT


def encrypt_text(plain: str, aad=None) -> str:
    """Encrypt with the active DEK. `aad` (context) binds the ciphertext to its row/column."""
    kid = _ensure_active_kid()
    nonce = os.urandom(12)
    ct = AESGCM(_dek(kid)).encrypt(nonce, str(plain).encode(), _eff_aad(aad))
    return "e2." + kid + ":" + base64.urlsafe_b64encode(nonce + ct).decode()


def encrypt_bytes(data: bytes, aad=None) -> str:
    kid = _ensure_active_kid()
    nonce = os.urandom(12)
    ct = AESGCM(_dek(kid)).encrypt(nonce, data, _eff_aad(aad))
    return "e2." + kid + ":" + base64.urlsafe_b64encode(nonce + ct).decode()


def decrypt_bytes(token: str, aad=None) -> bytes:
    """Decrypt v2 (kid + AAD) or legacy v1 ciphertext to raw bytes."""
    if token.startswith("e2."):
        head, b64 = token[3:].split(":", 1)
        raw = base64.urlsafe_b64decode(b64.encode())
        nonce, ct = raw[:12], raw[12:]
        return AESGCM(_dek(head)).decrypt(nonce, ct, _eff_aad(aad))
    raw = base64.urlsafe_b64decode(token.encode())
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(_legacy_aes_key()).decrypt(nonce, ct, _AAD_V1)


def decrypt_text(token: str, aad=None) -> str:
    return decrypt_bytes(token, aad).decode()


def _legacy_aes_key() -> bytes:
    """The single static AES key of the previous release was derived from the first 32
    bytes of the key file. New writes never use it; it exists only to read old rows."""
    _ensure_keys()
    return _ROOT["kek"]


def reencrypt(token: str, aad=None) -> str:
    """Decrypt (any generation) and re-encrypt with the active DEK (keeps text form)."""
    return encrypt_text(decrypt_text(token, aad), aad)


# ------------------------------------------------------------------ hashing / MACs

def keyed_hash(*parts: str) -> str:
    """Keyed HMAC-SHA256 over parts, hex. Used for blind indexes and the audit chain."""
    _ensure_keys()
    h = hmac.new(_ROOT["hmac"], digestmod=hashlib.sha256)
    for p in parts:
        h.update(str(p).encode())
        h.update(b"\x1f")
    return h.hexdigest()


def blind_index(fin: str) -> str:
    """Deterministic blind index for the Fayda FIN (keyed — useless without the key)."""
    return keyed_hash("eskor.fin.v1", fin)


def sa_digest(*parts) -> str:
    """SHA-256 digest (FIPS 180-4) for non-secret integrity checks."""
    h = hashlib.sha256()
    for p in parts:
        h.update(str(p).encode())
        h.update(b"\x1e")
    return h.hexdigest()


def audit_hash(prev_hash: str, seq: int, ts: float, actor: str, action: str, payload: str) -> str:
    return keyed_hash("eskor.audit.v1", prev_hash, str(seq), f"{ts:.3f}", actor, action, payload)


# ----------------------------------------------------------- audit seals (Ed25519)

def _ed_private() -> Ed25519PrivateKey:
    _ensure_keys()
    return Ed25519PrivateKey.from_private_bytes(_ROOT["ed_seed"])


def ed_public_key_hex() -> str:
    pub = _ed_private().public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return pub.hex()


def seal_message(seq: int, ts: float, hash_: str, prev: str) -> bytes:
    return f"eskor.audit.seal.v1|{seq}|{ts:.3f}|{hash_}|{prev}".encode()


def sign_seal(seq: int, ts: float, hash_: str, prev: str) -> str:
    """Ed25519 signature over an audit-chain checkpoint (3-6-9-12… style anchoring)."""
    sig = _ed_private().sign(seal_message(seq, ts, hash_, prev))
    return base64.urlsafe_b64encode(sig).decode()


def verify_seal(sig_b64: str, seq: int, ts: float, hash_: str, prev: str) -> bool:
    try:
        pub = _ed_private().public_key()
        sig = base64.urlsafe_b64decode(sig_b64.encode())
        pub.verify(sig, seal_message(seq, ts, hash_, prev))
        return True
    except Exception:
        return False


# ---------------------------------------------- rail payload signatures (Ed25519)

#: Domain tag for consent-artefact and rail-object signatures.
RAIL_DOMAIN = b"eskor.rail.v1|"


def sign_rail_payload(payload: bytes) -> str:
    """Ed25519 over a domain-tagged, length-prefixed payload.

    The domain tag is the point: a stored consent signature must not double as a
    valid audit-chain seal (or vice versa), because two meanings on one signing
    oracle is how a forgeable consent log gets built. The length prefix removes
    any ambiguity from concatenating adjacent records.
    """
    body = RAIL_DOMAIN + str(len(payload)).encode() + b":" + payload
    sig = _ed_private().sign(body)
    return base64.urlsafe_b64encode(sig).decode()


def verify_rail_payload(sig_b64: str, payload: bytes) -> bool:
    try:
        pub = _ed_private().public_key()
        body = RAIL_DOMAIN + str(len(payload)).encode() + b":" + payload
        pub.verify(base64.urlsafe_b64decode(sig_b64.encode()), body)
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ session tokens

def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def sign_token(payload: dict) -> str:
    _ensure_keys()
    body = dict(payload)
    body["exp"] = int(time.time()) + TOKEN_TTL
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    sig = hmac.new(_ROOT["hmac"], b"eskor.token.v1" + raw, hashlib.sha256).digest()
    return _b64e(raw) + "." + _b64e(sig)


def verify_token(token: str):
    _ensure_keys()
    try:
        body_b64, sig_b64 = token.split(".", 1)
        raw = _b64d(body_b64)
        sig = _b64d(sig_b64)
        expected = hmac.new(_ROOT["hmac"], b"eskor.token.v1" + raw, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected):
            return None
        body = json.loads(raw)
        if body.get("exp", 0) < int(time.time()):
            return None
        return body
    except Exception:
        return None


# ------------------------------------------------------------------ PIN hashing
# New hashes are Argon2id (RFC 9106, OWASP: m=64 MiB, t=3, p=4). The stored string
# self-describes the algorithm, so legacy PBKDF2 hashes keep verifying and are
# transparently upgraded on the next successful login (see pin_needs_upgrade).

_PBKDF2_ITER = 120_000


def _argon2():
    try:
        from argon2 import PasswordHasher
        from argon2.low_level import Type
        return PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=4,
                              hash_len=32, salt_len=16, type=Type.ID)
    except Exception:
        return None


def hash_pin(pin: str, salt: bytes | None = None) -> str:
    ph = _argon2()
    if ph is not None:
        return ph.hash(pin)
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, _PBKDF2_ITER)
    return "pbkdf2$" + salt.hex() + "$" + dk.hex()


def verify_pin(pin: str, stored: str) -> bool:
    """Accepts Argon2id and legacy PBKDF2 (salt$dk) hashes."""
    if not stored:
        return False
    if stored.startswith("$argon2"):
        ph = _argon2()
        if ph is None:
            return False
        try:
            return ph.verify(stored, pin)
        except Exception:
            return False
    try:
        if stored.startswith("pbkdf2$"):
            _, salt_hex, dk_hex = stored.split("$", 2)
        else:
            salt_hex, dk_hex = stored.split("$", 1)
        dk = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt_hex), _PBKDF2_ITER)
        return hmac.compare_digest(dk.hex(), dk_hex)
    except Exception:
        return False


def pin_needs_upgrade(stored: str) -> bool:
    return bool(stored) and not stored.startswith("$argon2")


def new_api_key() -> str:
    return "esk_live_" + secrets.token_hex(24)


def api_key_hash(key: str) -> str:
    return keyed_hash("eskor.apikey.v1", key)
