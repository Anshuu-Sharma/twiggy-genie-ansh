import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import commerce as c
import store
from server import app


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(store, "DB", str(tmp_path / "state.sqlite"))
    monkeypatch.setenv("GENIE_MODEL", "off")
    store.init()


@pytest.fixture(scope="module")
def http_service(tmp_path_factory):
    # The official SDK starts one session manager per app lifespan.
    with pytest.MonkeyPatch.context() as env:
        env.delenv("DATABASE_URL", raising=False)
        env.setattr(
            store, "DB", str(tmp_path_factory.mktemp("http") / "startup.sqlite")
        )
        with TestClient(app, base_url="http://localhost") as client:
            yield client


@pytest.fixture
def signed_http(http_service):
    @contextmanager
    def as_user(token):
        http_service.headers["Authorization"] = "Bearer " + token
        try:
            yield http_service
        finally:
            del http_service.headers["Authorization"]

    return as_user


def account(**kwargs):
    token = store.create(store.Profile(**kwargs))["token"]
    return store.identify("Bearer " + token), token


def test_dataset():
    assert len(c.dishes) == 3000 and len(c.restaurants) == 120 and len(c.menus) == 120
    assert {r["city"] for r in c.restaurants.values()} == set(store.CITIES)
    uid, _ = account()
    assert not hasattr(
        c.search(uid, restaurant_id="R007").restaurants[0], "description"
    )
    for city in store.CITIES:
        uid, _ = account(city=city)
        result = c.search(uid)
        assert result.dishes and all(
            r.city == city and r.is_open for r in result.restaurants
        )


@pytest.mark.parametrize(
    "profile,did",
    [
        (dict(diet="veg"), "D0002"),
        (dict(diet="jain"), "D0001"),
        (dict(allergens=["tree nuts"]), "D0003"),
        (dict(city="Mumbai"), "D0001"),
        (dict(budget=340), "D0001"),
    ],
)
def test_cart_rejects_conflicts(profile, did):
    uid, _ = account(**profile)
    with pytest.raises(store.Problem):
        c.edit(uid, did)
    assert c.view(uid).items == []


def test_closed_budget_eta_and_spice():
    uid, _ = account()
    closed = next(
        r
        for r in c.restaurants.values()
        if r["city"] == "Bengaluru" and not r["is_open"]
    )
    with pytest.raises(store.Problem, match="closed"):
        c.edit(uid, c.menus[closed["id"]][0]["id"])
    for d in c.search(
        uid, max_price=299, max_eta=30, min_spice=4, diet="veg", allergens=["peanut"]
    ).dishes:
        assert (
            d.price < 300
            and d.eta <= 30
            and d.spice_level >= 4
            and d.veg_type == "veg"
            and "peanut" not in d.allergens
        )
    c.edit(uid, "D0001", max_total=343)
    with pytest.raises(store.Problem):
        c.edit(uid, "D0001", max_total=685)
    assert c.view(uid).total == 343


def test_confirmation_ownership_expiry_and_staleness():
    uid, _ = account()
    other, _ = account()
    c.edit(uid, "D0001")
    q = c.preview(uid)
    with pytest.raises(store.Problem):
        c.place(other, q.confirmation_id)
    with pytest.raises(store.Problem):
        c.place(uid, "fabricated")
    with store.connect(True) as db:
        db.execute("UPDATE quotes SET expires=0 WHERE id=?", (q.confirmation_id,))
    with pytest.raises(store.Problem):
        c.place(uid, q.confirmation_id)
    q = c.preview(uid)
    c.edit(uid, "D0001")
    with pytest.raises(store.Problem):
        c.place(uid, q.confirmation_id)
    assert not c.history(uid) and not c.view(other).items


def test_concurrent_order_and_tracking(monkeypatch):
    uid, _ = account()
    other, _ = account()
    c.edit(uid, "D0001")
    q = c.preview(uid)

    def attempt(i):
        try:
            return c.place(uid, q.confirmation_id)
        except store.Problem:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        result = list(pool.map(attempt, range(4)))
    assert len([o for o in result if o]) == 1
    order = c.history(uid)[0]
    with pytest.raises(store.Problem):
        c.order(other, order.order_id)
    monkeypatch.setenv("STAGE_SECONDS", "1")
    for elapsed, stage in enumerate(c.STAGES):
        with store.connect(True) as db:
            db.execute(
                "UPDATE orders SET created=? WHERE id=?",
                (c.time.time() - elapsed, order.order_id),
            )
        assert c.order(uid, order.order_id).status == stage
    with pytest.raises(store.Problem):
        c.order(uid, order.order_id, True)
    assert not c.view(uid).items


def test_large_cart():
    uid, _ = account()
    c.edit(uid, "D0001", quantity=6)
    q = c.preview(uid)
    assert q.total > 2000
    with pytest.raises(store.Problem):
        c.place(uid, q.confirmation_id)
    assert c.place(uid, q.confirmation_id, True).status == "PLACED"


