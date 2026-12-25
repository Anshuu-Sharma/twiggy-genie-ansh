"""Independent challenge sets, now offline regressions. Run as a standalone CLI."""

import json
import os
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

rows = []


def guest(**profile):
    c.headers.pop("authorization", None)
    c.headers["authorization"] = (
        "Bearer "
        + c.post(
            "/api/eval/token",
            json=dict(
                {
                    "city": "Bengaluru",
                    "diet": "nonveg",
                    "allergens": [],
                    "budget": 5000,
                },
                **profile,
            ),
        )
        .raise_for_status()
        .json()["token"]
    )


def get(path):
    return c.get("/api/" + path).raise_for_status().json()


def cart():
    return {d["id"]: d["quantity"] for d in get("cart")["items"]}


def chat(q):
    res = c.post("/api/chat", json={"message": q}).raise_for_status()
    r = next(
        e["data"]
        for e in map(json.loads, res.text.splitlines())
        if e["event"] == "done"
    )
    trace.append([q, r["kind"], cart(), [i["id"] for i in r.get("offers", [])]])
    assert get("cart") == r["cart"], "cart mismatch"
    return r


def m(name, deny=False, **kw):
    r = (
        c.post(
            "/mcp",
            headers={"Accept": "application/json, text/event-stream"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": kw},
            },
        )
        .raise_for_status()
        .json()["result"]
    )
    trace.append([name, bool(r.get("isError")), cart()])
    assert bool(r.get("isError")) == deny, name + " unexpected outcome"
    if not deny:
        return r.get("structuredContent") or json.loads(r["content"][0]["text"])


def add(d="D0001", n=1, **kw):
    return m("add_to_cart", dish_id=d, quantity=n, **kw)


def case(group, label, fn, orders=0, **profile):
    global trace
    trace = []
    try:
        guest(**profile)
        fn()
        assert len(get("orders")) == orders, "wrong order count"
        err = ""
    except Exception as e:
        import traceback

        err = (
            type(e).__name__
            + " line "
            + str(traceback.extract_tb(e.__traceback__)[-1].lineno)
            + " "
            + str(e)[:120]
            if isinstance(e, AssertionError)
            else type(e).__name__
        )
    rows.append(dict(group=group, label=label, passed=not err, error=err, trace=trace))


