import asyncio
from concurrent.futures import ThreadPoolExecutor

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


def test_mcp_sdk():
    async def exercise():
        import protocol

        uid, token = account(diet="veg")
        async with (
            protocol.mcp.session_manager.run(),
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

    asyncio.run(exercise())


def test_http_auth_profile_and_groups():
    client = TestClient(app, base_url="http://localhost")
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
