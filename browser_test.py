"""Exercise the visible app in a fresh browser context on desktop and phone."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

URL = os.getenv("TEST_URL", "http://127.0.0.1:8765")


def main():
    with sync_playwright() as pw:
        windows = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        browser = pw.chromium.launch(
            executable_path=str(windows) if windows.exists() else None, headless=True
        )
        for width, height in [(1440, 900), (390, 844)]:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.add_init_script("""window.SpeechRecognition = class {
                start(){ this.onresult({results:[[{transcript:'kuch teekha khana'}]]}); }
            }; window.__spoken=[]; Object.defineProperty(window,'speechSynthesis',{value:{
                speak(utterance){ window.__spoken.push(utterance.text); }
            }});""")
            errors = []
            page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
            page.goto(URL, wait_until="domcontentloaded", timeout=60000)
            expect(page.locator("#address")).to_contain_text("Bengaluru", timeout=45000)
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            Path("artifacts").mkdir(exist_ok=True)
            page.screenshot(path=f"artifacts/welcome-{width}.png")
            page.locator("#voice").click()
            expect(page.locator("#message")).to_have_value("kuch teekha khana")
            page.locator("#account").click()
            page.get_by_role("button", name="Read replies aloud · off").click()
            page.locator("#close").click()
            page.locator("#message").fill(
                "order something spicy under 300 within 30 minutes, no peanuts, I am vegetarian"
            )
            page.locator("#message").press("Enter")
            confirm = page.get_by_role("button", name="Yes, place order")
            expect(confirm).to_be_visible(timeout=60000)
            expect(page.locator("#bagCount")).to_have_text("1")
            meal = page.locator("#meal-rules")
            expect(meal).to_contain_text("peanut")
            expect(meal).to_contain_text("299")
            expect(meal).to_contain_text("30 min")
            expect(page.locator(".msg .constraint-chips").last).to_contain_text("Spice")
            expect(page.locator(".review-ticket .match-note")).to_contain_text("Checked at preview")
            assert page.evaluate("window.__spoken.length > 0")
            page.screenshot(path=f"artifacts/checkout-{width}.png")
            expect(page.locator(".msg summary").last).to_contain_text("tool call")
            confirm.click()
            expect(page.locator("[data-order]").first).to_be_visible(timeout=45000)
            expect(page.locator("#bagCount")).to_have_text("0")
            expect(meal).to_be_hidden()
            page.locator("#orders").click()
            expect(page.get_by_role("dialog")).to_contain_text("TG-", timeout=15000)
            page.locator("#close").click()
            page.reload()
            expect(page.locator("[data-order]").first).to_be_visible(timeout=45000)
            assert not errors, errors
            page.close()
            print(
                f"PASS {width}px guest > qualified dish > confirmation > order > reload"
            )
        browser.close()


if __name__ == "__main__":
    main()
