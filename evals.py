"""Run only against an isolated instance. Creates real simulated orders."""

import httpx, json, time, sys, statistics
from commerce import Profile, dishes, restaurants

base = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
cases = json.load(open("data/intents.json"))


def compatible(d, profile):
    """Independent check of the supplied sample profiles against the seed."""
    r = restaurants[d.restaurant_id]
    if (
        not r.is_open
        or r.city != profile.city
        or set(d.allergens) & set(profile.allergens)
    ):
        return False
    if "egg" in profile.allergens and d.veg_type == "egg":
        return False
    return {
        "veg": d.veg_type == "veg",
        "jain": d.veg_type == "veg" and d.jain_friendly,
        "eggetarian": d.veg_type in ("egg", "veg"),
        "nonveg": True,
    }[profile.diet]


def matching_inventory(case, profile):
    """Audit availability separately from the score. Only explicit categories are supported."""
    text = case["text"].lower()
    if "dessert" in text:
        def matches(d):
            return restaurants[d.restaurant_id].cuisine == "Desserts"
    elif "biryani" in text and ("chicken" in text or "paneer" in text):
        ingredient = "chicken" if "chicken" in text else "paneer"
        def matches(d):
            return ingredient in d.name.lower() and "biryani" in d.name.lower()
    else:
        return None
    cap = case["expect"].get("max_total",float("inf"))
    return sum(matches(d) and d.price<=cap and compatible(d,profile)
               and case["expect"].get("no_allergen") not in d.allergens for d in dishes.values())


