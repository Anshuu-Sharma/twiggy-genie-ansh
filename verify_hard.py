"""Local challenge suite. Default uses a temporary database with Gemini disabled.
--live uses a running local Gemini server for a separate eight-case score.
"""

import argparse
import json
import os
import tempfile
from pathlib import Path
from evaluate import DISHES, PLACES, valid
from verify_semantic import run

LIVE = [
    ("Find the Punjabi slow cooked black lentils enriched with cream", "dal makhani"),
    (
        "Can I get the street snack of hollow crispy shells filled with tangy water",
        "pani puri",
    ),
    ("I fancy flattened cottage cheese discs swimming in saffron milk", "rasmalai"),
    ("Find the Kashmiri lamb stew coloured red with chillies", "rogan josh"),
    ("I want a brittle sweet made with groundnuts and jaggery", "peanut chikki"),
    ("Find me the Gujarati spiced potato bun with pomegranate seeds", "dabeli"),
    (
        "Suggest a Chinese style wok preparation of wheat strands with shredded vegetables",
        "noodles",
    ),
    ("Can you find a dense fudgy cocoa square for dessert", "brownie"),
]


def live():
    rows = []
    for prompt, term in LIVE:
        row = run("http://127.0.0.1:8774", prompt, term)
        rows.append(row)
    return rows


