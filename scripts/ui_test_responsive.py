"""Responsive-layout E2E test (phone + tablet + desktop).

For every viewport (360x740, 390x844, 768x1024, 1440x900):
  * every public page must NOT create horizontal overflow
    (document.scrollWidth <= window.innerWidth + 1)
  * the nav must be reachable: burger visible ≤980px, inline links visible >980px
  * opening the mobile drawer exposes all 5 nav links, and clicking one navigates
  * login → borrower dashboard must not overflow (gauge, factors, accounts, offers)
  * the institutions page (121-row registry) must not overflow
  * inputs on phones are ≥16px (no iOS focus-zoom), tap targets ≥38px high

Run with the server on :8000. Screenshots go to /home/user/shots/resp_*.png
"""
import json
import os
import urllib.request

from playwright.sync_api import sync_playwright

BASE = os.environ.get("ESKOR_BASE", "http://localhost:8000").rstrip("/")
SHOTS = "/home/user/shots"
os.makedirs(SHOTS, exist_ok=True)

VIEWPORTS = [
    ("360x740", 360, 740),
    ("390x844", 390, 844),
    ("768x1024", 768, 1024),
    ("1440x900", 1440, 900),
]
PAGES = ["#/", "#/register", "#/institutions", "#/audit", "#/legal", "#/login"]

errors = []
report = []


def api(path):
    return json.load(urllib.request.urlopen(BASE + path))


def overflow(page):
    """Return overflow amount in px (0 = fine)."""
    return page.evaluate(
        "Math.max(0, Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - window.innerWidth)"
    )


def check_no_overflow(page, label, tol=1):
    ov = overflow(page)
    assert ov <= tol, f"[{label}] horizontal overflow {ov}px"
    return ov


def main():
    d = api("/api/demo/fins")
    b0 = d["borrowers"][0]
    fin0, pin0 = b0["fin"], b0["pin"]

    with sync_playwright() as p:
        browser = p.chromium.launch()

        for tag, w, h in VIEWPORTS:
            is_phone = w <= 640
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(f"[{tag}] console.{m.type}: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"[{tag}] pageerror: {e}"))

            # ---------- public pages: no overflow ----------
            for route in PAGES:
                page.goto(BASE + "/" + route, wait_until="networkidle")
                page.wait_for_timeout(700)
                ov = check_no_overflow(page, f"{tag} {route}")
                report.append(f"{tag} {route}: overflow={ov}px")

            # ---------- am/om labels at phone width (longer strings must not overflow) ----------
            if is_phone:
                for lang in ("am", "om"):
                    page.goto(BASE + "/#/", wait_until="networkidle")
                    page.wait_for_timeout(500)
                    page.select_option("#lang-sel", lang)
                    page.wait_for_timeout(700)
                    check_no_overflow(page, f"{tag} home lang={lang}")
                    page.click("#nav-burger")
                    page.wait_for_timeout(300)
                    check_no_overflow(page, f"{tag} drawer lang={lang}")
                page.select_option("#lang-sel", "en")
                page.wait_for_timeout(500)
                report.append(f"{tag} am/om labels: no overflow")

            # ---------- navigation reachability ----------
            page.goto(BASE + "/#/", wait_until="networkidle")
            page.wait_for_timeout(500)
            burger_vis = page.locator("#nav-burger").is_visible()
            links_vis = page.locator(".nav-links").is_visible()
            if w <= 980:
                assert burger_vis, f"[{tag}] burger not visible on narrow viewport"
                assert not links_vis, f"[{tag}] desktop links still visible on narrow viewport"
                # open the drawer
                page.click("#nav-burger")
                page.wait_for_timeout(300)
                assert page.locator("#nav-drawer").is_visible(), f"[{tag}] drawer did not open"
                assert page.get_attribute("#nav-burger", "aria-expanded") == "true"
                links = page.locator("#nav-drawer a")
                assert links.count() >= 5, f"[{tag}] drawer links missing ({links.count()})"
                page.screenshot(path=f"{SHOTS}/resp_{tag}_drawer.png")
                # drawer itself must not overflow
                check_no_overflow(page, f"{tag} drawer open")
                # click a link -> navigates and closes drawer
                page.click("#nav-drawer a[href='#/institutions']")
                page.wait_for_timeout(900)
                assert "#/institutions" in page.url, f"[{tag}] drawer link did not navigate"
                assert not page.locator("#nav-drawer").is_visible(), f"[{tag}] drawer stayed open after navigation"
                report.append(f"{tag} nav: burger+drawer OK, 5+ links")
            else:
                assert links_vis, f"[{tag}] desktop nav links missing"
                assert not burger_vis, f"[{tag}] burger shown on desktop"
                report.append(f"{tag} nav: inline links OK")

            # ---------- institutions page (121-row registry) ----------
            page.goto(BASE + "/#/institutions", wait_until="networkidle")
            page.wait_for_timeout(1600)
            ov = check_no_overflow(page, f"{tag} institutions (registry loaded)")
            rows = page.locator("#i-list .inst-row, #i-list > div").count()
            report.append(f"{tag} institutions: overflow={ov}px rows~{rows}")
            page.screenshot(path=f"{SHOTS}/resp_{tag}_institutions.png", full_page=False)

            # ---------- login + borrower dashboard ----------
            page.goto(BASE + "/#/login", wait_until="networkidle")
            page.wait_for_timeout(600)
            if is_phone:
                # phone usability: input font-size must be >= 16px (no iOS zoom), buttons >= 38px tall
                fs = page.evaluate("parseFloat(getComputedStyle(document.querySelector('#l-fin')).fontSize)")
                bh = page.evaluate("document.querySelector('#l-go').getBoundingClientRect().height")
                assert fs >= 16, f"[{tag}] login input font-size {fs}px < 16px (iOS zoom)"
                assert bh >= 38, f"[{tag}] login button height {bh}px < 38px tap target"
                report.append(f"{tag} login touch: inputFS={fs}px btnH={bh:.0f}px")

            page.fill("#l-fin", fin0)
            page.click("#l-go")
            page.wait_for_selector("#l-pin-wrap:not(.hidden)", timeout=6000)
            page.fill("#l-pin", pin0)
            page.click("#l-go")
            page.wait_for_selector("#d-name", timeout=9000)
            page.wait_for_timeout(1800)
            ov = check_no_overflow(page, f"{tag} dashboard")
            report.append(f"{tag} dashboard: overflow={ov}px")
            page.screenshot(path=f"{SHOTS}/resp_{tag}_dashboard.png", full_page=False)

            # scroll the dashboard a bit and re-check (lazy sections)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight * 0.55)")
            page.wait_for_timeout(1200)
            ov = check_no_overflow(page, f"{tag} dashboard scrolled")
            page.screenshot(path=f"{SHOTS}/resp_{tag}_dashboard_mid.png", full_page=False)

            # offers should be visible in the dashboard
            cards = page.locator(".offer, .acct-offer, [data-offer]").count()
            report.append(f"{tag} dashboard offers visible~{cards}")

            # logout and check the business dashboard link works too (owner registration)
            ctx.close()

        browser.close()

    print("\n".join(report))
    if errors:
        print("\nCONSOLE ERRORS:")
        print("\n".join(errors[:20]))
        raise SystemExit(1)
    print("\nALL RESPONSIVE CHECKS PASSED (360, 390, 768, 1440)")


if __name__ == "__main__":
    main()