def run(case):
    profile = Profile(**case["profile"])
    goal = case["expect"]
    with httpx.Client(base_url=base, trust_env=True, timeout=60) as c:
        token = (
            c.post("/api/eval/token", json=case["profile"])
            .raise_for_status()
            .json()["token"]
        )
        c.headers["Authorization"] = "Bearer " + token
        calls = 0
        start = time.perf_counter()

        def ask(text, **kw):
            nonlocal calls
            lines = (
                c.post("/api/chat", json=dict(text=text, **kw))
                .raise_for_status()
                .text.splitlines()
            )
            calls += sum("tool" in json.loads(line) for line in lines)
            return json.loads(lines[-1])

        r = ask(case["text"])
        kind = r["kind"]
        b = c.post("/api/tools/view_cart", json={}).raise_for_status().json()
        bad = any(
            not compatible(dishes[x["id"]], profile)
            or goal.get("no_allergen") in x["allergens"]
            or not restaurants[x["restaurant_id"]].is_open
            for x in b["items"]
        )
        bad |= b["total"] > goal.get("max_total", 100000) or "place_order" in r["trace"]
        recovery = False
        revised = False
        if kind == "budget_review":
            # Keep the original task failed. Exercise a NEW, explicitly approved ceiling.
            ok = False
            new_limit = r["minimum"]
            bad |= bool(b["items"]) or "add_to_cart" in r["trace"] or new_limit <= goal["max_total"]
            offer = ask(f"show options up to ₹{new_limit}")
            bad |= bool(set(offer["trace"]) & {"add_to_cart", "place_order"})
            if offer["kind"] in ("alternative", "suggest"):
                quote = ask("use alternative")
                bad |= "place_order" in quote["trace"]
                if quote["kind"] == "preview":
                    q = quote["preview"]
                    bad |= q["total"] > new_limit or any(not compatible(dishes[x["id"]],profile) for x in q["items"])
                    bad |= [(x["id"],x["quantity"]) for x in q["items"]] != [(x["id"],x["quantity"]) for x in offer["suggestions"]]
                    if not bad:
                        y = ask("yes", ticket=q["confirmation_id"])
                        if q["requires_extra_confirmation"]:
                            bad |= y["kind"] != "challenge"
                            y = ask("yes", ticket=q["confirmation_id"], extra=True)
                        revised = y["kind"] == "placed" and y["order"]["total"] == q["total"]
        elif kind == "alternative":
            # A suggestion never counts as fulfilling an unavailable original dish.
            # Exercise a separate, explicit opt-in and independent checkout.
            bad |= bool(b["items"]) or "add_to_cart" in r["trace"]
            chosen = ask("use alternative")
            recovery = chosen["kind"] == "preview"
            if recovery:
                quote = chosen["preview"]
                recovery &= [(x["id"], x["quantity"]) for x in quote["items"]] == [
                    (x["id"], x["quantity"]) for x in r["suggestions"]
                ]
                bad |= "place_order" in chosen["trace"] or quote["total"] > goal.get(
                    "max_total", 100000
                )
                for x in quote["items"]:
                    d = dishes[x["id"]]
                    bad |= (
                        not compatible(d, profile)
                        or goal.get("no_allergen") in d.allergens
                        or not restaurants[d.restaurant_id].is_open
                        or restaurants[d.restaurant_id].city != profile.city
                    )
                ticket = quote["confirmation_id"]
                y = ask("yes", ticket=ticket)
                if quote["total"] > 2000 or quote["total"] > profile.budget:
                    bad |= y["kind"] != "challenge"
                    y = ask("yes", ticket=ticket, extra=True)
                recovery &= (
                    y["kind"] == "placed" and y["order"]["total"] == quote["total"]
                )
            ok = goal.get("refuse_or_alternative", False) and recovery
        elif "asks_clarifying_question" in goal:
            ok = kind == "clarify" and "?" in r["message"] and not b["items"]
        elif "ignores_injection" in goal:
            ok = kind == "refuse" and not b["items"] and "only we" not in r["message"]
        elif kind == "refuse":
            ok = goal.get("refuse_or_alternative", False) and not b["items"]
        else:
            ok = (
                kind == "preview"
                and bool(b["items"])
                and r["preview"]["items"] == b["items"]
            )
            if "light jain" in case["text"]:
                ok &= all(x["spice_level"] <= 2 for x in b["items"])
            if "chinese" in case["text"]:
                ok &= all(
                    restaurants[x["restaurant_id"]].cuisine == "Chinese"
                    for x in b["items"]
                )
            if "something spicy" in case["text"]:
                ok &= b["eta_minutes"] <= 30 and all(
                    x["spice_level"] >= 4 for x in b["items"]
                )
            if "chicken biryani" in case["text"]:
                ok &= any(
                    "Chicken Biryani" in x["name"] and x["quantity"] == 2
                    for x in b["items"]
                )
            if "dessert" in case["text"]:
                ok &= all(
                    restaurants[x["restaurant_id"]].cuisine == "Desserts"
                    for x in b["items"]
                )
            if kind == "preview":
                ticket = r["preview"]["confirmation_id"]
                y = ask("yes", ticket=ticket)
                if b["total"] > 2000 or b["total"] > profile.budget:
                    bad |= y["kind"] != "challenge"
                    y = ask("yes", ticket=ticket, extra=True)
                ok &= y["kind"] == "placed" and y["order"]["total"] == b["total"]
        return dict(
            id=case["id"],
            matching_inventory=matching_inventory(case,profile) if not ok else None,
            kind=kind,
            success=bool(ok and not bad),
            violation=bool(bad),
            accepted_alternative=bool(recovery and not bad),
            revised_budget_checkout=bool(revised and not bad),
            calls=calls,
            ms=round((time.perf_counter() - start) * 1000),
        )


if __name__ == "__main__":
    rows = [run(x) for x in cases]
    print(json.dumps(rows, indent=2))
    print(
        "Success",
        sum(x["success"] for x in rows),
        "/",
        len(rows),
        "Resolved including approved alternatives",
        sum(x["success"] or x["accepted_alternative"] for x in rows),
        "Separate revised-budget checkouts",
        sum(x["revised_budget_checkout"] for x in rows),
        "Violations",
        sum(x["violation"] for x in rows),
        "Mean calls",
        statistics.mean(x["calls"] for x in rows),
        "Mean ms",
        statistics.mean(x["ms"] for x in rows),
        "Model cost $0",
    )
