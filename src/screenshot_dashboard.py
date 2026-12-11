"""Screenshot the retention notebook page in headless Chromium and fail on any JavaScript error.

Run:  python src/screenshot_dashboard.py [path/to/page.html]

Checks: no page or console errors, every figure rendered an SVG, no sideways scroll at 390 px, the cohort
highlight reaches all four cohort figures, and clicking a segment re-fills the customer register.
Writes images/20_dashboard_cohorts.png, 21_dashboard_segments.png, 22_dashboard_calls.png, 23_dashboard_mobile.png.
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "images"


def main(page_path: Path) -> int:
    errors: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1360, "height": 900}, device_scale_factor=2)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        pg.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        pg.goto(page_path.resolve().as_uri())
        pg.wait_for_timeout(600)
        for cid in ["c1", "c3", "c4", "c5", "c7", "c8"]:
            if pg.locator(f"#{cid} svg").count() == 0:
                errors.append(f"figure #{cid} has no svg")
        if pg.locator("#c2 .panel").count() != 23:
            errors.append("small multiples: expected 23 panels")

        # pin a cohort from the index and check it lights up in every cohort figure
        pg.locator('#idx tr[data-c="2010-11"]').click()
        pg.mouse.move(5, 5)
        pg.wait_for_timeout(200)
        lit = pg.evaluate("""() => ({
            line1: document.querySelectorAll('#c1 path.cl.on').length,
            panel: document.querySelectorAll('#c2 .panel.on').length,
            heat: document.querySelectorAll('#c3 rect.on').length,
            line4: document.querySelectorAll('#c4 path.cl.on').length,
            readout: document.getElementById('r1').textContent})""")
        if not (lit["line1"] == 1 and lit["panel"] == 1 and lit["heat"] > 0 and lit["line4"] == 1):
            errors.append(f"cohort highlight incomplete: {lit}")
        print("pinned Nov 2010:", lit["readout"])
        pg.locator("#s1").screenshot(path=str(IMG / "20_dashboard_cohorts.png"))

        pg.locator('#segtbl tr[data-s="Loyal"]').click()
        pg.wait_for_timeout(150)
        title = pg.locator("#reg-title").text_content()
        n_rows = pg.locator("#reg tbody tr").count()
        if title != "Customer register: Loyal" or n_rows != 25:
            errors.append(f"segment click did not refill the register: {title!r}, {n_rows} rows")
        print("register after clicking Loyal:", title, f"({n_rows} rows shown)")
        pg.locator("#s2").screenshot(path=str(IMG / "21_dashboard_segments.png"))
        pg.locator("#s3").screenshot(path=str(IMG / "22_dashboard_calls.png"))

        mob = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        mob.on("pageerror", lambda e: errors.append(f"mobile pageerror: {e}"))
        mob.goto(page_path.resolve().as_uri())
        mob.wait_for_timeout(600)
        sw = mob.evaluate("document.documentElement.scrollWidth")
        if sw > 390:
            errors.append(f"sideways scroll at 390 px: scrollWidth {sw}")
        mob.screenshot(path=str(IMG / "23_dashboard_mobile.png"))
        print(f"mobile scrollWidth at 390 px: {sw}")
        b.close()
    for e in errors:
        print("ERROR", e, file=sys.stderr)
    print("screenshots:", "failed" if errors else "ok, no JavaScript errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dashboard" / "retention_lab_notebook.html"))