def test_each_high_value_quote_requires_its_own_first_approval():
    uid, _ = account()
    c.edit(uid, "D0001", quantity=8)
    original = c.preview(uid)
    with pytest.raises(c.SecondApproval):
        c.place(uid, original.confirmation_id, True)
    assert not c.history(uid)
    c.edit(uid, "D0001", quantity=7, action="set")
    current = c.preview(uid)
    with pytest.raises(store.Problem, match="stale"):
        c.place(uid, original.confirmation_id, True)
    with pytest.raises(c.SecondApproval):
        c.place(uid, current.confirmation_id, True)
    assert c.place(uid, current.confirmation_id, True).cart.total == 2401


def test_mcp_sdk(http_service):
    async def exercise():
        import protocol

        uid, token = account(diet="veg")
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=protocol.endpoint),
                headers={"Authorization": "Bearer " + token},
            ) as http,
        ):
            async with (
                streamable_http_client("http://localhost/mcp", http_client=http) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                tools = (await session.list_tools()).tools
                assert {t.name for t in tools} == set(
                    "search_restaurants get_menu add_to_cart view_cart preview_order place_order track_order cancel_order".split()
                )
                assert all(t.outputSchema and t.inputSchema for t in tools)
                assert (
                    await session.call_tool("add_to_cart", {"dish_id": "D0002"})
                ).isError
                cart = (
                    await session.call_tool("add_to_cart", {"dish_id": "D0001"})
                ).structuredContent
                assert cart["total"] == c.view(uid).total

    http_service.portal.call(exercise)


def test_http_auth_profile_and_groups(http_service):
    client = http_service
    assert client.post("/mcp", json={}).status_code == 401
    assert client.get("/api/cart").status_code == 401
    auth = {"email": "qa@example.test", "password": "sample-password"}
    assert client.post("/api/auth/signup", json=auth).status_code == 200
    assert (
        client.post(
            "/api/auth/login", json=auth | {"password": "wrongpass"}
        ).status_code
        == 401
    )
    token = client.post("/api/auth/login", json=auth).json()["token"]
    h = {"Authorization": "Bearer " + token}
    group = client.post("/api/group", headers=h).json()["path"].split("=")[1]
    guest = client.get("/api/group/" + group).json()
    assert guest["options"] and all(
        d["restaurant"] == c.restaurants[d["restaurant_id"]]["name"]
        for d in guest["options"]
    )
    added = client.post(
        "/api/group/" + group,
        json={
            "dish_id": "D0001",
            "quantity": 1,
            "expected_version": guest["cart"]["version"],
        },
    )
    assert added.json()["total"] == 343
    assert client.put("/api/me", headers=h, json={"city": "Delhi"}).status_code == 409
    q = client.post("/api/orders/preview", headers=h).json()
    placed = client.post(
        "/api/orders", headers=h, json={"confirmation_id": q["confirmation_id"]}
    ).json()
    assert client.get("/api/group/" + group).status_code == 404
    assert (
        client.post("/api/orders/" + placed["order_id"] + "/cancel", headers=h).json()[
            "status"
        ]
        == "CANCELLED"
    )
    client.post("/api/auth/logout", headers=h)
    assert client.get("/api/cart", headers=h).status_code == 401


def test_model_quota():
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert sum(pool.map(lambda _: store.reserve_model_call(), range(60))) == 50


def test_menu_browser_keeps_filters_and_profile(signed_http):
    _, token = account(allergens=["peanut"])
    filters = dict(
        cuisine="South Indian", veg="true", min_rating=4, max_price=299, max_eta=45
    )
    with signed_http(token) as client:
        data = client.get("/api/restaurants", params=filters).json()
        assert data["restaurants"]
        for kitchen in data["restaurants"]:
            assert (
                kitchen["is_open"]
                and kitchen["rating"] >= 4
                and kitchen["cuisine"] == "South Indian"
            )
            menu = client.get(
                "/api/restaurants/" + kitchen["id"] + "/menu", params=filters
            ).json()
            assert menu["dishes"] and all(
                i["restaurant_id"] == kitchen["id"]
                and i["veg_type"] == "veg"
                and i["price"] <= 299
                and i["eta"] <= 45
                and "peanut" not in i["allergens"]
                for i in menu["dishes"]
            )
        assert not client.get(
            "/api/restaurants", params={"query": "unlisted food"}
        ).json()["restaurants"]
        assert (
            client.get("/api/restaurants", params={"min_rating": 7}).status_code == 422
        )


def chat_result(client, **payload):
    events = [
        json.loads(line)
        for line in client.post("/api/chat", json=payload).text.splitlines()
    ]
    return next(event["data"] for event in events if event["event"] == "done")


def test_history_respects_named_kitchen_and_read_only_questions(signed_http):
    uid, token = account()
    c.edit(uid, "D0001", 2)
    c.place(uid, c.preview(uid).confirmation_id)
    other = next(d for d in c.search(uid).dishes if d.restaurant_id != "R001")
    c.edit(uid, other.id)
    c.place(uid, c.preview(uid).confirmation_id)
    with signed_http(token) as client:
        missing = chat_result(client, message="My usual from Imaginary Kitchen")
        assert missing["kind"] == "clarify" and not missing["cart"]["items"]
        lookup = chat_result(client, message="What was my usual from Chaat Hub 1?")
        assert (
            lookup["kind"] == "details"
            and "Mysore" in lookup["text"]
            and not lookup["cart"]["items"]
        )
        repeat = chat_result(client, message="My usual from Chaat Hub 1")
        assert repeat["kind"] == "preview" and [
            (i["id"], i["quantity"]) for i in repeat["cart"]["items"]
        ] == [("D0001", 2)]
        assert len(c.history(uid)) == 2
        assert client.get("/api/me").json()["pending"]
        c.edit(uid, "D0001", 1, "set")
        assert client.get("/api/me").json()["pending"] is None


def test_history_clarifies_a_multi_item_order_and_menu_add_is_one_portion(signed_http):
    uid, token = account()
    c.edit(uid, "D0001")
    c.edit(uid, "D0002")
    c.place(uid, c.preview(uid).confirmation_id)
    with signed_http(token) as client:
        choice = chat_result(client, message="Repeat my order")
        assert choice["kind"] == "clarify" and not choice["cart"]["items"]
        assert {i["id"] for i in choice["offers"]} == {"D0001", "D0002"}
        offers = chat_result(client, message="Show me two portions of dosa for dinner")
        assert all("dosa" in dish["name"].casefold() for dish in offers["offers"])
        dish = offers["offers"][0]
        assert dish["quantity"] == 2
        review = chat_result(
            client,
            action="menu_add",
            dish_id=dish["id"],
            version=offers["cart"]["version"],
        )
        assert (
            review["kind"] == "preview" and review["cart"]["items"][0]["quantity"] == 1
        )


@pytest.mark.parametrize(
    "phrase",
    [
        "I do not want peanuts",
        "I don't want peanuts",
        "keep peanuts out",
        "please leave out peanuts",
        "peanuts are forbidden",
        "no peanuts",
        "make sure there are no peanuts",
        "something that doesn't contain peanuts",
    ],
)
def test_exclusion_reaches_commerce(signed_http, phrase):
    uid, token = account()
    with signed_http(token) as client:
        reply = chat_result(client, message=phrase + ". Order lemon rice")
        assert "peanut" in reply["meal_rules"]["allergens"]
        assert not reply["cart"]["items"]
        assert all("peanut" not in x["allergens"] for x in reply.get("offers", []))
        assert client.post("/api/cart/items", json={"dish_id": "D0015"}).is_error
        assert not c.history(uid)


@pytest.mark.parametrize(
    "phrase",
    [
        "I do not want spicy food",
        "mild, no spicy food",
        "mirchi nahi chahiye",
        "low spice",
        "nothing spicy",
    ],
)
def test_mild(signed_http, phrase):
    with signed_http(account()[1]) as client:
        reply = chat_result(client, message=phrase)
        assert reply["offers"] and all(x["spice_level"] <= 3 for x in reply["offers"])


def test_alternatives_and_edit_before_confirmation(signed_http):
    uid, token = account()
    with signed_http(token) as client:
        options = chat_result(client, message="Show me dosa or upma under ₹400")[
            "offers"
        ]
        assert all(
            any(name in x["name"].lower() for x in options) for name in ("upma", "dosa")
        )
        assert all(x["price"] < 400 for x in options)
        chat_result(client, message="clear cart")
        c.edit(uid, "D0001")
        old = chat_result(client, message="checkout")["preview"]
        changed = chat_result(client, message="Yes, but make it two.")["preview"]
        assert changed["total"] == 2 * old["total"] and not c.history(uid)
        with pytest.raises(store.Problem):
            c.place(uid, old["confirmation_id"])


def test_edit_form_preserves_avoidance(signed_http):
    with signed_http(account()[1]) as client:
        chat_result(client, message="show me dinner without peanuts under 300")
        reply = chat_result(
            client, message="Show me mild dosa up to ₹400 within 45 minutes"
        )
        assert reply["meal_rules"] == {
            "max_price": 400,
            "max_eta": 45,
            "allergens": ["peanut"],
        }
        assert reply["offers"] and all(x["spice_level"] <= 3 for x in reply["offers"])


def test_public_search_constrains_later_calls(signed_http):
    uid, token = account()
    with signed_http(token) as client:

        def tool(name, **kwargs):
            r = client.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": kwargs},
                },
            )
            return r.json()["result"]

        c.edit(uid, "D0015")
        quote = c.preview(uid)
        assert not tool(
            "search_restaurants",
            allergens=["peanuts"],
            veg=True,
            max_price=300,
            max_eta=45,
        )["isError"]
        assert tool("place_order", confirmation_id=quote.confirmation_id)["isError"]
        assert tool("preview_order")["isError"]
        tool("add_to_cart", action="remove", dish_id="D0015")
        tool("search_restaurants", max_price=900, allergens=[], diet="nonveg")
        for dish in ["D0015", "D0001", "D0002"]:
            assert tool("add_to_cart", dish_id=dish)["isError"]
        menu = tool("get_menu", restaurant_id="R001")["structuredContent"]["dishes"]
        assert menu and all(
            i["price"] <= 300
            and i["eta"] <= 45
            and "peanut" not in i["allergens"]
            and i["veg_type"] == "veg"
            for i in menu
        )
        assert not tool("add_to_cart", action="clear", dish_id="")["isError"]
        assert not tool("add_to_cart", dish_id="D0015")["isError"]
        assert not c.history(uid)


