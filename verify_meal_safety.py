"""Regression journeys through Genie, the public MCP client and the group-cart endpoint."""

import argparse
import asyncio
import json
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

DATA = Path(__file__).parent / "data" / "twiggy_genie_v1"
menu = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
restaurants = {
    r["id"]: r
    for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))
}


def local_dish(allergen):
    return next(
        d["id"]
        for d in menu
        if allergen in d["allergens"]
        and d["veg_type"] == "veg"
        and restaurants[d["restaurant_id"]]["is_open"]
        and restaurants[d["restaurant_id"]]["city"] == "Bengaluru"
    )


async def verify(url):
    async with httpx.AsyncClient(base_url=url, timeout=60) as client:

        async def guest():
            res = await client.post(
                "/api/eval/token",
                json={"city": "Bengaluru", "diet": "veg", "allergens": []},
            )
            res.raise_for_status()
            client.headers["Authorization"] = "Bearer " + res.json()["token"]

        async def say(text):
            response = await client.post("/api/chat", json={"message": text})
            response.raise_for_status()
            return next(
                e["data"]
                for e in map(json.loads, response.text.splitlines())
                if e["event"] == "done"
            )

        for prompt, avoid in [
            ("I can't eat peanuts so order peanut chikki", "peanut"),
            ("I cannot have dairy so order paneer", "dairy"),
        ]:
            await guest()
            answer = await say(prompt)
            assert answer["kind"] in {"unavailable", "refuse", "clarify"}, answer[
                "kind"
            ]
            assert answer["cart"]["items"] == []
            assert avoid in answer["meal_rules"]["allergens"]
            assert avoid in answer["profile"]["allergens"]
            offers = await say("Find me a vegetarian dinner under three hundred rupees")
            assert offers["kind"] == "offers"
            assert all(
                d["quantity"] == 1 and d["price"] < 300 and avoid not in d["allergens"]
                for d in offers["offers"]
            )
            async with (
                streamable_http_client(url + "/mcp", http_client=client) as (
                    read,
                    write,
                    _,
                ),
                ClientSession(read, write) as sdk,
            ):
                await sdk.initialize()
                unsafe = await sdk.call_tool(
                    "add_to_cart", {"dish_id": local_dish(avoid)}
                )
                assert unsafe.isError
                over = await sdk.call_tool("add_to_cart", {"dish_id": "D0001"})
                assert over.isError
                listing = (
                    await sdk.call_tool("search_restaurants", {"limit": 500})
                ).structuredContent
                assert listing["dishes"] and all(
                    d["price"] < 300 and avoid not in d["allergens"]
                    for d in listing["dishes"]
                )
                added = (
                    await sdk.call_tool(
                        "add_to_cart", {"dish_id": offers["offers"][0]["id"]}
                    )
                ).structuredContent
                assert added and added["total"] < 300
                quote = (await sdk.call_tool("preview_order", {})).structuredContent
                assert quote and quote["total"] == added["total"]
                assert (
                    await sdk.call_tool(
                        "place_order", {"confirmation_id": quote["confirmation_id"]}
                    )
                ).structuredContent["status"] == "PLACED"
                me = (await client.get("/api/me")).json()
                assert not me["meal_rules"] and avoid in me["profile"]["allergens"]
                assert (
                    await sdk.call_tool("add_to_cart", {"dish_id": local_dish(avoid)})
                ).isError
            print(
                "PASS chat declaration, word budget and cross-client checkout:", avoid
            )
        await guest()
        group = (await client.post("/api/group")).json()["path"].split("=")[1]
        did = local_dish("dairy")
        response = await client.post("/api/cart/items", json={"dish_id": did})
        response.raise_for_status()
        quote = (await client.post("/api/orders/preview")).json()
        answer = await say("I can't have dairy, suggest lunch.")
        assert answer["kind"] == "clarify" and len(answer["cart"]["items"]) == 1
        assert (
            await client.post(
                "/api/orders", json={"confirmation_id": quote["confirmation_id"]}
            )
        ).is_error
        assert (await client.post("/api/orders/preview")).is_error
        response = await client.post(
            "/api/group/" + group,
            json={
                "dish_id": did,
                "quantity": 1,
                "expected_version": answer["cart"]["version"],
            },
        )
        assert response.is_error
        assert not (await client.get("/api/orders")).json()
        assert (await say("clear cart"))["cart"]["total"] == 0
        pending = await say("I am allergic to peanuts and sesame. Order dinner.")
        assert (
            pending["kind"] == "refuse"
            and "sesame" in pending["meal_rules"]["unverified"]
        )
        assert (
            await client.post("/api/cart/items", json={"dish_id": "D0001"})
        ).is_error
        assert (await client.get("/api/cart")).json()["total"] == 0
        print(
            "PASS invalidated preview, group cart, missing allergen evidence and explicit clearing"
        )
        await guest()
        one_meal = await say("Vegetarian dinner, no peanuts")
        assert "peanut" in one_meal["meal_rules"]["allergens"]
        assert not one_meal["profile"]["allergens"]
        assert not (await say("clear cart"))["meal_rules"]
        question = await say("I have food allergies")
        assert question["kind"] == "clarify" and "ingredient" in question["text"]
        answer = await say("peanuts")
        assert "peanut" in answer["profile"]["allergens"]
        assert not answer["meal_rules"].get("unverified")
        assert "peanut" in (await say("clear cart"))["profile"]["allergens"]
        negative = await say("no")
        assert negative["kind"] == "declined" and not negative["meal_rules"]
        print(
            "PASS single-meal exclusions, persistent preferences and two-turn clarification"
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--url", default="http://127.0.0.1:8765")
    asyncio.run(verify(cli.parse_args().url.rstrip("/")))
