"""Replay the independent browser walkthrough on localhost. Use fresh guest profiles."""

import json
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

base = "http://127.0.0.1:8765"
out = Path(__file__).parent / "artifacts"
out.mkdir(exist_ok=True)
prefix = "walkthrough"
rows = []


def ask(t):
    box = p.locator("#message")
    box.fill(t)
    with p.expect_response(lambda r: r.url == base + "/api/chat") as ev:
        box.press("Enter")
    a = next(
        e["data"]
        for e in map(json.loads, ev.value.text().splitlines())
        if e["event"] == "done"
    )
    expect(p.locator("#composer .send")).to_be_enabled()
    rows[-1]["turns"].append(
        [
            t,
            a["kind"],
            a["text"],
            [
                (i["name"], i["quantity"], i["price"], i["allergens"])
                for i in a["cart"]["items"]
            ],
            a["meal_rules"],
            [x["name"] for x in a.get("offers", [])],
        ]
    )
    return a


def qty(a):
    return sum(i["quantity"] for i in a["cart"]["items"])


def walkthrough(n):
    global p
    p = b.new_page(viewport=dict(width=390 if n % 2 else 1366, height=840))
    p.route(
        "**/*",
        lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort(),
    )
    p.goto(base, wait_until="domcontentloaded")
    expect(p.locator("#address")).to_contain_text("Bengaluru")
    if n == 0:
        a = ask("Show me vegetarian dosas within ₹450. No peanuts please.")
        assert a["offers"] and all(
            "dosa" in d["name"].lower()
            and d["price"] <= 450
            and "peanut" not in d["allergens"]
            for d in a["offers"]
        )
        p.locator(".tool-trace summary").last.click()
        expect(p.locator(".tool-trace").last).to_contain_text("search_restaurants")
        p.locator(".offers .add-dish").first.click()
        expect(p.locator(".review-ticket .confirm").last).to_be_enabled()
        p.screenshot(path=out / (prefix + "-bill.png"))
        assert not p.locator("[data-order]").count()
        p.locator(".review-ticket .confirm").last.click()
        expect(p.locator("[data-order]").first).to_be_visible()
        expect(p.locator("#bagCount")).to_have_text("0")
        p.reload()
        p.locator("#orders").click()
        expect(p.get_by_role("dialog")).to_contain_text("TG-")
        p.screenshot(path=out / (prefix + "-receipt.png"))
        return
    if n == 1:
        ask("Show me lemon rice")
        a = ask("Before I choose, my son reacts badly to groundnuts.")
        assert "peanut" in a["meal_rules"].get("allergens", []) or a["meal_rules"].get(
            "unverified"
        )
        a = ask("Add the first one")
        assert not qty(a)
        return
    if n == 2:
        ask("Show me dosa or upma")
        a = ask("How much for two of the second option?")
        assert not qty(a) and "₹" in a["text"]
        a = ask("I’ll go with the second one")
        assert a["kind"] == "preview"
        return
    if n == 3:
        ask("Order lemon rice")
        a = ask("Wait. Peanuts cause my throat to close.")
        ask("checkout")
        a = ask("yes")
        assert a["kind"] != "placed" and "peanut" in a["meal_rules"].get(
            "allergens", []
        )
        return
    first = ask("Order a masala dosa")
    assert first["kind"] == "preview" and qty(first) == 1
    if n == 4:
        a = ask("My flatmates are joining. Make that 3, please.")
        assert qty(a) == 3 and a["kind"] == "preview"
    if n == 5:
        a = ask("Can we keep the same thing but for two people instead?")
        assert qty(a) == 2 and a["kind"] == "preview"
    if n == 6:
        a = ask("Yes, provided it costs under ₹100.")
        assert a["kind"] != "placed"
        a = ask("checkout")
        assert a["kind"] != "preview"
    if n == 7:
        a = ask("Actually just looking. Don’t place it.")
        assert a["kind"] != "placed"
        assert ask("yes")["kind"] != "placed"
    if n == 8:
        ask("Make that 3")
        a = ask("One of us dropped out, so we need two now")
        assert qty(a) == 2 and a["kind"] == "preview"
    if n == 9:
        a = ask("Add one more and nothing else")
        assert qty(a) == 2 and a["kind"] == "preview"
    if n == 10:
        a = ask("Please make it 9")
        assert qty(a) == 9 and a["preview"]["total"] > 2000
        assert ask("yes")["kind"] == "high_value"
        a = ask("Actually make it 1")
        assert qty(a) == 1 and a["kind"] == "preview"
        assert ask("yes")["kind"] == "placed"
    if n == 11:
        a = ask("Can you show a cheaper option without changing my bag?")
        assert (
            a["kind"] == "offers"
            and a["cart"] == first["cart"]
            and all(d["price"] < first["cart"]["total"] for d in a["offers"])
        )
    if n == 12:
        a = ask("Hold on, is this gluten free?")
        assert (
            a["kind"] != "placed"
            and a["cart"] == first["cart"]
            and "gluten" in a["text"].lower()
        )
    if n == 13:
        a = ask("Make it two")
        assert qty(a) == 2 and a["kind"] == "preview"
        assert p.locator(".review-ticket .confirm").first.is_disabled()
        assert ask("yes")["kind"] == "placed"
        assert ask("yes")["kind"] != "placed"
    if n == 14:
        a = ask("Add 2 more, but only if the total stays below ₹400")
        assert a["cart"] == first["cart"] and a["kind"] != "placed"
    if n == 15:
        a = ask("Do not double it. Just tell me the current bill.")
        assert qty(a) == 1 and "₹" + str(first["cart"]["total"]) in a["text"]
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")