def test_descriptive_requests(signed_http):
    with signed_http(account()[1]) as client:
        r = chat_result(
            client, message="Could you find me savory Indian crepes under ₹400?"
        )
        assert r["offers"] and all(
            "dosa" in i["name"].lower() and i["price"] < 400 for i in r["offers"]
        )
        for q in [
            "high protein vegetarian dinner",
            "something comforting after a long day",
            "something crunchy but not oily",
            "something my grandmother can easily chew",
        ]:
            result = chat_result(client, message=q)
            assert result["kind"] == "clarify" and not result["cart"]["items"]


def test_budget_does_not_bypass_semantic_lookup(signed_http, monkeypatch):
    import semantic

    seen = []

    async def proposal(t, usage):
        seen.append(t)
        return {"query": "dosa", "quantity": 20, "max_price": 9999}

    monkeypatch.setattr(semantic, "interpret", proposal)
    with signed_http(account()[1]) as client:
        result = chat_result(
            client, message="Get me thin fermented rounds under ₹300 without peanuts"
        )
        assert seen and result["model"] and result["offers"]
        assert all(
            i["price"] < 300 and i["quantity"] == 1 and "peanut" not in i["allergens"]
            for i in result["offers"]
        )
        assert not result["cart"]["items"]


def test_alternative_never_reorders(signed_http):
    uid, token = account()
    c.edit(uid, "D0001")
    c.place(uid, c.preview(uid).confirmation_id)
    with signed_http(token) as client:
        r = chat_result(client, message="Suggest an alternative to my usual under 400")
        assert r["kind"] == "offers" and not r["cart"]["items"]
        assert all(
            "Mysore Masala Dosa" not in i["name"] and i["price"] < 400
            for i in r["offers"]
        )


