"""Input validation. Everything entering the API passes through here."""
import re

from .errors import APIError

FIN_RE = re.compile(r"^\d{12}$")
PHONE_RE = re.compile(r"^(\+251|0)9\d{8}$")
DOB_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
NAME_RE = re.compile(r"^[A-Za-z\u1200-\u137F' .-]{2,60}$")
TIN_RE = re.compile(r"^\d{10}$")
LICENSE_RE = re.compile(r"^[A-Za-z0-9/\-]{4,32}$")

SECTORS = [
    "retail", "wholesale", "manufacturing", "services", "agriculture",
    "transport", "construction", "food", "tech", "other",
]

LENDERS = {
    "commercial_bank": "Commercial bank",
    "development_bank": "Development bank",
    "private_bank": "Private bank",
    "microfinance": "Microfinance institution",
    "wallet": "Wallet / mobile money",
    "switch": "Payment switch",
    "gateway": "Payment gateway / system operator",
    "capital_goods_finance": "Capital-goods finance / leasing",
    "private_loan": "Private lender",
    "insurer": "Insurance company",
    "reinsurer": "Re-insurance company",
}


def _err(field: str, msg: str) -> APIError:
    return APIError(400, "validation_error", f"{field}: {msg}")


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def validate_fin(value) -> str:
    fin = str(value or "").strip()
    if not FIN_RE.match(fin):
        raise _err("fayda_fin", "must be a 12-digit Fayda Identification Number")
    if not luhn_ok(fin):
        raise _err("fayda_fin", "checksum failed — not a valid Fayda number format")
    if fin in ("000000000000",):
        raise _err("fayda_fin", "must not be all zeros")
    return fin


def validate_name(value, field: str) -> str:
    name = str(value or "").strip()
    if not NAME_RE.match(name):
        raise _err(field, "2–60 letters (Latin or Ethiopic), spaces, apostrophe, hyphen or dot")
    return name


def validate_dob(value) -> str:
    import datetime as dt
    dob = str(value or "").strip()
    if not DOB_RE.match(dob):
        raise _err("date_of_birth", "expected YYYY-MM-DD")
    try:
        d = dt.date.fromisoformat(dob)
    except ValueError:
        raise _err("date_of_birth", "is not a real date")
    years = (dt.date.today() - d).days / 365.25
    if years < 18:
        raise _err("date_of_birth", "borrower must be at least 18 years old")
    if years > 100:
        raise _err("date_of_birth", "date looks implausible")
    return dob


def validate_phone(value) -> str:
    phone = str(value or "").strip().replace(" ", "")
    if not PHONE_RE.match(phone):
        raise _err("phone", "expected an Ethiopian mobile number, e.g. +251911234567")
    return phone


def validate_text(value, field: str, max_len: int = 80) -> str:
    text = str(value or "").strip()
    if not text:
        raise _err(field, "is required")
    if len(text) > max_len:
        raise _err(field, f"must be at most {max_len} characters")
    return text


def validate_amount(value, field: str = "amount") -> int:
    try:
        amount = int(value)
    except (TypeError, ValueError):
        raise _err(field, "must be a whole number of birr")
    if amount < 100 or amount > 20_000_000:
        raise _err(field, "must be between 100 and 20,000,000 birr")
    return amount


def validate_term(value) -> int:
    try:
        term = int(value)
    except (TypeError, ValueError):
        raise _err("term_months", "must be a whole number of months")
    if term < 3 or term > 120:
        raise _err("term_months", "must be between 3 and 120 months")
    return term


def validate_lender_type(value) -> str:
    lt = str(value or "").strip()
    if lt not in LENDERS:
        raise _err("lender_type", "must be one of: " + ", ".join(LENDERS))
    return lt


def validate_period(value) -> str:
    p = str(value or "2024-09").strip()
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", p):
        raise _err("period", "expected YYYY-MM")
    return p


def validate_utc_offset(value) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return 3
    return max(-12, min(14, v))


def validate_limit(value, default: int = 50, max_v: int = 200) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(max_v, v))


# ---------------------------------------------------------------- business

def validate_tin(value) -> str:
    tin = str(value or "").strip().replace(" ", "")
    if not TIN_RE.match(tin):
        raise _err("tin", "TIN must be exactly 10 digits")
    return tin


def validate_license(value) -> str:
    lic = str(value or "").strip().upper()
    if not LICENSE_RE.match(lic):
        raise _err("license_no", "licence number must be 4–32 letters, digits, / or -")
    return lic


def validate_sector(value) -> str:
    s = str(value or "").strip()
    if s not in SECTORS:
        raise _err("sector", "unknown sector")
    return s


def validate_established(value) -> int:
    import datetime as dt
    try:
        year = int(value)
    except (TypeError, ValueError):
        raise _err("established_year", "must be a year")
    max_y = dt.date.today().year
    if year < 1950 or year > max_y:
        raise _err("established_year", f"must be between 1950 and {max_y}")
    return year


def validate_revenue(value) -> int:
    try:
        rev = int(value)
    except (TypeError, ValueError):
        raise _err("monthly_revenue", "must be a whole number of birr")
    if rev < 1000 or rev > 50_000_000:
        raise _err("monthly_revenue", "must be between 1,000 and 50,000,000 birr per month")
    return rev


def validate_employees(value) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise _err("employees", "must be a whole number")
    if n < 1 or n > 2000:
        raise _err("employees", "must be between 1 and 2000")
    return n


def validate_business_name(value) -> str:
    name = str(value or "").strip()
    if not (2 <= len(name) <= 80):
        raise _err("business_name", "must be 2–80 characters")
    return name

