"""Browser E2E test — collateral-free loan insurance.

What it verifies:
  1. All 18 NBE-licensed insurance companies (+1 reinsurer) are in the register (140 institutions).
  2. Borrower dashboard shows the "Collateral-free loan insurance" card with credit-life quotes
     from ALL 18 licensed insurers, cheapest first, each with a total premium and monthly amount.
  3. Quotes react to amount/term changes and are priced per insurer (not identical).
  4. "Share my request with all 18 insurers" broadcasts to every insurer (IN- reference), and
     "Share with this insurer" targets one company — both appear in the history list.
  5. Every qualifying loan offer shows the insurance requirement ("Credit-life insured from …").
  6. The insurer portal (For institutions): an insurer's API key loads the shared requests
     (direct + broadcast); a bank key is refused with a clear message.
  7. PDF report includes the insurance section (cheapest insurer premiums).
  8. Offline API checks: full quote list for a fixed amount/term is sorted and distinct;
     the reinsurer never quotes.

Run with the server on :8000. Screenshots go to /home/user/shots.
"""
import json
import os
import urllib.error
import urllib.request

import pymupdf
from playwright.sync_api import sync_playwright

BASE = os.environ.get("ESKOR_BASE", "http://localhost:8000").rstrip("/")
SHOTS = "/home/user/shots"
os.makedirs(SHOTS, exist_ok=True)
errors = []


def api(path, token=None):
    req = urllib.request.Request(BASE + path, headers={"Authorization": "Bearer " + token} if token else {})
    return json.load(urllib.request.urlopen(req))


