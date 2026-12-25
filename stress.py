"""Local-only load test. Run against a disposable server on port 8000."""
import asyncio
import statistics
import sys
import time
import httpx


async def main(users):
    timings = []
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000/api/",
                                 trust_env=False, timeout=30) as client:
        async def check(i):
            async def post(path, data, headers=None):
                start = time.perf_counter()
                response = await client.post(path, json=data, headers=headers)
                timings.append((time.perf_counter() - start) * 1000)
                return response.raise_for_status().json()

            session = await post("eval/token", {"diet":"veg", "allergens":["peanut"]})
            auth = {"Authorization": "Bearer " + session["token"]}
            result = await post("tools/search_restaurants", {"query":"dosa"}, auth)
            assert result["restaurants"]
            await post("tools/add_to_cart", {"dish_id":"D0001", "quantity":i}, auth)
            quote = await post("tools/preview_order", {}, auth)
            cart = await post("tools/view_cart", {}, auth)
            assert cart["total"] == quote["total"] == 343 * i
            assert cart["items"][0]["quantity"] == i
            assert quote["confirmation_id"]
            return quote["confirmation_id"]

        keys = await asyncio.gather(*(check(i+1) for i in range(users)))
        assert len(set(keys)) == users
        print(f"{users} sessions, {len(timings)} requests, median {statistics.median(timings):.1f} ms, "
              f"p95 {sorted(timings)[int(.95 * len(timings))-1]:.1f} ms, all carts isolated")


if __name__ == "__main__":
    users = int(sys.argv[1]) if len(sys.argv)>1 else 100
    if not 1 <= users <= 100:
        raise SystemExit("Choose 1 to 100 sessions")
    asyncio.run(main(users))