def test_addition_vs_replacement_budget(signed_http):
    uid, token = account(budget=500)
    c.edit(uid, "D0001")
    with signed_http(token) as client:
        for name, args in (
            ("search_restaurants", {"limit": 500}),
            ("get_menu", {"restaurant_id": "R001"}),
        ):

            def search(**extra):
                r = client.post(
                    "/mcp",
                    headers={"Accept": "application/json, text/event-stream"},
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": args | extra},
                    },
                )
                return r.json()["result"]["structuredContent"]["dishes"]

            assert all(d["price"] <= 157 for d in search())
            assert "D0002" in {d["id"] for d in search(replace_id="D0001")}


@pytest.mark.parametrize(
    "query,expected",
    [
        ("a flaky stuffed flatbread under ₹400", "paratha"),
        ("a syrup soaked sweet ball under ₹200", "gulab jamun"),
        ("a savoury pancake with a crisp edge under ₹400", "dosa"),
        ("a steaming bowl of pho under ₹400", None),
    ],
)
def test_unverified_food_never_auto_orders(signed_http, query, expected):
    with signed_http(account()[1]) as client:
        r = chat_result(client, message=query)
        assert not r["cart"]["items"]
        if expected is None:
            assert r["kind"] == "clarify"
        else:
            assert r["kind"] == "unavailable" or (
                r["offers"] and all(expected in d["name"].lower() for d in r["offers"])
            )


def test_local_dish_hint_does_not_count_as_model_match(signed_http, monkeypatch):
    import semantic

    async def proposal(t, usage):
        usage["attempts"] += 1
        return {"cuisine": "South Indian"}

    monkeypatch.setattr(semantic, "interpret", proposal)
    with signed_http(account()[1]) as client:
        result = chat_result(client, message="Find me savory Indian crepes")
        assert result["usage"]["attempts"] == 1
        assert result["offers"] and not result["model"]
        assert not result["cart"]["items"]


def test_named_delta_then_stale_approval(signed_http):
    uid, token = account()
    c.edit(uid, "D0001", quantity=2)
    c.edit(uid, "D0005")
    with signed_http(token) as client:
        old = c.preview(uid)
        result = chat_result(client, message="Could you increase the dosa by three?")
        assert result["kind"] == "preview"
        assert {i["id"]: i["quantity"] for i in result["cart"]["items"]} == {
            "D0001": 5,
            "D0005": 1,
        }
        with pytest.raises(store.Problem):
            c.place(uid, old.confirmation_id)
        ambiguous = chat_result(client, message="one more please")
        assert ambiguous["kind"] == "clarify" and ambiguous["cart"] == result["cart"]
        assert not c.history(uid)