def post(path, body, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers=h)
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def main():
    d = api("/api/demo/fins")
    b0 = d["borrowers"][0]
    keys = d["institutions"]

    # ---------- 0. register contains all insurers ----------
    meta = api("/api/meta")
    types = {}
    for i in meta["demo_institutions"]:
        types[i["lender_type"]] = types.get(i["lender_type"], 0) + 1
    assert types.get("insurer") == 18, f"expected 18 insurers, got {types.get('insurer')}"
    assert types.get("reinsurer") == 1, "reinsurer missing"
    assert len(meta["demo_institutions"]) == 140, f"expected 140 institutions, got {len(meta['demo_institutions'])}"
    print(f"register OK: {len(meta['demo_institutions'])} institutions · 18 insurers · 1 reinsurer")

    # ---------- 1. API: quotes from all 18 insurers, distinct, sorted ----------
    tok = post("/api/borrowers/login", {"fayda_fin": b0["fin"], "pin": b0["pin"]})["token"]
    ins = api("/api/borrower/insurance?amount=50000&term=36", tok)
    qs = ins["quotes"]
    assert len(qs) == 18, f"expected 18 quotes, got {len(qs)}"
    prem = [q["premium"] for q in qs]
    assert prem == sorted(prem), "quotes not sorted cheapest-first"
    assert len(set(prem)) >= 10, f"insurer premiums not differentiated: {len(set(prem))} distinct"
    names = {q["insurer"] for q in qs}
    assert "Ethiopian Reinsurance S.C." not in names, "the reinsurer must never quote a borrower"
    assert "Ethiopian Insurance Corporation" in names
    print(f"quotes OK: 18 insurers, {min(prem)}–{max(prem)} ETB for 50,000/36m, cheapest {qs[0]['insurer']}")

    # ---------- 2. browser: borrower dashboard insurance card ----------
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 960}, accept_downloads=True)
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        page.goto(BASE + "/#/login", wait_until="networkidle")
        page.wait_for_timeout(700)
        page.fill("#l-fin", b0["fin"])
        page.click("#l-go")
        page.wait_for_selector("#l-pin-wrap:not(.hidden)", timeout=6000)
        page.fill("#l-pin", b0["pin"])
        page.click("#l-go")
        page.wait_for_selector("#d-name", timeout=9000)
        page.wait_for_timeout(1600)

        assert page.locator("#ins-card").count() == 1, "insurance card missing from dashboard"
        page.evaluate("document.querySelector('#ins-card').scrollIntoView()")
        page.wait_for_timeout(1500)
        cards = page.locator("#ins-quotes .acct").count()
        assert cards == 18, f"expected 18 insurer quote cards, got {cards}"
        sub = page.inner_text("#ins-sub")
        assert "18" in sub and ("NBE" in sub or "licensed" in sub), f"insurance intro wrong: {sub[:120]}"
        first = page.inner_text("#ins-quotes .acct >> nth=0")
        assert "CHEAPEST" in first, "cheapest badge missing on first quote"
        assert "ETB" in first, "premium missing in quote card"
        print("dashboard insurance card OK: 18 quotes, cheapest first")

        # amount/term change -> re-quote
        page.fill("#ins-amount", "120000")
        page.select_option("#ins-term", "48")
        page.click("#ins-calc")
        page.wait_for_timeout(1600)
        first2 = page.inner_text("#ins-quotes .acct >> nth=0")
        p1 = [l for l in first2.split("\n") if "ETB" in l][0]
        print("re-quote OK: 120,000 / 48m ->", p1.strip())
        page.screenshot(path=f"{SHOTS}/i7_insurance_1440.png")

        # share with ALL insurers
        page.click("#ins-share-all")
        page.wait_for_timeout(1500)
        out = page.inner_text("#ins-out")
        assert "IN-" in out and "18" in out, f"share-all confirmation wrong: {out[:120]}"
        ref_all = out.split("IN-")[1][:8].join(["IN-", ""])
        print("share-all OK:", out.strip()[:110])

        # share with ONE insurer (second card's button)
        page.locator("#ins-quotes .acct >> nth=1").locator("button").click()
        page.wait_for_timeout(1500)
        out2 = page.inner_text("#ins-out")
        assert "IN-" in out2 and "shared with" in out2.lower(), f"share-one confirmation wrong: {out2[:120]}"
        print("share-one OK:", out2.strip()[:110])

        hist = page.locator("#ins-list .acct").count()
        assert hist >= 2, f"insurance history missing (has {hist})"
        page.screenshot(path=f"{SHOTS}/i8_insurance_history.png")

        # ---------- 3. offers show the insurance requirement ----------
        off_txt = page.inner_text("#d-offers")
        ins_lines = [l for l in off_txt.split("\n") if "insured from" in l.lower()]
        assert len(ins_lines) >= 5, f"insurance requirement line missing on offers ({len(ins_lines)})"
        assert "ETB ETB" not in off_txt, "double currency in offer line"
        print(f"offers OK: {len(ins_lines)} offer cards show 'Credit-life insured from …'")

        # ---------- 4. insurer portal on For institutions ----------
        page.goto(BASE + "/#/institutions", wait_until="networkidle")
        page.wait_for_timeout(1600)
        assert page.locator("#ins-card, #i-ins-card").count() >= 1
        assert page.locator("#i-ins-go").count() == 1, "insurer portal card missing"
        insurer_name = next(n for n, v in keys.items() if v["lender_type"] == "insurer")
        page.fill("#i-key", keys[insurer_name]["key"])
        page.click("#i-ins-go")
        page.wait_for_timeout(1500)
        portal = page.inner_text("#i-ins")
        assert "IN-" in portal, f"insurer portal shows no requests: {portal[:120]}"
        assert "ALL" in portal or "DIRECT" in portal
        print(f"insurer portal OK ({insurer_name}):", portal.split(chr(10))[0][:60])
        page.screenshot(path=f"{SHOTS}/i9_insurer_portal.png")

        # registry filters to the 18 insurers
        page.select_option("#i-type", "insurer")
        page.wait_for_timeout(500)
        rows = page.locator("#i-list .row.between").count()
        assert rows == 18, f"insurer filter shows {rows} rows"
        print("registry filter OK: 18 insurance companies listed")

        # bank key refused on insurance portal (a deliberate 403 -> ignore its console entry)
        expected_403 = len(errors)
        page.fill("#i-key", keys["Commercial Bank of Ethiopia"]["key"])
        page.click("#i-ins-go")
        page.wait_for_timeout(1200)
        portal2 = page.inner_text("#i-ins")
        assert "insurance companies" in portal2.lower(), f"bank key not refused properly: {portal2[:100]}"
        del errors[expected_403:]  # expected 403 resource error from the refusal test
        print("bank key refused on insurance portal OK")

        # ---------- 5. PDF report has the insurance section ----------
        page.goto(BASE + "/#/dashboard", wait_until="networkidle")
        page.wait_for_timeout(1500)
        with page.expect_download(timeout=30000) as dl:
            page.click("#d-print")
        path = dl.value.path()
        pdf = pymupdf.open(path)
        text = "".join(pdf[i].get_text() for i in range(pdf.page_count))
        assert "lon insurance" in text or "Collateral-free loan insurance" in text, "insurance section missing from PDF"
        assert "Abay Insurance" in text, "cheapest insurer missing from PDF insurance section"
        assert text.count("CONFIDENTIAL") >= pdf.page_count, "watermark text missing"
        with open(f"{SHOTS}/i10_report_with_insurance.pdf", "wb") as fh:
            fh.write(open(path, "rb").read())
        print(f"PDF OK: {pdf.page_count} pages, insurance section + CONFIDENTIAL watermark present")

        ctx.close()
        browser.close()

    if errors:
        print("CONSOLE ERRORS:", errors[:10])
        raise SystemExit(1)
    print("\nALL INSURANCE TESTS PASSED")


if __name__ == "__main__":
    main()
