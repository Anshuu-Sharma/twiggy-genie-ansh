"""A second client exercises all eight tools and checks cross-account denial on a running URL."""

import argparse
import asyncio

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def verify(url):
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(
            url + "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 500,
            },
        )
        response.raise_for_status()
        client.headers["Authorization"] = "Bearer " + response.json()["token"]
        async with (
            streamable_http_client(url + "/mcp", http_client=client) as (
                read,
                write,
                _,
            ),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert sorted(tool.name for tool in tools) == [
                "add_to_cart",
                "cancel_order",
                "get_menu",
                "place_order",
                "preview_order",
                "search_restaurants",
                "track_order",
                "view_cart",
            ]
            for tool in tools:
                assert tool.inputSchema.get("type") == "object", tool.name
                assert (
                    tool.outputSchema and tool.outputSchema.get("type") == "object"
                ), tool.name

            async def call(name, **args):
                result = await session.call_tool(name, args)
                assert not result.isError, (name, result.content)
                return result.structuredContent

            found = await call(
                "search_restaurants", max_eta=30, max_price=299, min_spice=4
            )
            item = found["dishes"][0]
            menu = await call("get_menu", restaurant_id=item["restaurant_id"])
            assert item["id"] in [d["id"] for d in menu["dishes"]]
            assert (
                await session.call_tool("place_order", {"confirmation_id": "invalid"})
            ).isError
            assert (
                await session.call_tool("add_to_cart", {"dish_id": "D0002"})
            ).isError
            await call("add_to_cart", dish_id=item["id"])
            assert (await call("view_cart"))["total"] == item["price"]
            quote = await call("preview_order")
            order = await call("place_order", confirmation_id=quote["confirmation_id"])
            assert (await call("track_order", order_id=order["order_id"]))[
                "status"
            ] in ["PLACED", "ACCEPTED"]
            assert (await call("cancel_order", order_id=order["order_id"]))[
                "status"
            ] == "CANCELLED"
            assert not (await call("view_cart"))["items"]
            other = (await client.post(url + "/api/eval/token", json={})).json()[
                "token"
            ]
            hidden = await client.get(
                url + "/api/orders/" + order["order_id"],
                headers={"Authorization": "Bearer " + other},
            )
            assert hidden.status_code in (404, 409)
        client.headers["Authorization"] = "Bearer " + other
        async with (
            streamable_http_client(url + "/mcp", http_client=client) as (
                read,
                write,
                _,
            ),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            cart = await session.call_tool(
                "add_to_cart", {"dish_id": "D0001", "quantity": 8}
            )
            assert cart.structuredContent["total"] == 2744
            quote = (await session.call_tool("preview_order", {})).structuredContent
            args = {"confirmation_id": quote["confirmation_id"]}
            first = await session.call_tool("place_order", args)
            assert (
                first.isError
                and "SECOND_CONFIRMATION_REQUIRED" in first.content[0].text
            )
            assert not (await client.get(url + "/api/orders")).json()
            placed = await session.call_tool(
                "place_order", args | {"confirm_high_value": True}
            )
            assert placed.structuredContent["status"] == "PLACED"
    print(
        "PASS independent MCP client: 8 tools, diet checks, user isolation, tracking, cancellation and separate high-value approvals"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    asyncio.run(verify(parser.parse_args().url.rstrip("/")))