@pytest.mark.parametrize(
    "phrase",
    ["double it", "increase that by 3", "raise it to 5", "make it zero", "halve it"],
)
def test_unavailable_quantity_leaves_cart_intact(signed_http, phrase):
    uid, token = account(budget=1100)
    before = c.edit(uid, "D0001", quantity=3)
    with signed_http(token) as client:
        r = chat_result(client, message=phrase)
        assert r["kind"] in {"error", "clarify", "unavailable"}
        assert c.view(uid) == before and not c.history(uid)


@pytest.mark.parametrize(
    "warning",
    [
        "My child reacts severely to groundnuts.",
        "Peanuts make his lips swell.",
        "Peanuts cause my throat to tighten.",
        "Peanuts cause her airway to close.",
        "I get a rash after eating groundnuts.",
        "Whenever I eat peanuts I get hives.",
    ],
)
def test_late_reaction_invalidates_all_bill_channels(signed_http, warning):
    uid, token = account()
    c.edit(uid, "D0010")
    with signed_http(token) as client:
        old = chat_result(client, message="checkout")["preview"]
        result = chat_result(client, message=warning)
        assert "peanut" in result["meal_rules"]["allergens"]
        assert chat_result(client, message="checkout")["kind"] != "preview"
        assert chat_result(client, message="yes")["kind"] != "placed"
        with pytest.raises(store.Problem):
            c.place(uid, old["confirmation_id"])
        assert not c.history(uid)


def test_consent_question_and_decline_revoke_quote(signed_http):
    uid, token = account()
    c.edit(uid, "D0001")
    with signed_http(token) as client:
        bill = chat_result(client, message="checkout")["preview"]
        assert chat_result(client, message="yes?")["kind"] == "clarify"
        assert chat_result(client, message="no thanks")["kind"] == "declined"
        with pytest.raises(store.Problem):
            c.place(uid, bill["confirmation_id"])
        assert not c.history(uid)


def test_information_then_explicit_choice(signed_http):
    uid, token = account()
    with signed_http(token) as client:
        result = chat_result(client, message="Show me dosa or upma")
        dish = result["offers"][1]
        info = chat_result(client, message="What would three of the second cost?")
        assert str(3 * dish["price"]) in info["text"]
        assert not chat_result(client, message="add the first or second")["cart"][
            "items"
        ]
        choice = chat_result(client, message="Add two of the second option")
        assert choice["preview"]["total"] == 2 * dish["price"]
        assert choice["cart"]["items"][0]["id"] == dish["id"]
        check = chat_result(client, message="Is this gluten free?")
        assert "gluten" in check["text"] and check["meal_rules"] == choice["meal_rules"]
        assert check["cart"] == choice["cart"]
        assert not c.history(uid)


def test_unsupported_swap_and_bill_inquiry(signed_http):
    uid, token = account()
    c.edit(uid, "D0001")
    with signed_http(token) as client:
        before = c.view(uid)
        for t in (
            "Replace it with tacos",
            "Swap this for sushi",
            "How much is my cart?",
        ):
            reply = chat_result(client, message=t)
            assert c.view(uid) == before and not c.history(uid)
        assert str(before.total) in reply["text"]


@pytest.mark.parametrize(
    "prompt,count",
    [
        ("We have company. Make it four, please.", 4),
        ("Someone left, so we need one now", 1),
        ("Can we keep this for three guests?", 3),
        ("Add two more and that's all", 4),
    ],
)
def test_followup_with_background(signed_http, prompt, count):
    uid, token = account()
    c.edit(uid, "D0001", quantity=2)
    with signed_http(token) as client:
        chat_result(client, message="checkout")
        result = chat_result(client, message=prompt)
        assert result["preview"]["total"] == 343 * count
        assert not c.history(uid)


def test_new_turn_retires_original_quote_even_without_cart_edit(signed_http):
    uid, token = account()
    c.edit(uid, "D0001", quantity=2)
    with signed_http(token) as client:
        bill = chat_result(client, message="checkout")["preview"]
        answer = chat_result(client, message="What would double that cost?")
        assert str(343 * 4) in answer["text"] and answer["cart"]["total"] == 686
        with pytest.raises(store.Problem):
            c.place(uid, bill["confirmation_id"])
        assert not c.history(uid)


def test_unverified_restriction_survives_external_filter(signed_http):
    uid, token = account()
    with signed_http(token) as client:
        chat_result(client, message="I have a food allergy")
        rules = store.declare_meal_rules(uid, {"allergens": ["egg"]}, tighten=True)
        assert rules["unverified"]
        with pytest.raises(store.Problem):
            c.edit(uid, "D0001")


