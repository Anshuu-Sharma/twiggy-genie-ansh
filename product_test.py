"""Exercise discovery, checkout, account recovery and live order updates in a real browser."""

import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

URL = os.getenv("TEST_URL", "http://127.0.0.1:8765").rstrip("/")
if URL.startswith("https://"):
    expect.set_options(timeout=45000)
ASSETS = Path(__file__).parent
EVIDENCE = ASSETS / "artifacts"
AXE = ASSETS / "node_modules" / "axe-core" / "axe.min.js"


def accessibility(page, screen):
    page.add_script_tag(path=str(AXE))
    result = page.evaluate("""async () => {
      const report = await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}});
      return report.violations.map(v => [v.id,v.nodes.map(n => [n.target,n.failureSummary])]);
    }""")
    assert not result, (screen, result)
    if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
        overflow = page.evaluate(
            """() => [...document.querySelectorAll('body *')].filter(n => n.getBoundingClientRect().right > innerWidth+0.5).map(n=>[n.tagName,n.id,n.className]).slice(0,10)"""
        )
        page.screenshot(path=EVIDENCE / "overflow.png")
        raise AssertionError((screen, overflow))


def isolated_demos(browser):
    seen = set()
    for preset, city, diet in (
        ("veg", "Bengaluru", "veg"),
        ("egg", "Mumbai", "eggetarian"),
        ("veg", "Bengaluru", "veg"),
    ):
        context = browser.new_context()
        page = context.new_page()
        with page.expect_response(lambda r: r.url.endswith("/api/me")) as response:
            page.goto(URL + "/?demo=" + preset)
        state = response.value.json()
        assert (state["profile"]["city"], state["profile"]["diet"]) == (city, diet)
        assert not state["cart"]["items"] and not state["orders"]
        token = page.evaluate("sessionStorage.getItem('twiggy.token')")
        assert token and token not in seen
        seen.add(token)
        assert "demo=" not in page.url
        context.close()
    print("PASS distinct demo sessions with empty carts and preset diets")


def ready(page):
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    expect(page.locator("#nearby-list .kitchen-row").first).to_be_visible(timeout=60000)


def close_dialog(page):
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).not_to_be_visible()


def account_journey(page, email, password, create):
    page.locator("#account").click()
    page.get_by_role(
        "button",
        name="Create a named account" if create else "Sign in to an existing account",
    ).click()
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password", exact=False).fill(password)
    page.get_by_role(
        "button", name="Create account" if create else "Sign in", exact=True
    ).click()
    expect(page.locator("#modal")).not_to_be_visible(timeout=30000)
    expect(page.locator("#nearby-list .kitchen-row").first).to_be_visible(timeout=30000)


