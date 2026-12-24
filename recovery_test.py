"""Mobile preference editing and failed confirmation recovery against a local test server."""

from playwright.sync_api import expect, sync_playwright


def main():
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        p = b.new_page(viewport={"width": 390, "height": 844})
        p.goto("http://127.0.0.1:8765")
        expect(p.locator("#address")).to_contain_text("Bengaluru")

        def ask(text):
            p.locator("#message").fill(text)
            p.locator("#message").press("Enter")

        ask("Show me dosa or upma without peanuts under 400")
        expect(p.locator(".offers .card").first).to_be_visible()
        expect(p.locator(".offers .match-note").first).to_contain_text("allergens")
        p.get_by_role("button", name="Edit request", exact=True).last.click()
        p.get_by_label("Dish or cuisine (optional)").fill("dosa")
        p.get_by_label("Meal budget in ₹").fill("300")
        p.get_by_label("Spice preference").select_option("Mild")
        p.get_by_role("button", name="Update suggestions").click()
        expect(p.locator(".offers")).to_have_count(2)
        expect(p.locator(".msg .constraint-chips").last).to_contain_text("300")
        expect(p.locator(".msg .constraint-chips").last).to_contain_text("peanut")
        p.locator(".offers").last.locator(".add-dish").first.click()
        confirm = p.get_by_role("button", name="Yes, place order", exact=True).last
        expect(confirm).to_be_enabled()
        attempts = []

        def interrupt(route):
            attempts.append(1)
            route.abort()

        p.route("**/api/chat", interrupt)
        confirm.click()
        expect(p.locator(".msg").last).to_contain_text("Check Orders")
        p.get_by_role("button", name="Check orders", exact=True).click()
        expect(p.get_by_text("No orders yet")).to_be_visible()
        assert len(attempts) == 1
        print(
            "PASS mobile meal editing, restriction retention, explanation, interrupted checkout, no automatic replay"
        )
        b.close()


if __name__ == "__main__":
    main()
