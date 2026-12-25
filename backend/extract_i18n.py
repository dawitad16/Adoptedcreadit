"""Extract the ESKOR_I18N dictionary from public/assets/i18n.js into a shared JSON file.

The single source of truth for translations stays public/assets/i18n.js (used by the
browser). This script parses the three object literals (en / am / om) and writes
backend/i18n.json so server-side features (PDF report, SMS reminders) can reuse the
exact same strings. Run it after editing i18n.js:

    python3 -m backend.extract_i18n
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "public" / "assets" / "i18n.js"
OUT = ROOT / "backend" / "i18n.json"

PAIR_RE = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _unescape(s: str) -> str:
    return json.loads('"' + s.replace("\n", "\\n") + '"')


def _parse_block(text: str) -> dict:
    out = {}
    for m in PAIR_RE.finditer(text):
        try:
            out[_unescape(m.group(1))] = _unescape(m.group(2))
        except Exception:
            out[m.group(1)] = m.group(2)
    return out


def extract() -> dict:
    src = SRC.read_text(encoding="utf-8")
    i_am = src.index("  am: {")
    i_om = src.index("  om: {")
    i_end = src.index("\n};", i_om)
    result = {
        "en": _parse_block(src[:i_am]),
        "am": _parse_block(src[i_am:i_om]),
        "om": _parse_block(src[i_om:i_end]),
    }
    return result


def main():
    data = extract()
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    counts = {k: len(v) for k, v in data.items()}
    print("wrote", OUT, counts)


if __name__ == "__main__":
    main()