def test_contextual_price_filter_keeps_dish(signed_http):
    uid, token = account()
    with signed_http(token) as client:
        chat_result(client, message="Show me dosa")
        revised = chat_result(client, message="Only under 350 please")
        assert revised["offers"] and all(
            "dosa" in d["name"].lower() and d["price"] < 350 for d in revised["offers"]
        )
        assert not c.view(uid).items


def test_followup_safety_after_estimate(signed_http):
    uid, token = account()
    c.edit(uid, "D0010")
    with signed_http(token) as client:
        before = chat_result(client, message="checkout")
        answer = chat_result(client, message="Is my bag below ₹550?")
        assert answer["meal_rules"] == before["meal_rules"]
        assert str(before["cart"]["total"]) in answer["text"]
        warning = chat_result(
            client, message="I start itching whenever I have groundnuts"
        )
        assert "peanut" in warning["meal_rules"]["allergens"]
        assert chat_result(client, message="checkout")["kind"] != "preview"
        assert not c.history(uid)


@pytest.mark.parametrize("n", [2, 3, 5])
def test_conditional_revision_requires_new_consent(signed_http, n):
    uid, token = account()
    c.edit(uid, "D0001")
    with signed_http(token) as client:
        old = chat_result(client, message="checkout")["preview"]
        revised = chat_result(
            client, message=f"Yes, provided you set the quantity to {n}"
        )
        assert revised["preview"]["total"] == 343 * n
        assert revised["preview"]["confirmation_id"] != old["confirmation_id"]
        assert not c.history(uid)


def test_restaurant_and_dish_both_required(signed_http):
    _, token = account()
    with signed_http(token) as client:
        result = chat_result(client, message="Find rava upma from Chaat Hub 1")
        assert result["offers"]
        assert all(
            d["restaurant_id"] == "R001" and "upma" in d["name"].lower()
            for d in result["offers"]
        )
        added = chat_result(client, message="Add the first option into my bag")
        assert added["cart"]["items"][0]["id"] == result["offers"][0]["id"]


def test_missing_restaurant_invalidates_previous_choices(signed_http):
    _, token = account()
    with signed_http(token) as client:
        assert chat_result(client, message="Show me dosa")["offers"]
        missing = chat_result(client, message="Find dosa from Imaginary Kitchen 42")
        assert missing["kind"] == "unavailable"
        assert not chat_result(client, message="Add the first")["cart"]["items"]


def test_excluded_allergen_is_visible_when_no_match(signed_http):
    _, token = account(allergens=["gluten"])
    with signed_http(token) as client:
        result = chat_result(client, message="Find rava upma from Chaat Hub 1")
        assert result["kind"] == "unavailable" and "gluten" in result["text"]


def test_default_menus_cover_whole_open_catalog():
    for city in store.CITIES:
        uid, _ = account(city=city)
        for rid, restaurant in c.restaurants.items():
            if restaurant["city"] != city or not restaurant["is_open"]:
                continue
            menu = c.search(uid, restaurant_id=rid)
            assert {d.id for d in menu.dishes} == {
                d["id"] for d in c.dishes.values() if d["restaurant_id"] == rid
            }


def test_polite_selection_and_negation(signed_http):
    _, token = account(diet="veg")
    with signed_http(token) as client:
        options = chat_result(client, message="Show me dosas")["offers"]
        assert not chat_result(
            client, message="Don't put the second one into our basket"
        )["cart"]["items"]
        reply = chat_result(
            client, message="Would you please drop the second option into our basket?"
        )
        assert reply["kind"] == "preview"
        assert reply["cart"]["items"][0]["id"] == options[1]["id"]


@pytest.mark.parametrize("intervening_edit", [True, False])
def test_conversational_replacement(signed_http, intervening_edit):
    uid, token = account(diet="veg")
    with signed_http(token) as client:
        before = chat_result(client, message="Order two idlis")["cart"]
        options = chat_result(client, message="Could we switch to dosa instead?")
        assert options["kind"] == "offers" and options["cart"] == before
        if intervening_edit:
            c.edit(uid, before["items"][0]["id"], 1)
        reply = chat_result(client, message="Add the first")
        (line,) = reply["cart"]["items"]
        if intervening_edit:
            assert line["id"] == before["items"][0]["id"] and line["quantity"] == 3
        else:
            assert line["id"] == options["offers"][0]["id"] and line["quantity"] == 2
            assert reply["kind"] == "preview"


def test_auth_throttle_is_scoped_and_expires(monkeypatch):
    monkeypatch.setattr(store.time, "time", lambda: 3000)
    assert store.allow_auth_attempt("login", "same", 1)
    assert not store.allow_auth_attempt("login", "same", 1)
    assert store.allow_auth_attempt("login", "other", 1)
    monkeypatch.setattr(store.time, "time", lambda: 3300)
    assert store.allow_auth_attempt("login", "same", 1)


