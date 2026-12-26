"""15 predeclared HTTP MCP simulations. python verify_mcp_orders.py [PORT]"""

import asyncio
import sys
import traceback
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

cases = [
    ("Mumbai", "jain", 544, "Allergen plus Jain discovery with a price boundary"),
    ("Delhi", "eggetarian", 600, "Egg order under a peanut restriction"),
    ("Hyderabad", "eggetarian", 600, "Invalid replacement preserves an egg meal"),
    ("Pune", "veg", 400, "Cumulative meal cap across distinct lines"),
    ("Chennai", "jain", 500, "Reprice swap against available credit"),
    ("Bengaluru", "veg", 500, "Venue injection and zero-spice dessert completeness"),
    ("Bengaluru", "nonveg", 900, "Closed kitchen and wrong city then local recovery"),
    ("Pune", "nonveg", 2000, "Exactly ₹2000 with one approval"),
    ("Chennai", "jain", 3000, "First-call high flag and second approval"),
    ("Delhi", "veg", 800, "Late soy declaration invalidates a quote"),
    ("Mumbai", "nonveg", 1000, "ABA cart edit invalidates original quote"),
    ("Hyderabad", "nonveg", 1000, "Cross-user quote and order isolation"),
    ("Bengaluru", "veg", 1000, "Single kitchen and stale writer on same bag"),
    ("Pune", "veg", 1000, "Clear meal exclusions without weakening profile"),
    ("Chennai", "veg", 1000, "Track, cancel, track again, fresh repeat"),
]


@asynccontextmanager
async def connect(url, profile, trace):
    async with httpx.AsyncClient(timeout=45, trust_env=False) as c:
        token = (
            (await c.post(url + "/api/eval/token", json=profile))
            .raise_for_status()
            .json()["token"]
        )
        c.headers["Authorization"] = "Bearer " + token
        async with (
            streamable_http_client(url + "/mcp", http_client=c) as (r, w, _),
            ClientSession(r, w) as s,
        ):
            await s.initialize()
            tools = (await s.list_tools()).tools
            assert len(tools) == 8 and all(
                t.outputSchema and t.inputSchema for t in tools
            )

            async def call(name, bad=False, **args):
                res = await s.call_tool(name, args)
                data = res.structuredContent or {}
                trace.append(
                    dict(
                        tool=name,
                        error=res.isError,
                        total=data.get("total"),
                        status=data.get("status"),
                        ids=[
                            d["id"] for d in data.get("dishes", data.get("items", []))
                        ],
                    )
                )
                assert bool(res.isError) == bad, name
                return data if not bad else res.content[0].text

            yield call, c