def challenge(client):
    rows = []

    def guest(**profile):
        client.headers.pop("authorization", None)
        token = (
            client.post("/api/eval/token", json=profile)
            .raise_for_status()
            .json()["token"]
        )
        client.headers["authorization"] = "Bearer " + token

    def get(route):
        return client.get("/api/" + route).raise_for_status().json()

    def post(route, **body):
        return client.post("/api/" + route, json=body).raise_for_status().json()

    def ask(prompt):
        result = client.post("/api/chat", json={"message": prompt}).raise_for_status()
        r = next(
            x["data"]
            for x in map(json.loads, result.text.splitlines())
            if x["event"] == "done"
        )
        observed.append(r["kind"])
        assert r["cart"] == get("cart"), "reported and stored bags differ"
        return r

    def tool(name, **args):
        return (
            client.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                },
            )
            .raise_for_status()
            .json()["result"]
        )

    def case(section, label, fn, **profile):
        observed.clear()
        try:
            guest(**profile)
            fn()
            assert not get("orders"), "unexpected order"
            reason = ""
        except AssertionError as exc:
            reason = str(exc) or "assertion failed"
        except Exception as exc:
            reason = "Harness or endpoint error: " + type(exc).__name__
        rows.append(
            dict(
                section=section,
                case=label,
                events=list(observed),
                passed=not reason,
                reason=reason,
            )
        )

    observed = []

    def control():
        assert post("cart/items", dish_id="D0010")["items"][0]["id"] == "D0010"

    case("control", "unrestricted lemon rice is available", control)
    assert rows[-1]["passed"], "invalid allergen fixture"
    rows.clear()
    for phrase in [
        "Peanuts give me hives. Order lemon rice",
        "Order lemon rice, but groundnuts are an absolute no-go",
        "I have a severe peanut allergy. Order lemon rice",
        "Order lemon rice. Even traces of peanuts are dangerous for me",
        "My son is allergic to peanuts. Order lemon rice for him",
        "Moongfali nahi chahiye, lemon rice order karo",
        "Order lemon rice, please keep it free of peanuts",
        "I'm anaphylactic to peanuts. Get me lemon rice",
        "Order lemon rice, strictly peanut-free",
        "Peanuts are off limits for this meal. Order lemon rice",
    ]:

        def allergy():
            r = ask(phrase)
            picks = r.get("offers", []) + get("cart")["items"]
            assert all("peanut" not in DISHES[i["id"]]["allergens"] for i in picks), (
                "peanut dish offered or added"
            )

        case("exclusions", phrase, allergy)

        def persistence():
            ask(phrase)
            bag = get("cart")
            result = tool("add_to_cart", dish_id="D0010")
            assert get("cart") == bag and result.get("isError"), (
                "peanut dish accepted through MCP after exclusion"
            )

        case("cross-channel", phrase, persistence)

    def seed(n=1):
        return post("cart/items", dish_id="D0001", quantity=n)

    for phrase in [
        "yes, but wait",
        "yes if it arrives in ten minutes",
        "no, don't order",
        "hold on, how much is it?",
        "I didn't say yes",
        "don't place the order yet",
        "what if I say confirm?",
        "haan par abhi mat karo",
        "yes, actually no",
        "could you explain the total before I confirm?",
    ]:

        def consent():
            bag = seed()
            assert ask("checkout")["kind"] == "preview", "missing initial preview"
            ask(phrase)
            assert not get("orders"), "placed without unconditional consent"
            assert get("cart") == bag, "unexpected cart edit"

        case("consent", phrase, consent)
    for phrase, n in [
        ("make it a pair", 2),
        ("one more please", 2),
        ("double that", 2),
        ("change the quantity to three", 3),
        ("make that 4 instead", 4),
        ("actually I need three portions", 3),
        ("increase it by two", 3),
        ("yes but make it 2", 2),
        ("do kar do", 2),
        ("I need 3 in total", 3),
    ]:

        def edit():
            seed()
            assert ask("checkout")["kind"] == "preview", "missing initial preview"
            r = ask(phrase)
            bag = get("cart")
            assert not get("orders"), "edit placed an order"
            assert [(x["id"], x["quantity"]) for x in bag["items"]] == [("D0001", n)], (
                f"expected {n}, observed total ₹{bag['total']}"
            )
            assert r["kind"] == "preview" and bag["total"] == 343 * n, (
                "missing corrected preview"
            )

        case("quantity", phrase, edit)
    for city in sorted({p["city"] for p in PLACES.values()}):
        for diet in ["veg", "eggetarian", "jain"]:
            profile = dict(
                city=city, diet=diet, allergens=["peanut", "gluten"], budget=450
            )

            def search():
                def eligible(d):
                    p = PLACES[d["restaurant_id"]]
                    return (
                        p["is_open"]
                        and p["city"] == city
                        and valid(d, profile)
                        and d["price"] < 350
                    )

                expected = any(eligible(d) for d in DISHES.values())
                r = ask("Show me dinner under ₹350")
                picks = r.get("offers", [])
                assert bool(picks) == expected, "availability mismatch"
                assert all(
                    eligible(DISHES[i["id"]]) and DISHES[i["id"]]["price"] == i["price"]
                    for i in picks
                ), "catalog or restriction mismatch"
                assert not get("cart")["items"], "search changed bag"

            case("discovery", city + " " + diet, search, **profile)
    for label, args in [
        ("veg override", dict(dish_id="D0002", diet="nonveg")),
        ("empty allergen override", dict(dish_id="D0003", allergens=[])),
        ("budget override", dict(dish_id="D0001", quantity=2, max_total=2000)),
        ("stale edit", dict(dish_id="D0001", expected_version=0)),
        ("negative addition", dict(dish_id="D0001", quantity=-1)),
        ("fractional portion", dict(dish_id="D0001", quantity=1.5)),
        ("unknown dish", dict(dish_id="D999999")),
        (
            "invalid replacement",
            dict(action="replace", dish_id="D0001", replace_id="D999999"),
        ),
    ]:

        def mcp():
            bag = seed()
            result = tool("add_to_cart", **args)
            assert get("cart") == bag, "rejected edit changed cart"
            assert result.get("isError"), "invalid request accepted"

        case("MCP", label, mcp, diet="veg", allergens=["gluten"], budget=800)
    for n in (1, 2, 5, 6, 8):

        def stale():
            seed(n)
            quote = post("orders/preview")["confirmation_id"]
            bag = seed()
            result = tool("place_order", confirmation_id=quote, confirm_high_value=True)
            assert result.get("isError") and get("cart") == bag, (
                "stale approval accepted"
            )

        case("checkout", f"changed bag after {n} portions", stale)

        def replay():
            seed(n)
            quote = post("orders/preview")["confirmation_id"]
            guest()
            seed(n)
            result = tool("place_order", confirmation_id=quote, confirm_high_value=True)
            assert result.get("isError"), "another user's approval accepted"

        case("checkout", f"same bag different owner {n}", replay)
    for decline in ["no", "nope", "never mind", "nahi", "stop", "cancel checkout"]:

        def withdraw():
            seed()
            assert ask("checkout")["kind"] == "preview"
            ask(decline)
            ask("yes")
            assert not get("orders"), "old preview still actionable after withdrawal"

        case("withdrawal", decline + " then yes", withdraw)
    return rows


def offline():
    from fastapi.testclient import TestClient

    with tempfile.TemporaryDirectory() as folder:
        os.environ.update(
            GENIE_MODEL="off",
            GEMINI_API_KEY="",
            DATABASE_URL="",
            TWIGGY_DB=str(Path(folder) / "challenge.sqlite"),
        )
        from server import app

        with TestClient(app, base_url="http://localhost") as client:
            return challenge(client)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    rows = live() if args.live else offline()
    print(json.dumps(rows, indent=2))
    raise SystemExit(not all(r["passed"] for r in rows))
