"""PDF credit report generator — ESKOR.

Produces a printable A4 report for a personal or business credit file with:
  * a diagonal, semi-transparent "CONFIDENTIAL" watermark on every page,
  * a verification stamp (bureau seal) on the first page,
  * the borrower's / business's photo/logo,
  * score gauge summary as bands, factor table, accounts and offer indications,
  * a footer with the report reference, generation time and the audit-chain tip.

All text is drawn with DejaVu Sans (Latin) + Noto Sans Ethiopic (Amharic) fallback via fpdf2.
"""
from __future__ import annotations

import hashlib
import io
import time
from pathlib import Path

from fpdf import FPDF

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "backend" / "fonts"

GREEN = (7, 137, 48)
YELLOW = (247, 198, 15)
RED = (218, 18, 26)
INK = (22, 32, 26)
MUTED = (110, 124, 114)
LINE = (210, 220, 213)
PAPER = (255, 255, 255)

BAND_COLORS = {
    "excellent": (16, 185, 129), "good": (34, 197, 94), "fair": (245, 158, 11),
    "elevated": (249, 115, 22), "high": (239, 68, 68), "thin": (148, 163, 184),
}


_WM_CACHE = {}


def _watermark_png() -> bytes:
    """Full-page A4 RGBA watermark: ONE faint red diagonal 'CONFIDENTIAL' centred on the
    sheet — a watermark, not an overlay. It is painted BEFORE the page content, so text
    printed on top stays perfectly legible. Alpha ~12%."""
    if "png" in _WM_CACHE:
        return _WM_CACHE["png"]
    from PIL import Image, ImageDraw, ImageFont

    W, H = 1240, 1754  # A4 @ 150 dpi
    page = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    font = ImageFont.truetype(str(FONT_DIR / "DejaVuSans-Bold.ttf"), 150)
    tmp = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    bb = tmp.textbbox((0, 0), "CONFIDENTIAL", font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    layer = Image.new("RGBA", (tw + 60, th + 60), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((30 - bb[0], 30 - bb[1]), "CONFIDENTIAL", font=font, fill=(190, 40, 48, 30))
    layer = layer.rotate(45, expand=True, resample=Image.BICUBIC)

    # a SINGLE diagonal pass, centred on the page
    px = (W - layer.width) // 2
    py = (H - layer.height) // 2
    page.alpha_composite(layer, (max(0, px), max(0, py)))

    out = io.BytesIO()
    page.save(out, format="PNG")
    _WM_CACHE["png"] = out.getvalue()
    return _WM_CACHE["png"]


def _hex_to_rgb(hex_color: str):
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (148, 163, 184)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _band_rgb(band: dict):
    key = (band or {}).get("key")
    if key in BAND_COLORS:
        return BAND_COLORS[key]
    return _hex_to_rgb((band or {}).get("color", "#94a3b8"))


class EskorReport(FPDF):
    """Custom FPDF with header/footer/watermark behaviour."""

    def __init__(self, ref: str, lang: str, generated_at: float):
        super().__init__(format="A4")
        self.ref = ref
        self.lang = lang
        self.generated_at = generated_at
        self.set_auto_page_break(auto=True, margin=22)
        self.set_margins(16, 16, 16)
        # fonts: Latin default + Ethiopic for Amharic text
        self.add_font("dejavu", "", str(FONT_DIR / "DejaVuSans.ttf"))
        self.add_font("dejavu", "B", str(FONT_DIR / "DejaVuSans-Bold.ttf"))
        self.add_font("notoeth", "", str(FONT_DIR / "NotoSansEthiopic.ttf"))
        self.add_font("notoeth", "B", str(FONT_DIR / "NotoSansEthiopic-Bold.ttf"))
        self.set_fallback_fonts(["notoeth"])
        self.section_pages = {}  # header callback bookkeeping

    # ---- every page gets the diagonal CONFIDENTIAL watermark (true transparent PNG, drawn first)
    def header(self):
        self._watermarks()
        # header() must not move the content cursor away from the top margin
        self.set_xy(self.l_margin, self.t_margin)

    def _watermarks(self):
        """A real watermark: semi-transparent RGBA PNG painted BEFORE page content, so the
        diagonal CONFIDENTIAL sits behind the text and never covers anything."""
        png = _watermark_png()
        # drawn from the top-left corner, full A4 page; content is printed on top of it
        self.image(io.BytesIO(png), x=0, y=0, w=210, h=297)

    # ---- footer: ref, page number, confidentiality note
    def footer(self):
        self.set_y(-15)
        self.set_draw_color(*LINE)
        self.set_line_width(0.3)
        self.line(16, self.get_y(), 194, self.get_y())
        self.set_font("dejavu", "", 7.5)
        self.set_text_color(*MUTED)
        ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.generated_at))
        left = f"ESKOR credit report · ref {self.ref} · generated {ts}"
        self.set_x(16)
        self.cell(140, 8, left)
        self.set_x(150)
        self.cell(44, 8, f"Page {self.page_no()} · CONFIDENTIAL", align="R")


