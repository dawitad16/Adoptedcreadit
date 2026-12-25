"""Encrypted storage layer — SQLCipher 4 (whole-database AES-256) with SQLite fallback.

Encryption at rest (INSA / NBE expectation: customer data encrypted at rest)
----------------------------------------------------------------------------
* Every page of the database file is encrypted by SQLCipher 4 with a 256-bit key
  (AES-256-CBC + HMAC-SHA512 page authentication). The key lives ONLY in
  data/db.key (0600, root-only in production / HSM in production), never in the
  database file and never in source.
* The raw-key form is used: PRAGMA key = "x'<64 hex>'" — SQLCipher uses the 32-byte
  key directly (no weak passphrase KDF), 256 000-iteration PBKDF2 is skipped because
  the key is already full-entropy random.
* An existing PLAINTEXT database is migrated automatically on first start with
  SQLCipher's `sqlcipher_export` (atomic: temp file, verify, swap).
* If sqlcipher3 is not installed the module falls back to plain SQLite and
  `encryption_status()` reports `at_rest: false` — the app still runs, never lies.

Concurrency model
-----------------
FastAPI runs sync endpoints in a thread pool while the simulator ticks on its own
thread and long-poll endpoints await in the event loop. A single shared
sqlite3.Connection is NOT safe under that mix (concurrent cursors on one
connection raise "InterfaceError: bad parameter or other API misuse" and can
interleave transactions).  This module therefore gives every thread its own
connection (thread-local) and serialises writes with a process-wide lock.
SQLite WAL mode lets readers proceed while one writer holds the lock.
"""
import json
import os
import secrets
import sqlite3
import threading
import time

from . import config

DB_PATH = config.DB_PATH
DB_KEY_PATH = config.DATA_DIR / "db.key"

# ---- SQLCipher engine (preferred) with a transparent SQLite fallback
try:  # pragma: no cover - exercised in deployment
    import sqlcipher3.dbapi2 as _sqlcipher
    _CIPHER_AVAILABLE = True
except Exception:  # sqlcipher3 not installed -> plain SQLite (status reports it honestly)
    _sqlcipher = None
    _CIPHER_AVAILABLE = False

_enc_key_hex = None


def _db_key_hex() -> str:
    """64 hex chars = 256-bit raw database key from data/db.key (created 0600)."""
    global _enc_key_hex
    if _enc_key_hex:
        return _enc_key_hex
    if DB_KEY_PATH.exists():
        k = DB_KEY_PATH.read_text().strip()
        if len(k) != 64:
            raise RuntimeError("data/db.key is corrupt (expected 64 hex chars)")
    else:
        k = secrets.token_hex(32)
        DB_KEY_PATH.write_text(k)
        try:
            os.chmod(DB_KEY_PATH, 0o600)
        except OSError:
            pass
    _enc_key_hex = k
    return k


def _is_plain_sqlite(path=DB_PATH) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False

_local = threading.local()
_init_lock = threading.Lock()

# Serialises write transactions. One writer at a time keeps multi-statement
# operations (e.g. the audit hash chain: SELECT last hash -> INSERT) atomic
# across the simulator thread and the HTTP thread pool. All use is
# re-entrant + blocking, so nested use inside one thread is fine.
_write_lock = threading.RLock()


SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER NOT NULL REFERENCES borrowers(id),
    business_id INTEGER REFERENCES businesses(id),
    institution_id INTEGER REFERENCES institutions(id),
    lender_name TEXT NOT NULL,
    lender_type TEXT NOT NULL,
    product TEXT NOT NULL,
    principal INTEGER NOT NULL,
    balance INTEGER NOT NULL,
    installment INTEGER NOT NULL,
    term_months INTEGER NOT NULL,
    opened_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    worst_dpd INTEGER NOT NULL DEFAULT 0,
    days_since_open INTEGER NOT NULL DEFAULT 0,
    on_time_rate REAL NOT NULL DEFAULT 1.0
);
CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY,
    ts REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    payload TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS borrowers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fin_bi TEXT UNIQUE NOT NULL,
    fin_enc TEXT NOT NULL,
    full_name TEXT NOT NULL,
    date_of_birth TEXT NOT NULL,
    phone_enc TEXT NOT NULL,
    region TEXT NOT NULL,
    occupation TEXT NOT NULL,
    city TEXT NOT NULL,
    consent_score INTEGER NOT NULL DEFAULT 0,
    consent_offers INTEGER NOT NULL DEFAULT 0,
    consent_data_share INTEGER NOT NULL DEFAULT 0,
    consent_at REAL,
    consent_version TEXT,
    pin_hash TEXT,
    created_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
);
CREATE TABLE IF NOT EXISTS businesses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES borrowers(id),
    name TEXT NOT NULL,
    tin TEXT UNIQUE NOT NULL,
    license_no TEXT NOT NULL,
    sector TEXT NOT NULL,
    established_year INTEGER NOT NULL,
    monthly_revenue INTEGER NOT NULL,
    employees INTEGER NOT NULL DEFAULT 1,
    city TEXT NOT NULL,
    region TEXT NOT NULL,
    created_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
);
CREATE TABLE IF NOT EXISTS consents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER NOT NULL,
    scope TEXT NOT NULL,
    granted INTEGER NOT NULL,
    version TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS data_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    note TEXT,
    status TEXT NOT NULL DEFAULT 'received',
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS institutions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    lender_type TEXT NOT NULL,
    api_key_hash TEXT NOT NULL,
    api_key_last4 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT
);
CREATE TABLE IF NOT EXISTS payment_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER NOT NULL,
    business_id INTEGER,
    account_id INTEGER NOT NULL,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    amount INTEGER,
    dpd INTEGER,
    institution_id INTEGER
);
CREATE TABLE IF NOT EXISTS rate_hits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bucket TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS revoked_tokens (
    jti TEXT PRIMARY KEY,
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS score_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER NOT NULL,
    business_id INTEGER,
    ts REAL NOT NULL,
    score INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_borrower_ts ON payment_events(borrower_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_business_ts ON payment_events(business_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_rate ON rate_hits(bucket, ts);
CREATE INDEX IF NOT EXISTS idx_score_hist ON score_history(borrower_id, ts DESC);
"""


def get_conn() -> sqlite3.Connection:
    """Per-thread connection (see module docstring). Auto-commits are off; use run()/with write().
    With SQLCipher the connection is opened with the raw 256-bit key (first statement)."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        if _CIPHER_AVAILABLE:
            conn = _sqlcipher.connect(str(DB_PATH), timeout=15, isolation_level=None)
            conn.row_factory = _sqlcipher.Row
            # raw key: 64 hex chars -> SQLCipher uses the 32 bytes directly as the AES-256 key
            conn.execute("PRAGMA key = \"x'" + _db_key_hex() + "'\"")
            conn.execute("PRAGMA cipher_memory_security = ON")
        else:
            conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
            conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=8000")
        _local.conn = conn
    return conn


def close_conn():
    """Close this thread's connection (used by the simulator when its thread exits)."""
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
        _local.conn = None


def q(sql: str, params=()):
    return get_conn().execute(sql, params).fetchall()


def q1(sql: str, params=()):
    return get_conn().execute(sql, params).fetchone()


def run(sql: str, params=()):
    """Single write statement under the write lock (autocommit — atomic on its own)."""
    with _write_lock:
        cur = get_conn().execute(sql, params)
        return cur.lastrowid


class _Tx:
    """Context manager: BEGIN IMMEDIATE ... COMMIT/ROLLBACK under the write lock."""
    __slots__ = ()

    def __enter__(self):
        _write_lock.acquire()
        self_conn = get_conn()
        try:
            self_conn.execute("BEGIN IMMEDIATE")
        except Exception:
            _write_lock.release()
            raise
        return self_conn

    def __exit__(self, exc_type, exc, tb):
        conn = get_conn()
        try:
            if exc_type is None:
                conn.execute("COMMIT")
            else:
                conn.execute("ROLLBACK")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
        finally:
            _write_lock.release()
        return False


def write():
    """with db.write() as conn: ...conn.execute(...)...  → one atomic transaction."""
    return _Tx()


def _migrate_plaintext_to_encrypted():
    """If data/eskor.db is still a plaintext SQLite file, convert it to SQLCipher in place.
    Reads schema + rows from the plaintext file (sqlite3), writes the same schema + rows
    into a fresh SQLCipher file keyed with data/db.key, verifies row counts, then swaps
    it in atomically. Runs once, before any connection is opened."""
    if not _CIPHER_AVAILABLE or not DB_PATH.exists() or not _is_plain_sqlite():
        return False
    tmp = DB_PATH.with_suffix(".enc.tmp")
    if tmp.exists():
        tmp.unlink()
    try:
        src_conn = sqlite3.connect(str(DB_PATH))
        src_conn.row_factory = sqlite3.Row
        ddl = [r[0] for r in src_conn.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")]
        tables = [r[0] for r in src_conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        dst = _sqlcipher.connect(str(tmp))
        dst.execute("PRAGMA key = \"x'" + _db_key_hex() + "'\"")
        for stmt in ddl:
            dst.execute(stmt)
        for t in tables:
            cols = [c["name"] for c in src_conn.execute(f"PRAGMA table_info({t})")]
            ph = ",".join("?" * len(cols))
            rows = src_conn.execute(f"SELECT {','.join(cols)} FROM {t}").fetchall()
            if rows:
                dst.executemany(f"INSERT INTO {t}({','.join(cols)}) VALUES({ph})", [tuple(r) for r in rows])
        dst.commit()
        n_src = sum(src_conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables)
        n_dst = sum(dst.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables)
        dst.close()
        src_conn.close()
        if n_src != n_dst:
            raise RuntimeError(f"migration row-count mismatch {n_src} != {n_dst}")
        for suffix in ("-wal", "-shm"):
            p = DB_PATH.with_name(DB_PATH.name + suffix)
            if p.exists():
                p.unlink()
        os.replace(tmp, DB_PATH)
        for suffix in ("-wal", "-shm"):
            p = DB_PATH.with_name(DB_PATH.name + suffix)
            if p.exists():
                p.unlink()
        try:
            os.chmod(DB_PATH, 0o600)
        except OSError:
            pass
        return True
    except Exception as e:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise RuntimeError(f"plaintext->encrypted migration failed: {e}")


def init_db():
    with _init_lock:
        _migrate_plaintext_to_encrypted()
        conn = get_conn()
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.executescript(EXTRA_SCHEMA)
        # The v2 rail layer (consent artefacts, inquiry ledger, disputes, PCR
        # relay) carries its own schema so this file's released schema stays
        # byte-for-byte stable. Deferred import: rail uses these helpers.
        from . import rail
        rail.ensure_schema(conn)


# Columns added after the first release. SQLite has no "ADD COLUMN IF NOT EXISTS",
# so each is attempted and ignored if it already exists.
_MIGRATIONS = [
    ("accounts", "due_day", "INTEGER"),          # day of month (1-28) the installment is due
    ("accounts", "next_due_ts", "REAL"),         # next due date (unix ts)
    ("accounts", "last_reminded_due", "REAL"),   # due ts the last reminder was sent for (dedupe)
    ("businesses", "tin_bi", "TEXT"),            # keyed blind index of the TIN (lookup handle; TIN itself is sealed)
]


def _migrate(conn):
    for table, col, decl in _MIGRATIONS:
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        except Exception as e:  # sqlite3 / sqlcipher3 OperationalError: column already exists
            if "duplicate column" not in str(e).lower() and "already exists" not in str(e).lower():
                raise



def meta_get(k: str, default=None):
    row = q1("SELECT v FROM meta WHERE k=?", (k,))
    return row["v"] if row else default


def meta_set(k: str, v):
    run("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


def parse_payload(text: str):
    try:
        return json.loads(text)
    except Exception:
        return text


# Schema for features added later (photos, assessments, reminders). Kept separate so the
# original SCHEMA string can stay byte-for-byte identical to the released database.
EXTRA_SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_type TEXT NOT NULL,            -- 'borrower' | 'business'
    owner_id INTEGER NOT NULL,
    mime TEXT NOT NULL DEFAULT 'image/jpeg',
    data_enc TEXT NOT NULL,              -- AES-256-GCM ciphertext of the image bytes (b64)
    src TEXT NOT NULL DEFAULT 'upload',  -- 'fayda' (auto from digital ID) | 'upload' (user provided)
    width INTEGER, height INTEGER, bytes INTEGER,
    created_at REAL NOT NULL,
    UNIQUE(owner_type, owner_id)
);
CREATE TABLE IF NOT EXISTS assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER NOT NULL,
    business_id INTEGER,                 -- NULL = personal file
    scope TEXT NOT NULL,                 -- 'institution' | 'all'
    institution_id INTEGER,              -- NULL when scope='all'
    institution_name TEXT,
    purpose TEXT NOT NULL,
    note TEXT,
    status TEXT NOT NULL DEFAULT 'submitted',
    decision_ref TEXT,                   -- institution reference (demo)
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assess_borrower ON assessments(borrower_id, created_at DESC);
CREATE TABLE IF NOT EXISTS reminder_prefs (
    borrower_id INTEGER PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    days_before INTEGER NOT NULL DEFAULT 5,   -- remind N days before the due date
    channel TEXT NOT NULL DEFAULT 'sms',      -- 'sms' (prototype: simulated inbox)
    lang TEXT NOT NULL DEFAULT 'en',          -- 'en' | 'am' | 'om' — SMS language
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sms_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER NOT NULL,
    phone_masked TEXT NOT NULL,          -- numbers masked; never store plaintext phone in logs
    body TEXT NOT NULL,
    kind TEXT NOT NULL,                  -- 'repayment_reminder' | 'due_today' | 'overdue'
    account_id INTEGER,
    due_ts REAL,
    scheduled_for REAL NOT NULL,
    sent_at REAL,
    status TEXT NOT NULL DEFAULT 'queued',   -- 'queued' | 'sent'
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sms_borrower ON sms_messages(borrower_id, created_at DESC);
CREATE TABLE IF NOT EXISTS insurance_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER NOT NULL,
    business_id INTEGER,                 -- NULL = personal loan
    scope TEXT NOT NULL,                 -- 'all' (every NBE-licensed insurer) | 'insurer'
    insurer_id INTEGER,                  -- NULL when scope='all'
    insurer_name TEXT,
    loan_amount INTEGER NOT NULL,
    term_months INTEGER NOT NULL,
    premium_quoted INTEGER,              -- indicative credit-life premium (birr, full term)
    rate_pct REAL,
    status TEXT NOT NULL DEFAULT 'shared',
    ref TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ins_borrower ON insurance_requests(borrower_id, created_at DESC);
CREATE TABLE IF NOT EXISTS audit_seals (
    seq INTEGER PRIMARY KEY,             -- audit_log seq at the seal point
    ts REAL NOT NULL,
    hash TEXT NOT NULL,                  -- chain hash being notarised
    prev TEXT NOT NULL,
    sig TEXT NOT NULL                    -- base64 Ed25519 signature over the checkpoint
);
CREATE TABLE IF NOT EXISTS login_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    borrower_id INTEGER,
    actor TEXT,
    ok INTEGER NOT NULL,
    ip TEXT,
    ua_hash TEXT,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_login_events_ts ON login_events(ts DESC);
"""


def encryption_status() -> dict:
    """Report the at-rest encryption engine honestly (used by /api/security/status)."""
    eng = None
    try:
        if _CIPHER_AVAILABLE:
            row = get_conn().execute("PRAGMA cipher_version").fetchone()
            eng = row[0] if row else None
    except Exception:
        eng = None
    return {
        "engine": "SQLCipher" if (_CIPHER_AVAILABLE and eng) else "sqlite3 (plaintext fallback)",
        "cipher_version": eng,
        "at_rest": bool(_CIPHER_AVAILABLE and eng),
        "page_cipher": "AES-256-CBC + HMAC-SHA512 (SQLCipher 4 defaults)" if _CIPHER_AVAILABLE else None,
        "key_file": str(DB_KEY_PATH.name),
        "file_is_plaintext": _is_plain_sqlite() if DB_PATH.exists() else None,
    }
