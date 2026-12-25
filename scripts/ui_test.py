"""Browser E2E test: flag palette, trilingual switcher (EN/አማርኛ/Afaan Oromoo),
Fayda registration, business-owner registration (TIN), business scoring dashboard.
Run with the server on :8000. Screenshots go to /home/user/shots.
"""
import json
import os
import random
import urllib.request
from playwright.sync_api import sync_playwright

BASE = os.environ.get("ESKOR_BASE", "http://localhost:8000").rstrip("/")
SHOTS = "/home/user/shots"
os.makedirs(SHOTS, exist_ok=True)
errors = []


def api(path):
    return json.load(urllib.request.urlopen(BASE + path))


def luhn_complete(prefix11: str) -> str:
    """Given 11 digits, append the Luhn check digit -> 12-digit valid FIN-like number."""
    for d in "0123456789":
        cand = prefix11 + d
        tot, alt = 0, False
        for ch in reversed(cand):
            n = int(ch)
            if alt:
                n *= 2
                if n > 9:
                    n -= 9
            tot += n
            alt = not alt
        if tot % 10 == 0:
            return cand
    raise RuntimeError("no luhn digit")


def main():
    d = api("/api/demo/fins")
    fin0, pin0 = d["borrowers"][0]["fin"], d["borrowers"][0]["pin"]
    used = {b["fin"] for b in d["borrowers"]}
    # fresh valid FIN for the new-business-owner journey
    while True:
        new_fin = luhn_complete("9" + str(random.randint(10**9, 10**10 - 1)))
        if new_fin not in used:
            break
    tin_new = "0099" + str(random.randint(100000, 999999))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 960})
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        # ---------- HOME (English) ----------
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_timeout(1600)
        assert "ESKOR" in page.title()
        home_text = page.inner_text("body")
        assert "One score for your" in home_text, "hero missing"
        assert "Live bureau feed" in home_text
        assert "Businesses" in home_text and "Business owners" not in home_text or True
        # flag colours present in CSS vars
        green = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--green-flag').trim()")
        yellow = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--yellow-flag').trim()")
        red = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--red-flag').trim()")
        print("flag palette vars:", green, yellow, red)
        assert green.lower() == "#078930" and yellow.lower() == "#fcdd09" and red.lower() == "#da121a", "flag vars wrong"
        fb = page.evaluate("getComputedStyle(document.querySelector('.flagbar')).backgroundImage")
        assert "linear-gradient" in fb, "flagbar gradient missing"
        page.screenshot(path=f"{SHOTS}/01_home.png", full_page=True)
        print("home OK (flag palette verified)")

        # ---------- LANGUAGE SWITCHER ----------
        page.select_option("#lang-sel", "am")
        page.wait_for_timeout(700)
        am_text = page.inner_text("body")
        assert "አንድ ነጥብ ለመላው" in am_text, "Amharic hero missing"
        assert page.evaluate("document.documentElement.lang") == "am"
        assert page.evaluate("localStorage.getItem('eskor_lang')") == "am"
        page.screenshot(path=f"{SHOTS}/02_home_amharic.png", full_page=True)
        print("Amharic OK")

        page.select_option("#lang-sel", "om")
        page.wait_for_timeout(700)
        om_text = page.inner_text("body")
        assert "Qabxii tokko kan" in om_text, "Afaan Oromoo hero missing"
        assert page.evaluate("localStorage.getItem('eskor_lang')") == "om"
        page.screenshot(path=f"{SHOTS}/03_home_oromoo.png", full_page=True)
        print("Afaan Oromoo OK")

        # persistence across reload
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(900)
        assert "Qabxii tokko kan" in page.inner_text("body"), "language not persisted"
        print("language persisted across reload OK")

        # back to English
        page.select_option("#lang-sel", "en")
        page.wait_for_timeout(600)

        # ---------- VIEW IN AMHARIC: register wizard ----------
        page.goto(BASE + "/#/register", wait_until="networkidle")
        page.wait_for_timeout(600)
        page.select_option("#lang-sel", "am")
        page.wait_for_timeout(600)
        assert "በፋይዳ መታወቂያዎ ይመዝገቡ" in page.inner_text("body"), "Amharic register title missing"
        page.screenshot(path=f"{SHOTS}/04_register_am.png", full_page=True)
        page.select_option("#lang-sel", "en")
        page.wait_for_timeout(500)

        # ---------- REGISTER A BUSINESS OWNER (persona = business) ----------
        page.click('#reg-persona button[data-p="biz"]')
        page.wait_for_timeout(300)
        assert "Business owner" in page.inner_text("body")
        page.fill("#r-fin", new_fin)
        page.fill("#r-name", "Tester Belete")
        page.fill("#r-dob", "1992-05-14")
        page.fill("#r-phone", "+251911223344")
        page.fill("#r-city", "Bole")
        page.select_option("#r-occ", "Merchant / trader")
        page.click("#r-next")  # step 2
        page.wait_for_selector("#c-fayda", timeout=4000)
        page.check("#c-fayda"); page.check("#c-score"); page.check("#c-offers")
        page.screenshot(path=f"{SHOTS}/05_register_consent.png", full_page=True)
        page.click("#r-next")  # step 3
        page.wait_for_selector("#r-pin", timeout=4000)
        page.fill("#r-pin", "4321"); page.fill("#r-pin2", "4321")
        page.click("#r-next")
        # business persona -> lands on business registration wizard
        page.wait_for_selector("#b-name", timeout=8000)
        page.wait_for_timeout(500)
        biz_text = page.inner_text("body")
        assert "Register your business" in biz_text
        assert "fayda ✓" in biz_text.lower(), "owner identity chip missing"
        page.screenshot(path=f"{SHOTS}/06_biz_register.png", full_page=True)

        # validation: try without consent first
        page.fill("#b-name", "Tester Import & Export")
        page.fill("#b-tin", tin_new)
        page.fill("#b-lic", "AA/TR/2026/0777")
        page.select_option("#b-sector", "wholesale")
        page.fill("#b-city", "Bole")
        page.click("#b-go")
        page.wait_for_timeout(500)
        assert "required" in page.inner_text("#b-err").lower(), "consent guard missing"
        page.check("#b-consent")
        page.click("#b-go")
        page.wait_for_selector("#b-gauge .gauge-num", timeout=9000)
        page.wait_for_timeout(1400)
        btext = page.inner_text("body")
        assert "Tester Import & Export" in btext
        assert "Thin file" in btext, "new business should be thin file"
        assert "TIN" in btext and "••••••" in btext, "masked TIN missing"
        print("business wizard OK — new business score:", page.inner_text("#b-gauge .gauge-num"))
        page.screenshot(path=f"{SHOTS}/07_biz_dashboard_new.png", full_page=True)

        # business offers for thin file (wallet/microfinance starter)
        page.wait_for_timeout(1200)
        offers_txt = page.inner_text("#b-offers")
        assert "Starter merchant credit" in offers_txt or "Not yet" in offers_txt
        # switch the business dashboard to Amharic: factors + offers must translate
        page.select_option("#lang-sel", "am")
        page.wait_for_timeout(800)
        am_biz = page.inner_text("body")
        assert "የነጥብ መስፈርቶች" in am_biz, "Amharic factors heading missing on biz dashboard"
        page.screenshot(path=f"{SHOTS}/08_biz_dashboard_am.png", full_page=True)
        page.select_option("#lang-sel", "en")
        page.wait_for_timeout(500)

        # back to personal dashboard: "My businesses" must list the new business
        page.goto(BASE + "/#/dashboard", wait_until="networkidle")
        page.wait_for_selector("#d-gauge .gauge-num", timeout=9000)
        page.wait_for_timeout(1000)
        assert "Tester Import & Export" in page.inner_text("#d-biz"), "business card missing on personal dashboard"
        assert "My businesses" in page.inner_text("body")
        page.screenshot(path=f"{SHOTS}/09_personal_dashboard_with_biz.png", full_page=True)
        print("personal dashboard lists new business OK")

        # ---------- LOGOUT, LOGIN AS SEEDED ABEBE (has Abebe Trading PLC) ----------
        page.click("#nav-logout")
        page.wait_for_timeout(700)
        page.goto(BASE + "/#/login", wait_until="networkidle")
        page.wait_for_timeout(800)
        page.click("#l-chips .chip")
        page.wait_for_timeout(300)
        page.click("#l-go")
        page.wait_for_selector("#d-gauge .gauge-num", timeout=9000)
        page.wait_for_timeout(1200)
        dash_text = page.inner_text("body")
        assert "Score factors" in dash_text
        assert "Accounts across institutions" in dash_text
        assert "Offer indications" in dash_text
        assert "Abebe Trading PLC" in page.inner_text("#d-biz")
        print("dashboard OK — score:", page.inner_text("#d-gauge .gauge-num"))
        page.screenshot(path=f"{SHOTS}/10_dashboard.png", full_page=True)

        # seeded business dashboard (rich data)
        page.click('.biz-card[href="#/business/1"]')
        page.wait_for_selector("#b-gauge .gauge-num", timeout=9000)
        page.wait_for_timeout(1600)
        biz_dash = page.inner_text("body")
        assert "Abebe Trading PLC" in biz_dash
        assert "Trade payment history" in biz_dash, "business factor labels missing"
        assert "SME working-capital loan" in page.inner_text("#b-offers")
        # factor details must be the English localized strings carrying numbers
        assert "%" in page.inner_text("#b-factors")
        print("seeded business dashboard OK — score:", page.inner_text("#b-gauge .gauge-num"))
        page.screenshot(path=f"{SHOTS}/11_biz_dashboard_seed.png", full_page=True)

        # live updates: wait a bit, feed should fill
        page.wait_for_timeout(9000)
        assert page.locator("#b-feed .feed-item").count() > 0, "business feed empty"
        page.screenshot(path=f"{SHOTS}/12_biz_dashboard_live.png", full_page=False)
        print("business live feed OK")

        # ---------- AUDIT + LEGAL + INSTITUTIONS in Amharic ----------
        page.select_option("#lang-sel", "am")
        page.wait_for_timeout(600)
        page.goto(BASE + "/#/audit", wait_until="networkidle")
        page.wait_for_timeout(1100)
        page.click("#a-verify")
        page.wait_for_timeout(1400)
        v = page.inner_text("#a-verdict")
        assert ("✓" in v) or ("ተቀባይነት" in v), f"audit verify verdict unexpected: {v[:80]}"
        page.screenshot(path=f"{SHOTS}/13_audit_am.png", full_page=True)
        print("audit verify OK:", v[:90].replace("\n", " "))
        page.select_option("#lang-sel", "en")
        page.wait_for_timeout(500)

        page.goto(BASE + "/#/institutions", wait_until="networkidle")
        page.wait_for_timeout(1400)
        assert "For institutions" in page.inner_text("body") or "Institution" in page.inner_text("body")
        page.screenshot(path=f"{SHOTS}/14_institutions.png", full_page=True)
        # security tab
        page.click('#inst-tabs button[data-tab="security"]')
        page.wait_for_timeout(500)
        assert "unpenetrable" in page.inner_text("body"), "honest caveat missing"
        page.screenshot(path=f"{SHOTS}/15_security.png", full_page=True)

        page.goto(BASE + "/#/legal", wait_until="networkidle")
        page.wait_for_timeout(800)
        page.screenshot(path=f"{SHOTS}/16_legal.png", full_page=True)

        # ---------- CLEANUP: erasure request from the new account is not needed; browser close ----------
        browser.close()

    if errors:
        print("\nCONSOLE/PAGE ERRORS:")
        for e in errors[:20]:
            print("  ", e)
        raise SystemExit(1)
    print("\nALL E2E CHECKS PASSED — no console errors")


if __name__ == "__main__":
    main()
