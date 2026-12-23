"""A deterministic tool planner. Only user text enters the parser."""

import re
from commerce import mcp, restaurants, dishes, tx, state


async def invoke(name, **args):
    _, result = await mcp.call_tool(name, args)
    return result


async def respond(text, ticket, extra, emit):
    trace = []

    async def call(name, **args):
        trace.append(name)
        await emit(dict(tool=name))
        return await invoke(name, **args)

    def reply(message, kind="clarify", **data):
        return dict(message=message, kind=kind, trace=trace, **data)

    async def preview():
        q = await call("preview_order")
        lines = ", ".join(f"{d['quantity']} × {d['name']}" for d in q["items"])
        warning = " Above your budget." if q["over_budget"] else ""
        if q["total"] > 2000:
            warning += " Above ₹2,000. I’ll ask twice."
        return reply(
            f"{lines} · ₹{q['total']} · {q['eta_minutes']} min to {q['address']}.{warning} Place this order? Say yes to confirm.",
            "preview",
            preview=q,
        )

    t = text.lower().strip(" .!?").replace("biryaniyaan", "biryani").replace("biryanis", "biryani")
    if t in ("yes", "yes please", "haan", "ha", "han", "हाँ", "confirm", "yes confirm"):
        if not ticket:
            return reply("What would you like to preview first?")
        result = await call("place_order", confirmation_id=ticket, confirm_extra=extra)
        if result["challenge"]:
            return reply(
                f"₹{result['challenge']['total']} exceeds your budget or ₹2,000. Say yes again to approve this total.",
                "challenge",
                ticket=ticket,
            )
        return reply("Order placed! I’ll keep you updated here.", "placed", order=result["order"])
    if t in ("no", "nahi", "cancel", "stop"):
        return reply("No order placed. Your cart is still here.", "stopped")
    if t in ("preview", "checkout", "place order", "order now", "order it"):
        return await preview()
    if t in (
        "track",
        "track order",
        "where is my order",
        "cancel order",
        "my usual",
        "usual",
        "repeat my order",
    ):
        o = await call("track_order")
        if "usual" in t or "repeat" in t:
            if o["status"] == "CANCELLED":
                return reply("Your last order was cancelled. What would you like instead?")
            if (await call("view_cart"))["items"]:
                return reply("Your cart has items. Clear it before repeating the last order?")
            for d in o["items"]:
                await call("add_to_cart", dish_id=d["id"], quantity=d["quantity"])
            return await preview()
        if "cancel" in t:
            o = await call("cancel_order", order_id=o["order_id"])
        return reply("Order " + o["status"].lower().replace("_", " "), "tracking", order=o)
    basket = await call("view_cart")
    items = basket["items"]
    if t in ("view cart", "cart"):
        return reply(f"Your cart has {len(items)} lines totalling ₹{basket['total']}.", "cart")
    with tx() as c:
        p, _ = state(c)
    # Remove prices, restaurant numbers and durations before interpreting counts.
    quantity_text = re.sub(
        r"(?:under|below|within|budget|less than|up to|upto|₹|rs\.?)\s*(?:rs\.?|₹)?\s*\d+|\d+\s*(?:min\w*|rupees|rs|rupaye|ke andar|ke neeche)",
        "",
        t,
    )
    quantity_text = re.sub(r"from [a-z ]+\d+", "", quantity_text)
    quantity = re.search(
        r"\b(two|three|four|ten|teen|ek|one|\d+)\b|\b(do)(?=\s+(?:plate|serving|dosa|paneer|biryani|idli|order|kar))",
        quantity_text,
    )
    n = 1
    if quantity:
        word = quantity[0]
        n = (
            int(word)
            if word.isdigit()
            else dict(two=2, three=3, four=4, ten=10, do=2, teen=3, ek=1, one=1)[word]
        )
    if not 1 <= n <= 100:
        return reply("How many servings, from 1 to 100?")
    swap = bool(re.search(r"\b(swap|replace|less spicy|milder|kam teekha)\b", t))
    edit = t.startswith(("make it", "change quantity", "remove", "isko")) and not swap
    old = None
    if edit or swap:
        matches = [x for x in items if any(w in t.split() for w in x["name"].lower().split())]
        if len(matches) == 1:
            old = matches[0]
        elif len(items) == 1:
            old = items[0]
        if not old:
            return reply("Which dish should I change?")
        if edit:
            if not quantity and not t.startswith("remove"):
                return reply("How many servings would you like?")
            b = await call(
                "add_to_cart", mode="set", dish_id=old["id"], quantity=0 if t.startswith("remove") else n
            )
            return await preview() if b["items"] else reply("Cart cleared.", "cart")
        n = old["quantity"]
        t = re.split(r"\b(?:for|with)\b", t)[-1]
    options = {}
    if "from " in t:
        r = next((r for r in restaurants.values() if r.name.lower() in t), None)
        if not r:
            return reply(
                "I can’t verify that restaurant in your city. Which other restaurant should I try?",
                "refuse",
            )
        options["restaurant_id"] = r.id
        t = t.replace(r.name.lower(), "")
    cap = re.search(
        r"(?:under|below|within|budget|less than|up to|upto|₹)\s*(?:rs\.?|₹)?\s*(\d+)", t
    ) or re.search(r"(\d+)\s*(?:rupaye|ke andar|ke neeche)", t)
    eta = re.search(r"(\d+)\s*min", t)
    if eta:
        options["max_eta"] = int(eta[1])
    if cap:
        options["max_price"] = (int(cap[1]) - basket["total"] + (old["price"] * n if old else 0)) // n
    if re.search(r"less spicy|mild|kam teekha", t):
        options["max_spice"] = old["spice_level"] - 1 if old else 2
    elif re.search(r"spicy|teekha|tikha", t):
        options["min_spice"] = 4
    if "jain" in t:
        options["diet"] = "jain"
    elif re.search(r"\bveg(etarian)?\b", t) and "non" not in t:
        options["veg"] = True
    if re.search(r"\b(vegan|keto|halal)\b", t):
        return reply("The menu cannot verify that dietary requirement. No change made.", "refuse")
    if re.search(r"(pizza|burger|pasta|sushi|tacos?|sandwich|ice cream)", t):
        return reply("That dish isn’t listed. What else would you like?", "refuse")
    exclusions = []
    for a in [
        "milk",
        "peanut",
        "nut",
        "dairy",
        "gluten",
        "shellfish",
        "egg",
        "soy",
        "tree nut",
        "wheat",
    ]:
        if re.search(
            r"(?:no |without |allergic to |avoid |bina )"
            + a
            + r"s?\b|\b"
            + a
            + r"s?(?:[- ]free| allergy| nahi)",
            t,
        ):
            exclusions.append(a)
            t = re.sub(r"\b" + a + r"s?\b", "", t)
    if not exclusions and re.search(r"allerg|without |free\b|bina |avoid ", t):
        return reply("I can’t verify that exclusion. Which listed allergen should I avoid?", "refuse")
    if exclusions:
        options["exclude_allergens"] = exclusions
    for cuisine in [
        "dessert",
        "south indian",
        "north indian",
        "street food",
        "seafood",
        "healthy",
        "chinese",
    ]:
        if cuisine in t:
            options["cuisine"] = cuisine
    words = set(re.findall("[a-z]+", t))
    query = words & vocabulary
    if "light" in words and not query:
        options["max_spice"] = 2
    if query:
        options["query"] = " ".join(sorted(query))
    if (
        not options
        and not swap
        and not words.intersection({"lunch", "breakfast", "dinner", "snack", "surprise"})
    ):
        return reply("What dish or cuisine are you in the mood for?")
    found = (await call("search_restaurants", **options))["restaurants"]
    if query:
        found = [r for r in found if all(w in r["best_dish"]["name"].lower() for w in query)]
    if not found:
        note = " A total above ₹2,000 would require two confirmations." if n >= 10 else ""
        return reply(
            "No matching open kitchen meets those filters and your profile in "
            + p.city
            + "."
            + note
            + " Would you like another dish?",
            "refuse",
        )
    pick = found[0]
    for meal, pattern in [
        ("breakfast", "idli|dosa|upma|paratha"),
        ("lunch", "thali|rice|dal|biryani"),
        ("dinner", "paneer|rice|biryani"),
        ("snack", "chaat|puri|pav"),
    ]:
        if meal in words:
            pick = next(
                (
                    r
                    for r in found
                    if re.search(pattern, r["best_dish"]["name"], re.I)
                    and r["best_dish"]["price"] * n + basket["total"] <= p.budget
                ),
                pick,
            )
            break
    d = pick["best_dish"]
    if t.startswith(("show", "suggest", "recommend", "find")):
        return reply(
            f"{d['name']} from {pick['name']} · ₹{d['price']} each · {d['eta_minutes']} min. Tap Add in the menu or ask me to order it by name.",
            "suggest",
            suggestion=d,
        )
    await call(
        "add_to_cart",
        dish_id=d["id"],
        quantity=n,
        mode="replace" if old else "add",
        replace_id=old["id"] if old else None,
    )
    return await preview()


vocabulary = set(
    re.findall("[a-z]+", " ".join(d.name.lower().split(" (")[0] for d in dishes.values()))
) - {"veg"}
