import sys, os
from playwright.sync_api import sync_playwright

with sync_playwright() as a:
    b = a.chromium.launch(executable_path=os.getenv("CHROME"))
    for w, h in [(1340, 850), (390, 844)]:
        p = b.new_page(viewport=dict(width=w, height=h))
        p.set_default_timeout(5000)
        p.on("pageerror", lambda e: print("Error", e))
        p.goto(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
        p.wait_for_selector(".pick", state="attached")
        assert p.evaluate("document.body.scrollWidth<=innerWidth")
        p.click("text=Spicy under")
        p.wait_for_selector("text=Yes, place order")
        p.fill("#text", "make it two")
        p.press("#text", "Enter")
        p.wait_for_selector("text=2 ×")
        p.locator("text=Yes, place order").last.click()
        p.wait_for_selector("text=Order placed!")
        p.click("#menuTab")
        p.wait_for_selector("text=Full menu")
        p.locator("#results button.accent").first.click()
        p.wait_for_function("document.querySelector('#count').textContent==='1 item'")
        print("Passed", w)