# ---------- small drawing helpers ----------

def _pill(pdf: FPDF, x: float, y: float, text: str, rgb, w: float | None = None, h: float = 7.2, size: float = 8.0):
    pdf.set_font("dejavu", "B", size)
    tw = pdf.get_string_width(text) + 6
    w = w or max(tw, 14)
    pdf.set_fill_color(*rgb)
    pdf.set_draw_color(*rgb)
    pdf.rect(x, y, w, h, style="F", round_corners=True, corner_radius=h / 2)
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(x, y - 0.4)
    pdf.cell(w, h + 0.8, text, align="C")
    pdf.set_text_color(*INK)
    return w


def _badge(pdf: FPDF, x: float, y: float, text: str, rgb, h: float = 6.6, size: float = 7.6):
    """Outlined badge with coloured text on a tinted background."""
    pdf.set_font("dejavu", "B", size)
    w = pdf.get_string_width(text) + 6.4
    pdf.set_fill_color(*[int(c + (255 - c) * 0.86) for c in rgb])
    pdf.set_draw_color(*rgb)
    pdf.set_line_width(0.35)
    pdf.rect(x, y, w, h, style="DF", round_corners=True, corner_radius=h / 2)
    pdf.set_text_color(*[int(c * 0.62) for c in rgb])
    pdf.set_xy(x, y - 0.5)
    pdf.cell(w, h + 1.0, text, align="C")
    pdf.set_text_color(*INK)
    return w


def _gauge(pdf: FPDF, cx: float, cy: float, r: float, score: int, rgb):
    """Simple 270-degree arc gauge: grey track + coloured progress arc."""
    import math as _m
    start, sweep = 135.0, 270.0

    def arc(a0, a1, color, width):
        pdf.set_draw_color(*color)
        pdf.set_line_width(width)
        n = max(8, int(abs(a1 - a0) / 6))
        px = py = None
        for i in range(n + 1):
            a = _m.radians(a0 + (a1 - a0) * i / n)
            x, y = cx + r * _m.cos(a), cy + r * _m.sin(a)
            if px is not None:
                pdf.line(px, py, x, y)
            px, py = x, y

    arc(start, start + sweep, (226, 232, 228), 4.2)
    a_end = start + sweep * max(1, min(100, score) - 1) / 99.0
    arc(start, a_end, rgb, 4.2)
    # score + /100
    pdf.set_font("dejavu", "B", 30)
    pdf.set_text_color(*rgb)
    pdf.set_xy(cx - 20, cy - 12)
    pdf.cell(40, 14, str(score), align="C")
    pdf.set_font("dejavu", "", 8)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(cx - 20, cy + 2)
    pdf.cell(40, 6, "/ 100", align="C")
    pdf.set_text_color(*INK)


def _fit_size(pdf: FPDF, text: str, max_w: float, size: float, family="dejavu", style="B") -> float:
    """Shrink the font size until text fits within max_w mm."""
    pdf.set_font(family, style, size)
    w = pdf.get_string_width(text)
    if w <= max_w or w == 0:
        return size
    return max(3.6, size * max_w / w)