def desktop(browser):
    context = browser.new_context(
        viewport={"width": 1365, "height": 900}, reduced_motion="reduce"
    )
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(35000)
    email = "demo-" + uuid4().hex + "@twiggy.example"
    password = "Demo-" + uuid4().hex
    ready(page)
    accessibility(page, "welcome")
    account_journey(page, email, password, True)
    page.locator("#prefs").click()
    page.get_by_label("Your name").fill("Ansh's demo")
    page.get_by_label("peanut", exact=True).check()
    accessibility(page, "preferences")
    page.get_by_role("button", name="Save preferences").click()
    expect(page.locator("#profile-summary")).to_contain_text("peanut")
    page.locator("#nav-explore").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#explore h1")).to_have_text("Explore menus")
    search = page.get_by_role("searchbox")
    search.fill("not a catalog dish")
    page.get_by_role("button", name="Show results").click()
    expect(page.get_by_text("No matching kitchens")).to_be_visible()
    page.get_by_role("button", name="Clear filters").click()
    page.get_by_label("Cuisine", exact=True).select_option("South Indian")
    page.get_by_label("Kitchen rating").select_option("4")
    page.get_by_label("Dish price").select_option("299")
    page.get_by_label("Delivery", exact=True).select_option("45")
    page.get_by_label("Vegetarian only").check()
    page.route("**/api/restaurants?*", lambda route: route.abort(), times=1)
    page.get_by_role("button", name="Show results").click()
    expect(page.get_by_text("Menus unavailable")).to_be_visible()
    page.get_by_role("button", name="Try again").click()
    first = page.locator(".kitchens .kitchen-row").first
    expect(first).to_be_visible()
    accessibility(page, "filtered kitchens")
    page.screenshot(path=EVIDENCE / "filtered-kitchens.png")
    restaurant = first.locator("strong").inner_text()
    first.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#explore h1")).to_have_text(restaurant)
    cards = page.locator(".menu-dishes .dish-card")
    expect(cards.first).to_be_visible()
    for item in cards.all():
        assert item.locator(".diet-marker").inner_text() == "Veg"
        assert int(item.locator(".dish-bottom strong").inner_text().lstrip("₹")) < 300
        assert int(item.locator(".dish-meta span").first.inner_text().split()[0]) <= 45
        assert "peanut" not in item.locator(".declarations p").text_content().lower()
    accessibility(page, "restaurant menu")
    page.screenshot(path=EVIDENCE / "restaurant-menu.png")
    cards.first.get_by_role("button").click()
    review = page.locator(".review-ticket").last
    expect(review.locator(".confirm")).to_be_enabled()
    expect(review).to_contain_text(restaurant)
    page.locator(".tool-trace summary").last.click()
    expect(page.locator(".tool-trace").last).to_contain_text("add_to_cart")
    accessibility(page, "checkout review")
    page.locator("#orders").click()
    expect(page.get_by_text("No orders yet")).to_be_visible()
    close_dialog(page)
    page.locator("#share").click()
    invite = page.locator("#dialogContent small").inner_text()
    close_dialog(page)
    friends = browser.new_context(viewport={"width": 390, "height": 844})
    friend = friends.new_page()
    friend.goto(invite, wait_until="domcontentloaded")
    expect(friend.locator("#group-space .dish-card").first).to_be_visible(timeout=45000)
    accessibility(friend, "shared menu")
    friend.locator("#group-space .add-dish").first.click()
    expect(friend.locator("#bagCount")).to_have_text("2", timeout=35000)
    page.bring_to_front()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#bagCount")).to_have_text("2")
    expect(review.locator(".confirm")).to_be_disabled()
    review.get_by_role("button", name="Review current bag").click()
    confirm = page.get_by_role("button", name="Yes, place order", exact=True).last
    expect(confirm).to_be_enabled()
    confirm.click()
    order = page.locator("#thread [data-order]").last
    expect(order).to_be_visible()
    expect(order.locator("li")).to_have_count(5)
    expect(page.locator("#bagCount")).to_have_text("0")
    expect(page.locator("#usual")).to_be_visible()
    accessibility(page, "order timeline")
    friend.reload()
    expect(friend.get_by_text("This group link has expired")).to_be_visible(
        timeout=35000
    )
    friends.close()
    expect(order.locator("li.reached").nth(1)).to_be_visible(timeout=55000)
    assert order.locator('[aria-current="step"]').inner_text() in {
        "Accepted",
        "Preparing",
        "Out for delivery",
        "Delivered",
    }
    page.screenshot(path=EVIDENCE / "order-timeline.png")
    oid = order.get_attribute("data-order")
    page.locator("#account").click()
    page.get_by_role("button", name="Sign out", exact=True).click()
    expect(page.locator("#modal")).not_to_be_visible()
    page.locator("#orders").click()
    expect(page.get_by_text("No orders yet")).to_be_visible()
    close_dialog(page)
    account_journey(page, email, password, False)
    page.locator("#orders").click()
    expect(page.locator("#dialogContent [data-order]").first).to_have_attribute(
        "data-order", oid
    )
    accessibility(page, "order history")
    assert not errors, errors
    context.close()
    print(
        "PASS browser signup/login, all five catalog filters, request retry, keyboard selection, quote invalidation, shared checkout and pushed order tracking"
    )


def high_value(browser):
    context = browser.new_context()
    page = context.new_page()
    ready(page)
    response = page.evaluate("""async () => {
      const res = await fetch('/api/cart/items', {method:'POST', headers:{'Content-Type':'application/json', Authorization:'Bearer '+sessionStorage.getItem('twiggy.token')}, body:JSON.stringify({dish_id:'D0001',quantity:8})});
      return res.status;
    }""")
    assert response == 200
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#bagCount")).to_have_text("8", timeout=30000)
    page.get_by_role("button", name="Review order", exact=True).click()
    first = page.get_by_role("button", name="Yes, place order", exact=True)
    first.click()
    second = page.get_by_role("button", name="Yes, confirm ₹2,744", exact=True)
    expect(second).to_be_enabled(timeout=35000)
    expect(first).to_be_disabled()
    expect(page.locator("#thread [data-order]")).to_have_count(0)
    page.reload()
    expect(second).to_be_enabled(timeout=35000)
    expect(first).to_be_disabled()
    second.click()
    expect(page.locator("#thread [data-order]")).to_have_count(1, timeout=35000)
    print("PASS INR 2,744 cart requires separate approval after reload")
    context.close()


def responsive(browser):
    for width, height in [(320, 667), (390, 844), (768, 1024)]:
        context = browser.new_context(
            viewport={"width": width, "height": height},
            has_touch=True,
            reduced_motion="reduce",
        )
        page = context.new_page()
        ready(page)
        accessibility(page, str(width) + "px home")
        page.screenshot(path=EVIDENCE / f"product-home-{width}.png")
        page.locator("#nav-explore").click()
        page.locator(".kitchens .kitchen-row").first.click()
        page.locator(".menu-dishes .add-dish").first.click()
        expect(page.locator(".review-ticket .confirm")).to_be_enabled(timeout=35000)
        page.locator("#mobile-bag").click()
        expect(page.locator("#bag-panel")).to_be_focused()
        expect(page.locator("#bagCount")).to_have_text("1")
        accessibility(page, str(width) + "px bag")
        context.close()
        print(f"PASS {width}px browsing, cart shortcut, reflow and accessibility")


if __name__ == "__main__":
    EVIDENCE.mkdir(exist_ok=True)
    if not AXE.exists():
        raise SystemExit(
            "Install test dependencies with npm ci before running product_test.py"
        )
    with sync_playwright() as pw:
        chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        browser = pw.chromium.launch(
            executable_path=str(chrome) if chrome.exists() else None, headless=True
        )
        isolated_demos(browser)
        desktop(browser)
        high_value(browser)
        responsive(browser)
        browser.close()
