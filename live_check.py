"""Bounded read check on the Twiggy demo. No purchases. Stop on errors or slow waves."""
import asyncio
import math
import time
import statistics
import httpx

BASE = "https://twiggy-genie-phi-gules.vercel.app"


async def main():
    async with httpx.AsyncClient(base_url=BASE, timeout=12, limits=httpx.Limits(max_connections=10)) as client:
        accounts = []
        timings = []
        async def check(i):
            city, auth = accounts[i % len(accounts)]
            clock = time.perf_counter()
            if i % 2:
                r = await client.get("/api/home", headers=auth)
                data = r.raise_for_status().json()
                assert data["profile"]["city"] == city and not data["cart"]["items"]
            else:
                r = await client.post("/api/tools/search_restaurants", headers=auth,json={"veg":True})
                rows = r.raise_for_status().json()["restaurants"]
                assert rows and all(x["city"]==city and x["best_dish"]["veg_type"]=="veg" for x in rows)
            return (time.perf_counter()-clock)*1000

        try:
            for city in ("Bengaluru","Pune","Mumbai","Delhi","Chennai"):
                r = await client.post("/api/eval/token",json={"city":city,"diet":"veg"})
                accounts.append((city,{"Authorization":"Bearer "+r.raise_for_status().json()["token"]}))
            for n in [2,3,5]+[10]*9:
                batch = await asyncio.gather(*(check(len(timings)+i) for i in range(n)),return_exceptions=True)
                if any(isinstance(x,Exception) for x in batch):
                    raise RuntimeError("Stopped after failed request or validation")
                timings.extend(batch)
                print(len(timings),"reads, peak wave",n,"max ms",round(max(batch)),flush=True)
                if max(batch)>6000:
                    raise RuntimeError("Latency threshold exceeded")
                await asyncio.sleep(1)
            print("Median ms",round(statistics.median(timings)),"p95 ms",round(sorted(timings)[math.ceil(.95*len(timings))-1]))
        finally:
            for _,auth in accounts:
                await client.post("/api/logout",json={},headers=auth)


if __name__=="__main__":
    asyncio.run(main())
