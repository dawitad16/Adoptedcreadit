"""Browser E2E test for the 4 new features:
  1. profile photo (Fayda pull / upload) + business logo
  2. print-out PDF with diagonal CONFIDENTIAL watermark + stamp (downloaded file inspected)
  3. assessment request — choose one institution OR all institutions
  4. repayment reminder text when the due date is close (prefs + inbox + test send)

Run with the server on :8000 (fresh DB preferred). Screenshots go to /home/user/shots.
"""
import json
import os
import urllib.request

import pymupdf
from playwright.sync_api import sync_playwright

BASE = os.environ.get("ESKOR_BASE", "http://localhost:8000").rstrip("/")
SHOTS = "/home/user/shots"
os.makedirs(SHOTS, exist_ok=True)
errors = []


def api(path):
    return json.load(urllib.request.urlopen(BASE + path))


def main():
    d = api("/api/demo/fins")
    b0 = d["borrowers"][0]
    fin0, pin0 = b0["fin"], b0["pin"]

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 960}, accept_downloads=True)
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        # ---------- login as demo borrower Abebe ----------
        page.goto(BASE + "/#/login", wait_until="networkidle")
        page.wait_for_timeout(800)
        page.fill("#l-fin", fin0)
        page.click("#l-go")                       # step 1: FIN -> reveals the PIN field
        page.wait_for_selector("#l-pin-wrap:not(.hidden)", timeout=6000)
        page.fill("#l-pin", pin0)
        page.click("#l-go")
        page.wait_for_selector("#d-name", timeout=9000)
        page.wait_for_timeout(1200)
        print("login OK ->", page.inner_text("#d-name"))

        # ---------- 1. PHOTO: avatar visible + photo card controls ----------
        assert page.locator("#d-avatar").count() == 1, "dashboard avatar missing"
        assert page.locator("#ph-avatar").count() == 1, "photo card avatar missing"
        page.wait_for_timeout(900)
        img_ok = page.evaluate("!!document.querySelector('#d-avatar img')")
        assert img_ok, "seeded Fayda photo not displayed in header avatar"
        ph_src = page.inner_text("#ph-src")
        assert any(k in ph_src for k in ("Fayda", "Uploaded", "uploaded")), f"photo source label wrong: {ph_src}"
        print("photo shown, source label:", ph_src)

        # pull from Fayda explicitly
        page.click("#ph-fayda")
        page.wait_for_timeout(900)

        # upload a real PNG (generated in-browser) through the file input
        page.evaluate("""() => {
            const c = document.createElement('canvas'); c.width = 240; c.height = 240;
            const g = c.getContext('2d');
            g.fillStyle = '#078930'; g.fillRect(0,0,240,240);
            g.fillStyle = '#fcdd09'; g.beginPath(); g.arc(120,120,70,0,Math.PI*2); g.fill();
            g.fillStyle = '#da121a'; g.fillRect(60,190,120,24);
            c.toBlob((b) => {
                const f = new File([b], 'me.png', {type: 'image/png'});
                const dt = new DataTransfer(); dt.items.add(f);
                const inp = document.querySelector('#ph-file');
                inp.files = dt.files;
                inp.dispatchEvent(new Event('change', {bubbles:true}));
            }, 'image/png');
        }""")
        page.wait_for_timeout(1600)
        src2 = page.inner_text("#ph-src")
        assert "Uploaded" in src2 or "uploaded" in src2.lower(), f"upload did not register: {src2}"
        print("photo upload OK ->", src2)
        page.screenshot(path=f"{SHOTS}/f1_photo_card.png", full_page=False)

        # ---------- 2. PRINT-OUT PDF: download and inspect ----------
        with page.expect_download(timeout=20000) as dl:
            page.click("#d-print")
        path = dl.value.path()
        pdf = pymupdf.open(path)
        assert pdf.page_count >= 1
        text0 = pdf[0].get_text()
        assert "CONFIDENTIAL" in text0, "watermark text missing from PDF page 1"
        assert "VERIFIED FILE" in text0 or "ESKOR CREDIT BUREAU" in text0, "stamp missing from PDF"
        assert "CREDIT REPORT" in text0.upper() or "credit report" in text0.lower(), "report title missing"
        # watermark must be an IMAGE (drawn behind content), not text over content
        imgs = pdf[0].get_images(full=True)
        assert len(imgs) >= 1, "watermark/photo image missing in PDF"
        # count image blocks on page: watermark + photo
        info = pdf[0].get_image_info()
        assert len(info) >= 2, f"expected watermark + photo images, got {len(info)}"
        print(f"personal PDF OK: pages={pdf.page_count} images={len(info)} size={os.path.getsize(path)}")
        pdf[0].get_pixmap(dpi=90).save(f"{SHOTS}/f2_report_pdf_p1.png")

        # ---------- 3. ASSESSMENT: choose ONE institution ----------
        page.wait_for_selector("#as-scope", timeout=5000)
        assert page.locator("#as-scope .scope-opt").count() == 2, "scope chooser missing"
        page.click('#as-scope .scope-opt[data-scope="institution"]')
        page.wait_for_timeout(500)
        assert page.locator("#as-inst").is_visible(), "institution dropdown not shown"
        opts = page.locator("#as-inst option").count()
        assert opts >= 5, f"institution options missing: {opts}"
        # pick institution 1 by index 1
        page.select_option("#as-inst", index=1)
        page.select_option("#as-purpose", "loan_application")
        page.fill("#as-note", "E2E one-institution request")
        page.click("#as-go")
        page.wait_for_timeout(1200)
        out = page.inner_text("#as-out")
        assert "AS-" in out, f"assessment ref missing: {out}"
        print("assessment (one institution) OK ->", out.strip()[:70])

        # ---------- AND from ALL institutions ----------
        page.click('#as-scope .scope-opt[data-scope="all"]')
        page.wait_for_timeout(300)
        assert not page.locator("#as-inst").is_visible(), "institution dropdown should hide for ALL"
        page.select_option("#as-purpose", "prequal")
        page.fill("#as-note", "E2E all-institutions request")
        page.click("#as-go")
        page.wait_for_timeout(1200)
        out2 = page.inner_text("#as-out")
        assert "AS-" in out2 and "All institutions" in out2, f"all-institutions ref missing: {out2}"
        print("assessment (all institutions) OK ->", out2.strip()[:70])

        # list shows both
        page.wait_for_timeout(600)
        hist = page.inner_text("#as-list")
        assert hist.count("AS-") >= 2, "assessment history missing entries"
        page.screenshot(path=f"{SHOTS}/f3_assessment_card.png", full_page=False)

        # ---------- 4. REMINDERS: prefs, upcoming, inbox, test send ----------
        assert page.locator("#rem-card").count() == 1, "reminders card missing"
        up = page.inner_text("#rm-upcoming")
        assert "ETB" in up or "የ" in up or "installment" in up.lower(), f"upcoming list empty: {up[:80]}"
        page.fill("#rm-days", "6")
        page.select_option("#rm-lang", "am")
        page.click("#rm-save")
        page.wait_for_timeout(800)
        page.click("#rm-test")
        page.wait_for_timeout(1200)
        inbox = page.inner_text("#rm-inbox")
        assert "ESKOR" in inbox, f"test reminder not in inbox: {inbox[:120]}"
        # amharic body contains the Ethiopic word
        assert "ክፍያ" in inbox or "ይከፈላል" in inbox, "Amharic SMS not rendered"
        print("reminders OK: prefs saved, test SMS in inbox (Amharic)")
        page.screenshot(path=f"{SHOTS}/f4_reminders_card.png", full_page=False)
        # back to EN prefs for other screens/tests
        page.select_option("#rm-lang", "en"); page.fill("#rm-days", "5"); page.click("#rm-save")
        page.wait_for_timeout(500)

        # ---------- due chip on accounts list ----------
        accts_text = page.inner_text("#d-accounts")
        assert any(k in accts_text for k in ("due", "Due", "ይከፈላል", "ቀን")), "due dates not shown on accounts"
        print("due dates shown on accounts list OK")

        # ---------- 1b. BUSINESS LOGO on business dashboard ----------
        page.goto(BASE + "/#/business/1", wait_until="networkidle")
        page.wait_for_timeout(1600)
        assert page.locator("#b-logo").count() == 1, "business logo slot missing"
        assert page.evaluate("!!document.querySelector('#b-logo img')"), "seeded business logo not shown"
        # upload a new logo
        page.evaluate("""() => {
            const c = document.createElement('canvas'); c.width = 240; c.height = 240;
            const g = c.getContext('2d');
            g.fillStyle = '#12406e'; g.fillRect(0,0,240,240);
            g.fillStyle = '#fcdd09'; g.fillRect(40,40,160,160);
            c.toBlob((b) => {
                const f = new File([b], 'logo.png', {type: 'image/png'});
                const dt = new DataTransfer(); dt.items.add(f);
                const inp = document.querySelector('#b-logo-file');
                inp.files = dt.files;
                inp.dispatchEvent(new Event('change', {bubbles:true}));
            }, 'image/png');
        }""")
        page.wait_for_timeout(1600)
        assert page.evaluate("!!document.querySelector('#b-logo img')"), "uploaded business logo not shown"
        print("business logo upload OK")

        # business PDF (has logo + watermark + stamp)
        with page.expect_download(timeout=20000) as dl2:
            page.click("#b-print")
        path2 = dl2.value.path()
        pdf2 = pymupdf.open(path2)
        t2 = pdf2[0].get_text()
        assert "CONFIDENTIAL" in t2 and ("VERIFIED FILE" in t2 or "ESKOR CREDIT BUREAU" in t2)
        assert len(pdf2[0].get_image_info()) >= 2, "business PDF should have watermark + logo image"
        print("business PDF OK:", dl2.value.suggested_filename, os.path.getsize(path2), "bytes")
        page.screenshot(path=f"{SHOTS}/f5_business_logo.png", full_page=False)

        # ---------- institution-side assessment list ----------
        insts = d["institutions"]
        key = insts[list(insts)[0]]["key"]
        page.goto(BASE + "/#/institutions", wait_until="networkidle")
        page.wait_for_timeout(1400)
        page.fill("#i-key", key)
        page.click("#i-assess-go")
        page.wait_for_timeout(1200)
        ia = page.inner_text("#i-assess")
        assert "AS-" in ia, f"institution assessments not listed: {ia[:100]}"
        print("institution-side assessment list OK")
        page.screenshot(path=f"{SHOTS}/f6_inst_assessments.png", full_page=False)

        browser.close()

    # filter benign 404s for photo of brand-new business etc.
    real = [e for e in errors if "favicon" not in e.lower()]
    print("\nCONSOLE/PAGE ERRORS:", len(real))
    for e in real[:10]:
        print("  ", e)
    print("\nALL FEATURE TESTS PASSED")


if __name__ == "__main__":
    main()