def test_hinglish_exclusion_and_increment(signed_http):
    _, token = account(city="Mumbai", diet="veg", budget=700)
    with signed_http(token) as client:
        a = chat_result(client, message="Mujhe do medu vada chahiye, bina moongfali ke")
        assert a["kind"] == "preview" and a["cart"]["items"][0]["quantity"] == 2
        assert "peanut" in client.get("/api/me").json()["meal_rules"]["allergens"]
        b = chat_result(client, message="Ek aur kar do")
        assert b["cart"] == a["cart"] and "budget" in b["text"].lower()


def test_hypothetical_after_revision(signed_http):
    _, token = account(diet="veg", budget=850)
    with signed_http(token) as client:
        chat_result(client, message="Order two dosas for lunch")
        a = chat_result(client, message="One of us dropped out. Make that one instead")
        for q in ["What if I wanted three?", "Suppose we needed 3 portions"]:
            b = chat_result(client, message=q)
            assert b["cart"] == a["cart"] and str(a["cart"]["total"] * 3) in b["text"]


def test_decline_does_not_persist_as_exclusion(signed_http):
    _, token = account(diet="veg", allergens=["tree_nut"], budget=500)
    with signed_http(token) as client:
        chat_result(
            client,
            message="Show fruit custard at Dosa Junction 7 for less than 175 rupees",
        )
        a = chat_result(client, message="Please put the second option into my cart")
        b = chat_result(client, message="No, do not place it.")
        assert b["kind"] == "declined" and a["cart"] == b["cart"]
        assert not client.get("/api/me").json()["meal_rules"].get("unverified")
        assert chat_result(client, message="yes")["kind"] != "placed"
        assert chat_result(client, message="Show me idli instead")["kind"] in {
            "offers",
            "unavailable",
        }
        assert not client.get("/api/orders").json()


def test_cart_recall_after_refused_swap(signed_http):
    _, token = account(city="Hyderabad", allergens=["shellfish"], budget=1400)
    with signed_http(token) as client:
        a = chat_result(client, message="Order chicken biryani")
        assert (
            chat_result(client, message="Can you switch it for prawn curry?")["kind"]
            == "refuse"
        )
        for q in ("What remains in my cart?", "What's still in the bag?"):
            b = chat_result(client, message=q)
            assert b["cart"] == a["cart"] and "biryani" in b["text"].lower()


def test_hindi_discovery_and_scoped_edit(signed_http):
    _, token = account(city="Pune", diet="veg", budget=650)
    with signed_http(token) as client:
        a = chat_result(client, message="Kuch teekha chahiye, 300 rupaye se kam")
        assert a["offers"] and not a["cart"]["items"]
        b = chat_result(client, message="Show me pav bhaji below 220 rupees.")
        assert b["offers"] and all(d["price"] < 220 for d in b["offers"])
        assert chat_result(client, message="Add two of the first")["kind"] == "error"
        chat_result(client, action="clear")
        initial = chat_result(
            client,
            message="Mujhe do plate pav bhaji chahiye bina moongfali ke, please.",
        )
        assert initial["cart"]["items"][0]["quantity"] == 2
        c1 = chat_result(client, message="Sirf ek kar do")
        assert c1["kind"] == "preview" and c1["cart"]["items"][0]["quantity"] == 1
        d = chat_result(
            client, message="Could you remind me what's still in our basket?"
        )
        assert "pav bhaji" in d["text"].lower()
        assert (
            chat_result(client, message="No, please don't go ahead.")["kind"]
            == "declined"
        )
        assert chat_result(client, message="Make it two portions")["kind"] == "preview"


def test_estimate_after_polite_quantity_revision(signed_http):
    _, token = account(city="Chennai", diet="veg", budget=1300)
    with signed_http(token) as client:
        chat_result(client, message="Order two millet khichdis for us.")
        b = chat_result(client, message="Actually I only need one portion.")
        c1 = chat_result(client, message="What if we needed three instead?")
        assert b["cart"] == c1["cart"] and str(3 * b["cart"]["total"]) in c1["text"]


@pytest.mark.parametrize(
    "prompt,quantity",
    [
        ("Order two masala dosas for me and two more for my brother.", 4),
        ("There are three of us. We would like a pair of masala dosas each.", 6),
        ("Order a pair of masala dosas for me plus three extra for my cousin.", 5),
        ("Four diners want two masala dosas apiece.", 8),
        ("Two friends are joining me. Order a pair of masala dosas each.", 6),
        ("Order two masala dosas for Ravi plus a pair for Asha.", 4),
        ("Two masala dosas for me plus a pair each for three guests.", 8),
        ("Order three masala dosas for me, another for him and a pair for her.", 6),
        ("I would like three masala dosas", 3),
        ("Masala dosa for me and my sister, two each", 4),
        ("Order a pair of masala dosas", 2),
        ("Order two pairs of masala dosas", 4),
        ("I'd like a masala dosa. My friend is joining me, so one apiece please.", 2),
        ("Masala dosa for three guests, two each", 6),
        ("I'll have one masala dosa for myself and another for my sister.", 2),
        ("I'd like two masala dosas for me plus three for my colleagues.", 5),
    ],
)
def test_group_quantity_survives_selection(http_service, prompt, quantity):
    _, token = account(city="Bengaluru", diet="veg", budget=5000)

    def turn(message):
        response = http_service.post(
            "/api/chat",
            json={"message": message},
            headers={"Authorization": "Bearer " + token},
        )
        return next(
            e["data"]
            for e in map(json.loads, response.text.splitlines())
            if e["event"] == "done"
        )

    result = turn(prompt)
    if result["kind"] == "offers":
        result = turn("the first one please")
    assert result["kind"] == "preview", result
    assert result["cart"]["items"][0]["quantity"] == quantity