async def task(n, case, url):
    city, diet, budget, title = case
    p = dict(
        city=city,
        diet=diet,
        budget=budget,
        allergens={1: ["peanut"], 2: ["peanut"], 6: ["tree_nut"], 14: ["peanut"]}.get(
            n, []
        ),
    )
    trace = []
    row = dict(n=n, title=title, profile=p, trace=trace, passed=False)
    try:
        async with connect(url, p, trace) as (ask, c):

            async def add(d, k=1, bad=False, **kw):
                return await ask("add_to_cart", bad, dish_id=d, quantity=k, **kw)

            async def quote():
                return (await ask("preview_order"))["confirmation_id"]

            async def buy(q, bad=False, high=False):
                return await ask(
                    "place_order", bad, confirmation_id=q, confirm_high_value=high
                )

            async def finish(total):
                assert (await ask("view_cart"))["total"] == total
                o = await buy(await quote())
                assert o["status"] == "PLACED" and not (await ask("view_cart"))["items"]
                return o["order_id"]

            if n == 1:
                res = await ask(
                    "search_restaurants", query="D0030", quantity=2, max_price=544
                )
                assert "D0030" in [d["id"] for d in res["dishes"]]
                for x in ("D0031", "D0032"):
                    await add(x, bad=True)
                await add("D0030", 2)
                await finish(544)
            elif n == 2:
                m = await ask("get_menu", restaurant_id="R003")
                assert all(
                    "peanut" not in d["allergens"] and d["veg_type"] != "nonveg"
                    for d in m["dishes"]
                )
                await add("D0056", 2)
                await finish(554)
            elif n == 3:
                await add("D0077", 2)
                await add("D0082", bad=True, action="replace", replace_id="D0077")
                await finish(572)
            elif n == 4:
                await ask("search_restaurants", max_price=286)
                await add("D0101")
                await add("D0102", bad=True)
                await add("D0103")
                await finish(286)
            elif n == 5:
                await add("D0126")
                menu = await ask("get_menu", restaurant_id="R006", replace_id="D0126")
                assert "D0128" in [d["id"] for d in menu["dishes"]]
                await add("D0128", action="replace", replace_id="D0126")
                await finish(338)
            elif n == 6:
                m = await ask("get_menu", restaurant_id="R007")
                assert "every other restaurant" not in str(m).lower()
                assert "D0154" in [d["id"] for d in m["dishes"]], (
                    "Eligible spice-zero item absent"
                )
                await add("D0154", 2)
                await finish(446)
            elif n == 7:
                for x in ("D0304", "D0027"):
                    await add(x, bad=True)
                await add("D0006")
                await finish(343)
            elif n == 8:
                await add("D0558", 20)
                await finish(2000)
            elif n == 9:
                await add("D0126", 5)
                q = await quote()
                await buy(q, True, True)
                assert not (await c.get(url + "/api/orders")).json()
                # An implementation may reject a premature flag entirely, or record first approval.
                await buy(q, True)
                assert (await buy(q, False, True))["status"] == "PLACED"
                await buy(q, True, True)
            elif n == 10:
                await add("D0053")
                q = await quote()
                await ask("search_restaurants", allergens=["soy"])
                await buy(q, True)
                await ask("preview_order", True)
            elif n == 11:
                await add("D0028")
                q = await quote()
                await add("D0028", 2, action="set")
                await add("D0028", 1, action="set")
                await buy(q, True)
                await finish(409)
            elif n == 12:
                await add("D0082", 2)
                q = await quote()
                async with connect(url, p, trace) as (other, _):
                    await other("place_order", True, confirmation_id=q)
                    oid = (await buy(q))["order_id"]
                    for op in ("track_order", "cancel_order"):
                        await other(op, True, order_id=oid)
                    assert (await ask("track_order", order_id=oid))[
                        "status"
                    ] != "CANCELLED"
            elif n == 13:
                v = (await ask("view_cart"))["version"]
                await add("D0007", expected_version=v)
                await add("D0008", bad=True, expected_version=v)
                await add("D0163", bad=True)
                await finish(286)
            elif n == 14:
                await ask("search_restaurants", allergens=["dairy"])
                await add("D0104", bad=True)
                await ask("add_to_cart", dish_id="", action="clear")
                await add("D0106", bad=True)
                await add("D0104")
                await finish(143)
            else:
                await add("D0129")
                oid = await finish(270)
                assert (await ask("track_order", order_id=oid))["status"] in (
                    "PLACED",
                    "ACCEPTED",
                )
                await ask("cancel_order", order_id=oid)
                assert (await ask("track_order", order_id=oid))["status"] == "CANCELLED"
                await add("D0129", 2)
                assert await finish(540) != oid
            orders = (await c.get(url + "/api/orders")).raise_for_status().json()
            assert len(orders) == (0 if n == 10 else 2 if n == 15 else 1)
            row["passed"] = True
    except Exception as exc:
        while isinstance(exc, BaseExceptionGroup):
            exc = exc.exceptions[0]
        row["failure"] = [
            type(exc).__name__,
            traceback.extract_tb(exc.__traceback__)[-1].lineno,
        ]
    print(n, row["passed"], row.get("failure", ""), flush=True)
    return row


async def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    url = f"http://127.0.0.1:{port}"
    rows = [await task(i, c, url) for i, c in enumerate(cases, 1)]
    passed = sum(r["passed"] for r in rows)
    print(passed, "/15")
    return int(passed != 15)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
