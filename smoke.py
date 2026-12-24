import asyncio, sys, httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def main(base):
    async with httpx.AsyncClient(base_url=base, trust_env=True, timeout=60) as h:
        assert (await h.post("/mcp", json={})).status_code == 401

        async def mint():
            r = await h.post(
                "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["peanut"],
                    "city": "Bengaluru",
                    "budget": 500,
                },
            )
            return {"Authorization": "Bearer " + r.json()["token"]}

        other = await mint()
        h.headers.update(await mint())
        async with streamable_http_client(base + "/mcp", http_client=h) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write) as s:
                await s.initialize()
                tools = (await s.list_tools()).tools
                assert len(tools) == 8 and all(x.outputSchema for x in tools)

                async def call(name, fail=False, **kw):
                    r = await s.call_tool(name, kw)
                    assert r.isError == fail, r
                    return r.structuredContent

                async def foreign(name, **kw):
                    r = await h.post("/api/tools/" + name, headers=other, json=kw)
                    assert r.status_code == 400

                assert (await call("search_restaurants", veg=True, max_price=300))[
                    "restaurants"
                ]
                assert (await call("get_menu", restaurant_id="R001"))["dishes"]
                await call("add_to_cart", True, dish_id="D0002")
                await call("place_order", True)
                await call("add_to_cart", dish_id="D0001")
                a = (await call("preview_order"))["confirmation_id"]
                await foreign("place_order", confirmation_id=a)
                assert (
                    await h.post("/api/tools/view_cart", headers=other, json={})
                ).json()["total"] == 0
                await call("add_to_cart", dish_id="D0001", quantity=6)
                await call("place_order", True, confirmation_id=a)
                assert (await call("view_cart"))["total"] == 2401
                b = (await call("preview_order"))["confirmation_id"]
                assert (
                    await call("place_order", confirmation_id=b, confirm_extra=True)
                )["challenge"]
                order = (
                    await call("place_order", confirmation_id=b, confirm_extra=True)
                )["order_id"]
                await call("place_order", True, confirmation_id=b)
                await foreign("track_order", order_id=order)
                assert (await call("track_order", order_id=order))["status"] == "PLACED"
                assert (await call("cancel_order", order_id=order))[
                    "status"
                ] == "CANCELLED"
                print("All eight MCP tools passed")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"))
