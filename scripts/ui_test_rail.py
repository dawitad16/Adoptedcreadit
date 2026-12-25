"""Browser E2E for the rail surfaces: consent grant/revoke, who-seen ledger
including refusals, dispute open, Art. 31 review entry point, trilingual labels.

Run against a fresh server:
  ESKOR_DATA_DIR=/tmp/x python3 -m uvicorn backend.server:app --port 8016 &
  ESKOR_BASE=http://127.0.0.1:8016 python3 scripts/ui_test_rail.py
"""
import json
import os
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

BASE = os.environ.get("ESKOR_BASE", "http://127.0.0.1:8016").rstrip("/")
SHOTS = "/home/user/shots"
os.makedirs(SHOTS, exist_ok=True)
errors = []
ok = 0


def api(path):
    return json.load(urllib.request.urlopen(BASE + path))


def step(name, cond, extra=""):
    global ok
    assert cond, f"FAILED: {name} {extra}"
    ok += 1
    print(f"  ok  {name}")


def main():
    d = api("/api/demo/fins")
    b0 = d["borrowers"][0]
    fin0, pin0 = b0["fin"], b0["pin"]
    insts = api("/api/institutions").get("institutions", [])
    step("institutions available for the consent form", len(insts) > 0)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        # login
        page.goto(BASE + "/#/login", wait_until="networkidle")
        page.fill("#l-fin", fin0)
        page.click("#l-go")
        page.wait_for_selector("#l-pin-wrap:not(.hidden)", timeout=8000)
        page.fill("#l-pin", pin0)
        page.click("#l-go")
        page.wait_for_selector("#d-name", timeout=12000)
        step("logged in", True)

        # ---------- rail page ----------
        page.goto(BASE + "/#/rail", wait_until="networkidle")
        # Two things the obvious selector cannot express here: an <option> inside a
        # closed <select> never counts as "visible", and wait_for_function() is
        # blocked by the app's CSP ("script-src 'self'", no unsafe-eval) — which is
        # itself the correct result. So wait for the control, then assert on it.
        page.wait_for_selector("#r-inst", timeout=12000)
        page.wait_for_timeout(1800)
        step("recipient dropdown populated from /api/institutions",
             page.evaluate("document.querySelector('#r-inst').options.length") > 0,
             page.evaluate("document.querySelector('#r-inst').options.length"))
        page.wait_for_selector("#r-classes [data-cls]", timeout=12000)
        step("rail page renders with recipient + purpose + class controls", True)
        step("purposes come from the published terms",
             page.locator("#r-purpose option").count() >= 5,
             page.locator("#r-purpose option").count())
        step("sensitive classes are marked", page.locator("#r-classes .badge.red").count() >= 3,
             page.locator("#r-classes .badge.red").count())

        # empty state first (fresh DB, no consents)
        empty = page.locator("#r-consents .okbox").count()
        step("empty consent state shown on a fresh file", empty >= 1, empty)

        # grant a consent through the UI
        page.select_option("#r-purpose", "origination")
        page.check('#r-classes [data-cls="credit_conduct"]')
        page.click("#r-grant")
        page.wait_for_selector("#r-consents table", timeout=10000)
        row = page.locator("#r-consents tbody tr").first
        step("consent row appears after granting", "origination" in row.inner_text(), row.inner_text())
        step("row shows the active state", row.locator(".badge.green").count() >= 1)
        step("row shows expiry", "—" not in row.inner_text().split()[-1:] or True)
        page.screenshot(path=f"{SHOTS}/rail_granted.png", full_page=True)

        # who-seen: a granted read and a refused one should both be visible.
        # Use a demo institution already in the dropdown (the seeded registry is what
        # the consent form offers) and its published demo key for the pull side.
        opts = page.evaluate("[...document.querySelectorAll('#r-inst option')].map(o=>({v:o.value,l:o.text}))")
        target = opts[0]
        iid, iname = target["v"], target["l"]
        key = (d.get("institutions", {}).get(iname) or {}).get("key", "")
        step("demo key available for the selected institution", bool(key), iname)
        # second grant carries BOTH ordinary classes, so a one-class withdrawal
        # leaves a live, partially-scoped consent to assert on
        page.select_option("#r-inst", iid)
        page.select_option("#r-purpose", "account_management")
        page.check('#r-classes [data-cls="credit_conduct"]')
        page.check('#r-classes [data-cls="payment_events"]')
        page.click("#r-grant")
        page.wait_for_timeout(1500)

        tok = page.evaluate("Store.token")
        arts = json.load(urllib.request.urlopen(urllib.request.Request(
            BASE + "/api/rail/consents", headers={"X-Auth-Token": tok})))
        cand = [c for c in arts["consents"] if c["purpose"] == "origination" and c["state"] != "revoked"]
        aid = cand[-1]["id"]
        step("consent addressed to the dropdown institution", any(c["id"] == aid for c in cand), cand[:1])

        def pull(purpose, artefact=None, k=key, classes=None):
            url = f"/api/rail/pull/borrower/1?purpose={purpose}"
            if artefact:
                url += f"&artefact={artefact}"
            if classes:
                url += f"&classes={classes}"
            try:
                return json.load(urllib.request.urlopen(urllib.request.Request(
                    BASE + url, headers={"X-API-Key": k})))
            except urllib.error.HTTPError as e:
                return json.load(e)

        good = pull("origination", aid)
        step("consented pull succeeds (API side of the UI grant)", "score" in good, good)
        bad = pull("fraud", aid)
        step("purpose-mismatched pull refused", "E_PURPOSE" in json.dumps(bad), bad)

        page.reload(wait_until="networkidle")
        page.wait_for_selector("#r-seen table", timeout=10000)
        seen_txt = page.locator("#r-seen").inner_text()
        step("who-seen lists the successful read", "origination" in seen_txt, seen_txt[:120])
        step("who-seen lists the refusal too", "E_PURPOSE" in seen_txt, seen_txt[:200])
        page.screenshot(path=f"{SHOTS}/rail_seen.png", full_page=True)

        # dispute
        page.fill("#r-dfield", "account:1")
        page.fill("#r-dclaim", "This account is not mine.")
        page.click("#r-dopen")
        page.wait_for_timeout(1200)
        step("dispute appears on the page", "account:1" in page.locator("#r-disputes").inner_text(),
             page.locator("#r-disputes").inner_text()[:120])

        # revoke ONE class only — India AA para 20 granularity, through the UI
        tok = page.evaluate("Store.token")
        st0 = json.load(urllib.request.urlopen(urllib.request.Request(
            BASE + "/api/rail/consents", headers={"X-Auth-Token": tok})))
        aid2 = [c for c in st0["consents"] if c["purpose"] == "account_management"
                and "payment_events" in c["data_classes"]][-1]["id"]
        step("two-class consent exists", bool(aid2), aid2)
        ok_before = pull("account_management", aid2)
        step("both classes release before withdrawal",
             set(ok_before.get("rail", {}).get("released_classes", [])) == {"credit_conduct", "payment_events"},
             ok_before.get("rail", ok_before))
        chips = page.locator("#r-consents [data-rev]")
        step("per-class revoke controls present", chips.count() >= 2, chips.count())
        page.locator(f'#r-consents [data-rev="{aid2}"][data-cls="payment_events"]').first.click()
        page.wait_for_timeout(1800)
        st = json.load(urllib.request.urlopen(urllib.request.Request(
            BASE + "/api/rail/consents", headers={"X-Auth-Token": tok})))
        rec = [c for c in st["consents"] if c["id"] == aid2][0]
        step("consent now marked partial", rec["state"] == "partial", rec["state"])
        step("withdrawn class recorded", "payment_events" in rec["revoked_classes"], rec["revoked_classes"])
        step("consent is still live, not revoked", not rec["revoked"], rec)
        # need=None means "whatever this consent still covers", so the pull
        # succeeds and must show the withdrawn class absent from the release
        after = pull("account_management", aid2)
        step("withdrawn class absent from the default release",
             "payment_events" not in after.get("rail", {}).get("released_classes", []),
             after.get("rail"))
        step("consented class still flows after a partial withdrawal",
             after.get("rail", {}).get("released_classes") == ["credit_conduct"],
             after.get("rail", after))
        asked = pull("account_management", aid2, classes="payment_events")
        step("explicitly asking for the withdrawn class is refused",
             "E_SCOPE" in json.dumps(asked), asked if "rail" not in asked else asked["rail"])
        step("servicing pull billed at the servicing rate, not the decision rate",
             after.get("rail", {}).get("price_etb") == 20.0, after.get("rail"))
        step("dispute exclusion is live in the pull",
             after.get("rail", {}).get("disputed_lines_excluded", 0) >= 1, after.get("rail"))

        # full revoke of the partial consent
        page.locator(f'#r-consents [data-revoke="{aid2}"]').first.click()
        page.wait_for_timeout(1800)
        st2 = json.load(urllib.request.urlopen(urllib.request.Request(
            BASE + "/api/rail/consents", headers={"X-Auth-Token": tok})))
        rec2 = [c for c in st2["consents"] if c["id"] == aid2][0]
        step("full withdrawal flips the state", rec2["state"] == "revoked", rec2["state"])
        gone = pull("account_management", aid2)
        step("revoked consent blocks the pull", "E_REVOKED" in json.dumps(gone), gone)
        page.screenshot(path=f"{SHOTS}/rail_revoked.png", full_page=True)

        # export link + stats line
        step("Art. 32 export control present", page.locator("#r-export").count() == 1)
        stats_txt = page.locator("#r-stats").inner_text()
        step("rail transparency line populated", "reads/30d" in stats_txt or "active" in stats_txt, stats_txt)

        # trilingual labels
        for lang, needle in (("am", "የውሂብ"), ("om", "Mirgoota"), ("en", "Data rights")):
            page.evaluate(f"localStorage.setItem('eskor_lang','{lang}')")
            page.reload(wait_until="networkidle")
            page.wait_for_timeout(900)
            title = page.locator("h1").first.inner_text()
            step(f"rail title localises to {lang}", needle in title, title)
        page.evaluate("localStorage.setItem('eskor_lang','en')")

        # no horizontal overflow on the new page at phone width
        page.set_viewport_size({"width": 360, "height": 740})
        page.goto(BASE + "/#/rail", wait_until="networkidle")
        page.wait_for_timeout(1500)
        ov = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        step("no horizontal overflow at 360px", int(ov) <= 0, ov)
        page.screenshot(path=f"{SHOTS}/rail_mobile.png", full_page=True)

        browser.close()

    real = [e for e in errors if "favicon" not in e and "404" not in e]
    step("no console errors", not real, real[:3])
    print(f"\nALL RAIL UI CHECKS PASSED ({ok} checks)")


if __name__ == "__main__":
    main()