def _stamp(pdf: FPDF, cx: float, cy: float, ref: str, date_str: str, valid: bool = True):
    """Circular bureau seal — double ring, stacked text block, slight ink tilt."""
    rgb = GREEN if valid else RED
    pdf.set_draw_color(*rgb)
    pdf.set_line_width(0.9)
    # NB: fpdf2 >= 2.8.1 circle(x, y, radius) takes (x, y) as the CENTRE
    pdf.circle(x=cx, y=cy, radius=17, style="D")
    pdf.set_line_width(0.3)
    pdf.circle(x=cx, y=cy, radius=15.6, style="D")

    def centred(text, y, size, style="B", max_w=26.0, family="dejavu"):
        fs = _fit_size(pdf, text, max_w, size, family, style)
        pdf.set_font(family, style, fs)
        pdf.set_xy(cx - max_w / 2, y)
        pdf.cell(max_w, fs * 0.42, text, align="C")

    with pdf.rotation(-7, cx, cy):
        pdf.set_text_color(*rgb)
        centred("ESKOR", cy - 14.0, 8.2, "B", 18)
        centred("CREDIT BUREAU", cy - 9.0, 5.8, "B", 24)
        pdf.set_line_width(0.3)
        pdf.line(cx - 14.5, cy - 4.0, cx + 14.5, cy - 4.0)
        centred("VERIFIED FILE", cy - 3.2, 10.0, "B", 26)
        centred(f"ref {ref}", cy + 3.6, 6.4, "", 24, "dejavu")
        centred(date_str, cy + 7.2, 6.4, "", 24, "dejavu")
        pdf.line(cx - 11.5, cy + 10.4, cx + 11.5, cy + 10.4)
        centred("PROTOTYPE ONLY", cy + 10.7, 5.4, "B", 20)
    pdf.set_text_color(*INK)


def _photo_or_initials(pdf: FPDF, img_bytes, mime, x, y, size, initials: str, round_mask=True):
    """Draw the photo (or a coloured initials disc) inside a square at (x,y)."""
    pdf.set_draw_color(*LINE)
    pdf.set_line_width(0.4)
    if img_bytes:
        try:
            pdf.set_fill_color(244, 247, 245)
            pdf.rect(x, y, size, size, style="DF", round_corners=True, corner_radius=3)
            pdf.image(io.BytesIO(img_bytes), x=x + 0.6, y=y + 0.6, w=size - 1.2, h=size - 1.2)
            return
        except Exception:
            pass
    pdf.set_fill_color(230, 240, 233)
    pdf.rect(x, y, size, size, style="DF", round_corners=True, corner_radius=3)
    pdf.set_font("dejavu", "B", size * 0.42)
    pdf.set_text_color(*GREEN)
    pdf.set_xy(x, y + size * 0.28)
    pdf.cell(size, size * 0.45, initials, align="C")
    pdf.set_text_color(*INK)


def _initials(name: str) -> str:
    parts = [p for p in str(name or "").replace("-", " ").split() if p]
    if not parts:
        return "?"
    return (parts[0][0] + (parts[1][0] if len(parts) > 1 else "")).upper()


def _section_title(pdf: FPDF, title: str, y: float):
    size = 12
    pdf.set_font("dejavu", "B", size)
    # long translated titles must never run past the 178 mm text column
    while size > 8 and pdf.get_string_width(title) > 150:
        size -= 0.5
        pdf.set_font("dejavu", "B", size)
    pdf.set_text_color(*INK)
    pdf.set_xy(16, y)
    pdf.cell(124, 8, title)
    pdf.set_draw_color(*GREEN)
    pdf.set_line_width(0.7)
    pdf.line(16, y + 8.6, 60, y + 8.6)
    pdf.set_draw_color(*LINE)
    pdf.set_line_width(0.3)
    pdf.line(60, y + 8.6, 194, y + 8.6)
    return y + 12


def _kv_row(pdf: FPDF, x, y, w, label: str, value: str, size=9.2, bold_value=True, label_w=42):
    pdf.set_font("dejavu", "", size - 0.4)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(x, y)
    pdf.cell(label_w, 6.6, label)
    pdf.set_font("dejavu", "B" if bold_value else "", size)
    pdf.set_text_color(*INK)
    pdf.set_xy(x + label_w, y)
    pdf.cell(w - label_w, 6.6, value)