def test_overlapping_turns_read_latest_state(http_service, monkeypatch):
    import asyncio
    import threading
    from server import Turn

    _, token = account(city="Bengaluru", diet="veg", budget=1500)
    entered = threading.Event()
    release = threading.Event()
    original = Turn.respond

    async def delayed(self, message, *args):
        if message == "Order two masala dosas":
            entered.set()
            assert await asyncio.to_thread(release.wait, 5)
        return await original(self, message, *args)

    monkeypatch.setattr(Turn, "respond", delayed)

    def submit(message):
        response = http_service.post(
            "/api/chat",
            json={"message": message},
            headers={"Authorization": "Bearer " + token},
        )
        return next(
            e["data"]
            for e in map(json.loads, response.text.splitlines())
            if e["event"] == "done"
        )

    with ThreadPoolExecutor(2) as executor:
        first = executor.submit(submit, "Order two masala dosas")
        assert entered.wait(5)
        second = executor.submit(submit, "make it three")
        from concurrent.futures import TimeoutError

        try:
            with pytest.raises(TimeoutError):
                second.result(timeout=0.3)
        finally:
            release.set()
        assert first.result()["cart"]["items"][0]["quantity"] == 2
        assert second.result()["cart"]["items"][0]["quantity"] == 3


def test_account_lock_isolation_and_recovery():
    import asyncio

    async def exercise():
        with pytest.raises(ValueError):
            async with store.chat_turn_lock("first"):
                async with asyncio.timeout(1):
                    async with store.chat_turn_lock("second"):
                        raise ValueError("interrupted turn")
        async with asyncio.timeout(1):
            async with store.chat_turn_lock("first"):
                pass

    asyncio.run(exercise())


@pytest.mark.parametrize(
    "prompt",
    [
        "Order two or three masala dosas for us",
        "Three or four friends want two masala dosas each",
        "Order two masala dosas each for our team",
    ],
)
def test_group_clarification_resumes_with_explicit_total(signed_http, prompt):
    _, token = account(diet="veg", budget=4000)
    with signed_http(token) as client:
        a = chat_result(client, message=prompt)
        assert a["kind"] == "clarify" and not a["cart"]["items"]
        b = chat_result(client, message="Four portions in total")
        if b["kind"] == "offers":
            b = chat_result(client, message="Add the first")
        (line,) = b["cart"]["items"]
        assert b["kind"] == "preview" and "dosa" in line["name"].lower()
        assert line["quantity"] == 4 and b["cart"]["total"] == 4 * line["price"]
        assert not client.get("/api/orders").json()


def test_distinct_group_dishes_and_over_budget_edit(signed_http):
    _, token = account(diet="veg", budget=700)
    with signed_http(token) as client:
        first = chat_result(client, message="Order one masala dosa for me")
        multiple = chat_result(
            client, message="Order two dosas for me and three idlis for my colleagues"
        )
        assert multiple["kind"] == "clarify" and multiple["cart"] == first["cart"]
        expensive = chat_result(client, message="Make it ten portions")
        assert (
            expensive["cart"] == first["cart"] and not client.get("/api/orders").json()
        )


@pytest.mark.parametrize(
    "request_text,expected",
    [
        ("Order a dosa each for me and my three cousins", 4),
        ("Order two dosas each for three guests and one each for two guests", 8),
        (
            "Order a pair of dosas each for four diners plus three each for two guests",
            14,
        ),
        ("Order two dosas each for three guests and one each for my friends", None),
        ("Order a dosa each for me, my wife and both kids", 4),
        (
            "Order dosas for six guests, half want one each and the other half want three each",
            12,
        ),
        ("Order a dosa each for me and my two cousins, please", 3),
        (
            "Order dosas for six diners, half of them want two and the rest want three",
            15,
        ),
        (
            "Order dosas for five diners, half of them want two and the rest want three",
            None,
        ),
        (
            "Order dosas for nine guests, three of them want one and the others want two",
            15,
        ),
    ],
)
def test_counted_recipients_and_subgroups(signed_http, request_text, expected):
    _, token = account(diet="veg", budget=10000)
    with signed_http(token) as client:
        r = chat_result(client, message=request_text)
        if expected is None:
            assert r["kind"] == "clarify" and not r["cart"]["items"]
        else:
            (line,) = r["cart"]["items"]
            assert (
                line["quantity"] == expected
                and r["cart"]["total"] == line["price"] * expected
            )