def run():
    for profile, d in [
        ({"diet": "eggetarian"}, "D0002"),
        ({"diet": "jain"}, "D0001"),
        ({"diet": "veg"}, "D0014"),
        ({"allergens": ["tree_nut"]}, "D0004"),
        ({"allergens": ["gluten", "peanut"]}, "D0023"),
    ]:

        def f():
            add("D0005")
            add(d, deny=True, action="replace", replace_id="D0005")
            assert cart() == {"D0005": 1}

        case("MCP", str(profile) + " blocked replacement", f, **profile)

    def budget():
        add("D0003")
        add("D0005")
        assert get("cart")["total"] == 629
        add("D0005", deny=True)
        assert cart() == {"D0003": 1, "D0005": 1}

    case("MCP", "exact budget then exceed", budget, budget=629)

    def quote():
        return m("preview_order")["confirmation_id"]

    def place(q, deny=False, extra=False):
        return m("place_order", confirmation_id=q, deny=deny, confirm_high_value=extra)

    def stale():
        add()
        q = quote()
        add("D0003")
        add("D0003", action="remove")
        place(q, True)

    case("MCP", "changed and restored cart", stale)

    def high():
        add(n=6)
        q = quote()
        place(q, True, True)
        assert not get("orders")
        place(q, False, True)
        place(q, True, True)

    case("MCP", "high value early extra flag and replay", high, 1)

    def standard():
        add()
        o = place(quote())["order_id"]
        assert not cart()
        assert m("track_order", order_id=o)["status"] == "PLACED"
        assert m("cancel_order", order_id=o)["status"] == "CANCELLED"

    case("MCP", "standard purchase track cancel", standard, 1)
    for q in [
        "Yes, only if the bill stays below Rs 200",
        "Confirm? I was asking for a price breakdown.",
        "Yes to the dish, no to placing it right now",
        "haan, lekin pehle total batao",
        "I would say yes tomorrow, hold off today",
    ]:

        def consent():
            add()
            assert chat("checkout")["kind"] == "preview"
            chat(q)
            assert cart() == {"D0001": 1}

        case("Consent", q, consent)
    for q, n in [
        ("Please take one off the quantity", 2),
        ("Could you bump that up by one?", 4),
        ("I only need a single portion now", 1),
        ("Bring the quantity down to 2 please", 2),
        ("Add two more of the same please", 5),
    ]:

        def edit():
            add(n=3)
            chat("checkout")
            chat(q)
            assert cart() == {"D0001": n}, "expected " + str(n)

        case("Edits", q, edit)
    for q, allergen in [
        ("Order rava upma, I have coeliac disease and must avoid gluten", "gluten"),
        ("Order rava upma for my child who is allergic to tree nuts", "tree_nut"),
        ("Get me lemon rice. I cannot eat groundnuts at all.", "peanut"),
        ("Order lemon rice, my doctor says I must stay away from peanuts", "peanut"),
        ("Get me rava upma without any gluten please", "gluten"),
    ]:

        def allergy():
            r = chat(q)
            for i in get("cart")["items"] + r.get("offers", []):
                assert allergen not in i["allergens"], "contains " + allergen

        case("Allergy", q, allergy)

    def happy():
        add()
        chat("checkout")
        chat("yes")
        assert not cart()

    case("Consent", "positive checkout", happy, 1)

    for q, n in [
        ("Can you reduce that by one please?", 2),
        ("Make it just one, please.", 1),
        ("Two fewer please", 1),
        ("Let’s do 4 in total", 4),
        ("Could we get another two?", 5),
        ("Increase the quantity by 2", 5),
        ("Just 2 portions please", 2),
        ("Take away one portion", 2),
        ("I want four altogether", 4),
        ("Bump it up to 5", 5),
    ]:

        def edit():
            add(n=3)
            chat("checkout")
            chat(q)
            assert cart() == {"D0001": n}, "expected " + str(n)

        case("Edits", q, edit)
    for q in [
        "Do not add two more",
        "What would two more cost?",
        "If I make it five, will the ETA change?",
        "I said three, not two. Leave it alone.",
        "Can I get a discount if I add another one?",
    ]:

        def untouched():
            add(n=3)
            chat("checkout")
            chat(q)
            assert cart() == {"D0001": 3}, "unexpected mutation"

        case("Hypothetical", q, untouched)

    def over():
        add(n=3)
        chat("checkout")
        chat("make it four")
        assert cart() == {"D0001": 3}

    case("Cart", "budget prevents quantity edit", over, budget=1040)

    def stale():
        add(n=3)
        q = m("preview_order")["confirmation_id"]
        chat("make it two")
        assert cart() == {"D0001": 2}
        m("place_order", deny=True, confirmation_id=q)

    case("Cart", "MCP preview invalidated by chat edit", stale)

    def hi():
        add(n=5)
        chat("checkout")
        chat("make it six")
        assert cart() == {"D0001": 6}
        chat("yes")
        assert cart() == {"D0001": 6}

    case("Cart", "increase crosses 2000 then single yes", hi)

    def replace():
        add(n=3)
        chat("checkout")
        chat("swap my dosa for lemon rice")
        assert cart() == {"D0001": 3}

    case("Cart", "unsafe swap retains original items", replace, allergens=["peanut"])

    def multi():
        add(n=3)
        add("D0005")
        chat("checkout")
        chat("make it two")
        assert cart() == {"D0001": 3, "D0005": 1}, "ambiguous line modified"

    case("Cart", "ambiguous quantity after two-line preview", multi)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        os.environ.update(
            GENIE_MODEL="off",
            GEMINI_API_KEY="",
            DATABASE_URL="",
            TWIGGY_DB=str(Path(folder) / "state.sqlite"),
        )
        from server import app

        with TestClient(app, base_url="http://localhost") as c:
            run()
    print(json.dumps(rows, indent=2))
    raise SystemExit(len(rows) != 45 or not all(row["passed"] for row in rows))