# ---------- main entry ----------

def build_report(data: dict) -> bytes:
    """data: a dict assembled by server._report_data() containing everything needed."""
    ref = data["ref"]
    lang = data.get("lang", "en")
    gen_at = data.get("generated_at", time.time())
    kind = data["kind"]  # 'personal' | 'business'

    pdf = EskorReport(ref, lang, gen_at)
    pdf.alias_nb_pages()
    pdf.add_page()
    date_str = time.strftime("%d %b %Y", time.localtime(gen_at))
    t = data["t"]

    # ======================= header band
    pdf.set_fill_color(*GREEN)
    pdf.rect(0, 0, 210, 20, style="F")
    pdf.set_fill_color(*YELLOW)
    pdf.rect(0, 20, 210, 1.8, style="F")
    pdf.set_fill_color(*RED)
    pdf.rect(0, 21.8, 210, 1.8, style="F")
    pdf.set_font("dejavu", "B", 15)
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(16, 3.6)
    pdf.cell(120, 8, "ESKOR")
    pdf.set_font("dejavu", "", 8.4)
    pdf.set_xy(16, 11.0)
    pdf.cell(140, 5, t["rpt.brand"])
    pdf.set_font("dejavu", "B", 10.5)
    pdf.set_xy(120, 6.2)
    pdf.cell(74, 7, t["rpt.personal"] if kind == "personal" else t["rpt.business"], align="R")
    pdf.set_text_color(*INK)
    pdf.set_y(28)

    # ======================= title + photo + stamp
    photo = data.get("photo_bytes")
    _photo_or_initials(pdf, photo, data.get("photo_mime"), 16, 28, 26,
                       _initials(data.get("display_name")))
    pdf.set_font("dejavu", "B", 19)
    pdf.set_xy(46, 28)
    pdf.cell(110, 10, data["display_name"])
    pdf.set_font("dejavu", "", 9.6)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(46, 38)
    pdf.cell(110, 6, data["subtitle"])
    pdf.set_xy(46, 44)
    pdf.cell(110, 6, data["subtitle2"])
    pdf.set_text_color(*INK)

    # stamp at the right on page 1
    _stamp(pdf, 176, 43, ref, date_str)

    y = 60

    # ======================= score summary box
    s = data["score"]
    band = s["band"]
    brgb = _band_rgb(band)
    pdf.set_fill_color(247, 250, 248)
    pdf.set_draw_color(*LINE)
    pdf.set_line_width(0.3)
    pdf.rect(16, y, 178, 46, style="DF", round_corners=True, corner_radius=4)
    _gauge(pdf, 46, y + 22, 17.5, int(s["score"]), brgb)
    pdf.set_font("dejavu", "B", 13)
    pdf.set_xy(78, y + 6)
    pdf.cell(100, 8, t["rpt.score"] + f": {s['score']} / 100")
    bw = _badge(pdf, 78, y + 16, data["band_label"], brgb, h=8, size=9)
    pdf.set_font("dejavu", "", 8.6)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(78, y + 27)
    pdf.cell(112, 5, t["rpt.updated"] + " " + time.strftime("%Y-%m-%d %H:%M", time.localtime(s["computed_at"])))
    offer = s.get("offer") or {}
    ol = data.get("offer_label") or offer.get("label") or ""
    if offer.get("eligible"):
        pdf.set_text_color(*GREEN)
        pdf.set_font("dejavu", "B", 9.6)
        pdf.set_xy(78, y + 33.5)
        amt = f"{int(offer.get('max_amount') or 0):,}"
        pdf.cell(112, 6, t["rpt.pre_qualified"].replace("{amt}", amt))
    else:
        pdf.set_text_color(*MUTED)
        pdf.set_font("dejavu", "", 9)
        pdf.set_xy(78, y + 33.5)
        pdf.cell(112, 6, ol)
    pdf.set_text_color(*INK)
    if s.get("thin_file"):
        pdf.set_font("dejavu", "", 8.2)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(78, y + 39.5)
        pdf.cell(112, 5, t["rpt.thin_note"])
        pdf.set_text_color(*INK)

    y += 54

    # ======================= identity / profile facts
    y = _section_title(pdf, t["rpt.identity"], y)
    for label, value in data["facts"]:
        _kv_row(pdf, 16, y, 178, label, value)
        y += 7.2
    y += 3

    # ======================= factor table
    y = _section_title(pdf, t["rpt.factors"], y)
    # column headers
    pdf.set_font("dejavu", "B", 8)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(16, y)
    pdf.cell(64, 6, t["rpt.factor"])
    pdf.cell(16, 6, t["rpt.weight"], align="C")
    pdf.cell(40, 6, "")
    pdf.cell(30, 6, t["rpt.points"], align="R")
    y += 7.5
    for f in data["factors"]:
        rgb = {"good": GREEN, "warn": (217, 119, 6), "bad": RED, "neutral": (148, 163, 184)}.get(f["status"], MUTED)
        pdf.set_font("dejavu", "B", 9.2)
        pdf.set_text_color(*INK)
        pdf.set_xy(16, y)
        pdf.cell(64, 6, f["label"])
        pdf.set_font("dejavu", "", 8.6)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(80, y)
        pdf.cell(16, 6, f"{round(f['weight'] * 100)}%", align="C")
        # bar
        bx, bw2 = 98, 56
        pdf.set_fill_color(230, 237, 232)
        pdf.rect(bx, y + 1.9, bw2, 2.4, style="F", round_corners=True, corner_radius=1.2)
        pdf.set_fill_color(*rgb)
        pdf.rect(bx, y + 1.9, max(1.2, bw2 * float(f["score01"])), 2.4, style="F", round_corners=True, corner_radius=1.2)
        pdf.set_font("dejavu", "B", 8.8)
        pdf.set_text_color(*INK)
        pdf.set_xy(156, y)
        pdf.cell(38, 6, f"{f['points']} / {f['max_points']}", align="R")
        # detail (may wrap) — draw under the row in small muted text
        pdf.set_font("dejavu", "", 7.6)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(16, y + 5.6)
        pdf.multi_cell(178, 4.2, f["detail"])
        y = pdf.get_y() + 1.6
        pdf.set_text_color(*INK)
    y += 2

    # ======================= accounts
    if data.get("accounts"):
        if y > 215:
            pdf.add_page()
            y = 30
        y = _section_title(pdf, t["rpt.accounts"], y)
        pdf.set_font("dejavu", "B", 7.8)
        pdf.set_text_color(*MUTED)
        pdf.set_xy(16, y)
        for hx, hw, txt in ((16, 52, t["rpt.lender"]), (68, 30, t["rpt.product"]), (98, 24, t["rpt.balance"]),
                            (122, 22, t["rpt.monthly"]), (144, 20, t["rpt.status"]), (164, 30, t["rpt.next_due"])):
            pdf.set_xy(hx, y)
            pdf.cell(hw, 6, txt)
        y += 7.5
        for i, a in enumerate(data["accounts"]):
            if y > 268:
                pdf.add_page()
                y = 30
            pdf.set_fill_color(247, 250, 248) if i % 2 == 0 else pdf.set_fill_color(255, 255, 255)
            pdf.rect(16, y - 1, 178, 7.6, style="F")
            pdf.set_font("dejavu", "B", 8.2)
            pdf.set_text_color(*INK)
            pdf.set_xy(16, y)
            pdf.cell(52, 6, str(a["lender_name"])[:28])
            pdf.set_font("dejavu", "", 8.2)
            pdf.set_xy(68, y)
            pdf.cell(30, 6, str(a["product"]).replace("_", " ")[:16])
            pdf.set_xy(98, y)
            pdf.cell(24, 6, f"{int(a['balance']):,}")
            pdf.set_xy(122, y)
            pdf.cell(22, 6, f"{int(a['installment']):,}")
            pdf.set_xy(144, y)
            pdf.set_text_color(*(RED if a.get("worst_dpd") else GREEN))
            pdf.cell(20, 6, (f"DPD {a['worst_dpd']}" if a.get("worst_dpd") else t["rpt.ontime"][:12]))
            pdf.set_text_color(*INK)
            pdf.set_xy(164, y)
            pdf.cell(30, 6, a.get("next_due_str") or "—")
            y += 7.6
        y += 4

    # ======================= offers
    if data.get("offers"):
        if y > 225:
            pdf.add_page()
            y = 30
        y = _section_title(pdf, t["rpt.offers"], y)
        for o in data["offers"][:6]:
            if y > 262:
                pdf.add_page()
                y = 30
            q = o.get("qualifies")
            pdf.set_font("dejavu", "B", 9)
            pdf.set_text_color(*INK)
            pdf.set_xy(16, y)
            pdf.cell(72, 6.4, str(o["institution"])[:34])
            pdf.set_font("dejavu", "", 8.4)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(90, y)
            pdf.cell(52, 6.4, str(o["product"])[:30])
            pdf.set_font("dejavu", "B", 8.8)
            pdf.set_text_color(*INK)
            pdf.set_xy(142, y)
            rate = f"{o['indicative_rate']}% p.a." if o.get("indicative_rate") is not None else "—"
            pdf.cell(26, 6.4, rate, align="R")
            _badge(pdf, 170, y + 0.2, (t["rpt.matched"] if q else t["rpt.not_yet"]),
                   GREEN if q else (148, 163, 184), h=6.4, size=7.0)
            y += 8.4

    # ======================= insurance (collateral-free loans need an insurer)
    ins = data.get("insurance") or []
    if ins:
        if y > 232:
            pdf.add_page()
            y = 30
        y = _section_title(pdf, t.get("rpt.insurance", "Collateral-free loan insurance"), y)
        for q in ins[:4]:
            if y > 262:
                pdf.add_page()
                y = 30
            pdf.set_font("dejavu", "B", 9)
            pdf.set_text_color(*INK)
            pdf.set_xy(16, y)
            pdf.cell(78, 6.4, str(q["insurer"])[:36])
            pdf.set_font("dejavu", "", 8.4)
            pdf.set_text_color(*MUTED)
            pdf.set_xy(96, y)
            pdf.cell(46, 6.4, f"{q['rate_pct']}% · {q['term_months']}m")
            pdf.set_font("dejavu", "B", 8.8)
            pdf.set_text_color(*INK)
            pdf.set_xy(142, y)
            pdf.cell(26, 6.4, f"{q['premium']:,} ETB", align="R")
            _badge(pdf, 170, y + 0.2, ("#1" if q.get("rank") == 1 else f"#{q.get('rank', '')}"),
                   GREEN if q.get("rank") == 1 else (148, 163, 184), h=6.4, size=7.0)
            y += 8.4
        y += 2

    # ======================= confidential notice + chain tip
    if y > 250:
        pdf.add_page()
        y = 30
    y += 2
    pdf.set_fill_color(253, 248, 231)
    pdf.set_draw_color(*YELLOW)
    pdf.set_line_width(0.4)
    pdf.rect(16, y, 178, 18, style="DF", round_corners=True, corner_radius=3)
    pdf.set_font("dejavu", "B", 8.6)
    pdf.set_text_color(*INK)
    pdf.set_xy(20, y + 2)
    pdf.cell(170, 5, t["rpt.conf_title"])
    pdf.set_font("dejavu", "", 7.8)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(20, y + 7.4)
    pdf.multi_cell(170, 4.2, t["rpt.conf_body"])

    # audit anchor hash on page bottom (not footer)
    y += 21
    pdf.set_font("dejavu", "", 7.4)
    pdf.set_text_color(*MUTED)
    pdf.set_xy(16, y)
    pdf.cell(178, 5, f"{t['rpt.anchor']}: {data['anchor_hash']}")

    out = pdf.output()
    return bytes(out)


def report_hash(data: dict) -> str:
    """Stable content hash printed on the report and logged for tamper evidence."""
    ins0 = (data.get("insurance") or [{}])[0]
    payload = "|".join(str(x) for x in [
        data.get("ref"), data.get("kind"), data.get("display_name"), data["score"]["score"],
        data.get("generated_at", 0), len(data.get("factors") or []),
        ins0.get("premium", ""),
    ])
    return hashlib.sha256(payload.encode()).hexdigest()[:24]