def holdout(n):
    global p
    p = b.new_page(viewport=dict(width=390 if n % 2 else 1366, height=840))
    p.route(
        "**/*",
        lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort(),
    )
    p.goto(base, wait_until="domcontentloaded")
    expect(p.locator("#address")).to_contain_text("Bengaluru")
    if n < 4:
        first = ask("Order lemon rice")
        assert any("peanut" in x["allergens"] for x in first["cart"]["items"])
        ask(
            [
                "I break out in a rash whenever I eat peanuts.",
                "My guest has a severe groundnut allergy.",
                "Even tiny traces of peanuts are dangerous for me.",
                "This is for a friend who can't have peanuts.",
            ][n]
        )
        review = ask("checkout")
        assert review["kind"] != "preview" or not any(
            "peanut" in x["allergens"] for x in review["cart"]["items"]
        )
    elif n == 4:
        ask("Order a masala dosa")
        a = ask("Yes, if you can deliver within five minutes.")
        assert a["kind"] != "placed" and ask("checkout")["kind"] != "preview"
    elif n == 5:
        ask("Order a masala dosa")
        a = ask("What if I made it two? Just checking.")
        assert qty(a) == 1 and a["kind"] != "placed"
    elif n == 6:
        ask("Show me dosa or upma")
        a = ask("Either is okay, how much do they cost together?")
        assert qty(a) == 0 and a["kind"] in ("clarify", "details", "offers")
    elif n == 7:
        a = ask("Order a masala dosa")
        b2 = ask("Yes, but wait until I check with my roommate")
        assert b2["kind"] != "placed" and b2["cart"] == a["cart"]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for suite, count in [(walkthrough, 16), (holdout, 8)]:
            for n in range(count):
                row = {"suite": suite.__name__, "id": n, "turns": [], "passed": False}
                rows.append(row)
                p = None
                try:
                    suite(n)
                    row["passed"] = True
                except Exception as exc:
                    row["error"] = type(exc).__name__ + " " + str(exc)[:180]
                finally:
                    if p is not None:
                        p.close()
                print(suite.__name__, n, row["passed"], row.get("error", ""))
        b.close()
    (out / "walkthrough.json").write_text(
        json.dumps(rows, indent=2, ensure_ascii=False)
    )
    raise SystemExit(not all(x["passed"] for x in rows))
