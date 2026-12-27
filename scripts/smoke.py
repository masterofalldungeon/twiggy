"""Exercise all eight remote tools with the official MCP client."""

import asyncio
import sys

import httpx2
from mcp.client import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def run(url):
    async with httpx2.AsyncClient(timeout=30) as client:
        response = await client.post(
            url + "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 500,
            },
        )
        client.headers["Authorization"] = (
            "Bearer " + response.raise_for_status().json()["token"]
        )
        async with (
            streamable_http_client(url + "/mcp", http_client=client) as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert {t.name for t in tools} == {
                "search_restaurants",
                "get_menu",
                "add_to_cart",
                "view_cart",
                "preview_order",
                "place_order",
                "track_order",
                "cancel_order",
            }
            assert all(t.output_schema and t.input_schema for t in tools)

            async def call(name, fail=False, **arguments):
                r = await session.call_tool(name, arguments)
                assert r.is_error == fail, (name, r.content)
                print(name, "rejected as expected" if fail else "OK")
                return r.structured_content

            results = await call(
                "search_restaurants", max_total=299, min_spice=4, max_eta_minutes=30
            )
            restaurant = results["restaurants"][0]
            dish = restaurant["dishes"][0]
            assert dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
            menu = await call("get_menu", restaurant_id=restaurant["restaurant_id"])
            assert dish in menu["dishes"]
            cart = await call("add_to_cart", dish_id=dish["dish_id"])
            assert cart == await call("view_cart") and cart["total"] < 300
            await call("place_order", True)
            await call("place_order", True, confirmation_id="invalid")
            quote = await call("preview_order")
            assert quote["items"] == cart["items"]
            # The test acts as a consenting user for this exact simulated order.
            order = await call("place_order", confirmation_id=quote["confirmation_id"])
            assert order["items"] == cart["items"]
            await call("track_order", order_id=order["order_id"])
            cancelled = await call("cancel_order", order_id=order["order_id"])
            assert cancelled["status"] == "CANCELLED"
            await call("place_order", True, confirmation_id=quote["confirmation_id"])


if __name__ == "__main__":
    asyncio.run(
        run((sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/"))
    )
