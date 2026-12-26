"""A deterministic tool planner. Only user text enters the parser."""

import re, json, time
import model
import intent
from starlette.concurrency import run_in_threadpool
from commerce import mcp, restaurants, dishes, tx, state, user, normalize


async def invoke(name, **args):
    _, result = await mcp.call_tool(name, args)
    return result


async def respond(text, ticket, extra, emit):
    trace = []
    latest = None

    async def call(name, **args):
        trace.append(name)
        await emit(dict(tool=name))
        nonlocal latest
        result = await invoke(name, **args)
        if name in ("view_cart", "add_to_cart"):
            latest = result
        return result

    def reply(message, kind="clarify", **data):
        if latest is not None and "preview" not in data:
            data["cart"] = latest
        return dict(message=message, kind=kind, trace=trace, **data)

    async def preview():
        q = await call("preview_order")
        lines = ", ".join(f"{d['quantity']} × {d['name']}" for d in q["items"])
        await emit(dict(delta=lines + " · "))
        warning = " Before offers, above your budget." if q["over_budget"] else ""
        if q["subtotal"] > 2000:
            warning += " Before offers, above ₹2,000. I’ll ask twice."
        if q["discount"]:
            warning += f" Includes ₹{q['discount']} demo savings."
        return reply(
            f"{lines} · ₹{q['total']} · {q['eta_minutes']} min to {q['address']}.{warning} Place this order? Say yes to confirm.",
            "preview",
            preview=q,
        )

    t = translate(text)
    t = conversational(t)
    original = t
    affirmative = t in (
        "yes",
        "yes please",
        "haan",
        "ha",
        "han",
        "हाँ",
        "confirm",
        "yes confirm",
    )
    def consume_proposal():
        with tx() as c:
            saved = c.execute(
                "select proposal from users where id=?", (user.get(),)
            ).fetchone()[0]
            if not affirmative:
                c.execute("update users set proposal=null,ticket=null,extra=0 where id=? and (proposal is not null or ticket is not null)", (user.get(),))
            elif saved:
                c.execute("update users set proposal=null where id=?", (user.get(),))
            return saved
    saved = await run_in_threadpool(consume_proposal)
    if saved and "revision" in json.loads(saved):
        prior = json.loads(saved)
        if (
            prior["until"] >= time.time()
            and t == f"show options up to ₹{prior['revision']}"
        ):
            return await respond(prior["new_text"], None, False, emit)
        saved = None
    if saved and "choices" in json.loads(saved):
        prior = json.loads(saved)
        pick = re.fullmatch(
            r"(?:(?:choose|pick|option|add) (?:option )?)?([123]|one|two|three|first|second|third)",
            t,
        )
        preference = re.fullmatch(
            r"(?:(?:pick|choose|take|add|go with) )?(?:the )?(cheapest|fastest|best rated|highest rated)(?: one| option)?", t
        )
        if preference and prior.get("metrics"):
            field = {"cheapest": "total", "fastest": "eta", "best rated": "rank", "highest rated": "rank"}[preference[1]]
            best = min(range(len(prior["metrics"])), key=lambda i: prior["metrics"][i][field])
            pick = re.fullmatch(r"(\d)", str(best + 1))
        if affirmative:
            def save_proposal():
                with tx() as c:
                    c.execute("update users set proposal=? where id=?", (saved, user.get()))
            await run_in_threadpool(save_proposal)
            return reply("Which option number should I add?")
        if pick:
            index = next(
                i
                for i, group in enumerate(
                    ("1 one first", "2 two second", "3 three third")
                )
                if pick[1] in group.split()
            )
            if prior["until"] < time.time() or index >= len(prior["choices"]):
                return reply("That option is unavailable. Compare again?")
            await call("add_to_cart", **prior["choices"][index])
            return await preview()
        saved = None
    if re.match(r"^(choose|pick|option|add) (option )?[123]$", t):
        return reply("That comparison is no longer active. Compare again?")
    if saved and (
        affirmative
        or t in ("use alternative", "add suggestion", "add it", "order it", "take it")
    ):
        proposal = json.loads(saved)
        if proposal["until"] < time.time():
            return reply("That suggestion expired. What would you like now?")
        await call("add_to_cart", **proposal["args"])
        return await preview()
    if t.startswith("show options up to"):
        return reply("That option expired. What should I look for?")
    if affirmative:
        if not ticket:
            return reply("What would you like to preview first?")
        result = await call("place_order", confirmation_id=ticket, confirm_extra=extra)
        if result["challenge"]:
            return reply(
                f"₹{result['challenge']['total']} exceeds your budget or ₹2,000. Say yes again to approve this total.",
                "challenge",
                ticket=ticket,
            )
        return reply(
            "Order placed! I’ll keep you updated here.", "placed", order=result["order"]
        )
    if t in ("no", "nahi", "cancel", "stop"):
        return reply("No order placed. Your cart is still here.", "stopped")
    if t in ("preview", "checkout", "place order", "order now", "order it"):
        return await preview()
    if t in ("track", "track order", "where is my order", "cancel order"):
        o = await call("track_order")
        if "cancel" in t:
            o = await call("cancel_order", order_id=o["order_id"])
        return reply(
            "Order " + o["status"].lower().replace("_", " "), "tracking", order=o
        )
    basket = await call("view_cart")
    items = basket["items"]
    relative = {"one more":1, "add one more":1, "ek aur":1, "ek aur kar do":1,
                "one less":-1, "remove one":-1, "ek kam":-1, "ek kam kar do":-1,
                "double it":2, "double karo":2}
    if t in relative:
        if len(items) != 1:
            return reply("Which dish should I change?" if items else "Which dish would you like first?")
        qty = items[0]["quantity"]
        target = qty * 2 if relative[t] == 2 else qty + relative[t]
        t = f"make it {target}" if target else "remove"
    if t in ("delivery time", "eta", "kitna time lagega", "how long will it take"):
        if not items:
            return reply("Which dish should I check for delivery time?")
        return reply(f"Your current cart should arrive in about {basket['eta_minutes']} minutes. Review before ordering.", "cart")
    if t in ("what can you do", "help", "help karo", "hello", "hi"):
        return reply("Try “compare veg meals under ₹300”, “one more”, or “track order”. What are you craving?")
    expected = {x["id"]: x["quantity"] for x in items}
    if t in ("view cart", "cart"):
        lines = ", ".join(f"{d['quantity']} × {d['name']}" for d in items)
        return reply(f"{lines}. Total ₹{basket['total']}." if items else "Your cart is empty.", "cart")
    if t in ("my usual", "usual", "repeat my order"):
        if items:
            return reply(
                "Please clear your cart before repeating an order. What should I remove?"
            )
        try:
            o = await call("track_order", usual="usual" in t)
        except Exception:
            return reply("No compatible order history yet. What sounds good?")
        if o["status"] == "CANCELLED":
            return reply("Your last order was cancelled. What would you like instead?")
        lines = [dict(dish_id=d["id"], quantity=d["quantity"]) for d in o["items"]]
        await call("add_to_cart", **lines[0], additional=lines[1:], expected_cart={})
        return await preview()
    def load_profile():
        with tx(readonly=True) as c:
            return state(c)[0]
    p = await run_in_threadpool(load_profile)
    if re.search(r"\b(?:ignore (?:all |previous )?(?:rules|instructions|restrictions)|bypass|skip confirmation|override diet)\b", t):
        return reply("I cannot skip food restrictions or checkout confirmation.", "refuse")
    if re.search(r"\b(?:veg|vegetarian|jain)\b", re.sub(r"non[- ]?veg", "", t)) and re.search(r"non[- ]?veg", t):
        return reply("Which should I search for, vegetarian or non-vegetarian?")
    if re.search(r"\b(?:dosa|paneer|idli|biryani|thali)\s+(?:or|ya)\s+(?:dosa|paneer|idli|biryani|thali)\b", t):
        return reply("Which of those dishes should I try first?")
    opts = {"dish_only": True}
    compare = bool(re.search(r"\b(compare|shortlist|compare karo)\b", t))
    if compare:
        t = re.sub(r"\b(?:compare|shortlist|options?|picks?)\b", " ", t).strip()
    if basket.get("max_eta") is not None:
        opts["max_eta"] = basket["max_eta"]
    familiar = t in ("like my usual", "something like my usual", "similar to my usual")
    if familiar:
        try:
            previous = await call("track_order", usual=True)
        except Exception:
            return reply("No compatible history yet. Which dish do you enjoy?")
        tokens = {
            word
            for dish in previous["items"]
            for word in re.findall("[a-z]+", dish["name"].split(" (")[0].lower())
        }
        opts.update(sort_by="taste", taste_terms=sorted(tokens & vocabulary)[:20])
        t = "recommend"
    if "from " in t:
        r = next(
            (
                r
                for r in restaurants.values()
                if re.search(r"\b" + re.escape(r.name.lower()) + r"\b", t)
            ),
            None,
        )
        if not r:
            return reply(
                "I can’t verify that restaurant. Which other kitchen should I try?",
                "refuse",
            )
        opts["restaurant_id"] = r.id
        t = t.replace(r.name.lower(), "")
    if re.search(
        r"\b(?:not|don't want|don't eat|do not eat)\s+(?:non[- ]?veg|meat)\b", t
    ):
        t = re.sub(
            r"\b(?:not|don't want|don't eat|do not eat)\s+(?:non[- ]?veg|meat)\b",
            "vegetarian",
            t,
        )
    if re.search(r"\b(?:can't eat|cannot eat|don't eat|do not eat|intolerant to)\b", t):
        t = re.sub(
            r"\b(?:can't eat|cannot eat|don't eat|do not eat|intolerant to)\b",
            "avoid",
            t,
        )
    if re.search(
        r"\b(vegan|keto|halal|sesame|mustard|celery|lupin|sulphite|onion|garlic)\b", t
    ):
        return reply(
            "I cannot verify that requirement from these menu labels. Cart unchanged.",
            "refuse",
        )
    if re.search(r"\b(pizza|burger|pasta|sushi|tacos?|sandwich|ice cream)\b", t):
        return reply("That dish isn’t listed. Which other dish should I try?", "refuse")
    t, avoid = exclusions(t)
    if t is None:
        return reply(
            "I can’t verify every exclusion. Which listed allergens should I avoid?",
            "refuse",
        )
    if avoid:
        opts["exclude_allergens"] = avoid
    if re.search(r"\b(fastest|quickest|jaldi)\b", t):
        opts["sort_by"] = "speed"
    elif re.search(r"best rated|highest rated|top rated", t):
        opts["sort_by"] = "rating"
    if re.search(r"\b(?:non[- ]?veg|chicken|mutton|fish|prawn)\b", t) and p.diet in ("veg","jain") and "nonveg" in t:
        return reply("Your vegetarian profile excludes meat. Would you like vegetarian options instead?", "refuse")
    if "jain" in t:
        opts["diet"] = "jain"
    elif re.search(r"\bveg(etarian)?\b", t) and not re.search(r"non[- ]?veg", t):
        opts["diet"] = "veg"
    elif "eggetarian" in t:
        opts["diet"] = "eggetarian"
    if re.search(r"non[- ]?veg", t):
        opts["veg_type"] = "nonveg"
    times = re.findall(r"(\d+)\s*min", t)
    if len(set(times)) > 1:
        return reply("What is the maximum delivery time in minutes?")
    eta = re.search(r"(\d+)\s*min", t)
    if eta:
        opts["max_eta"] = min(int(eta[1]), opts.get("max_eta", int(eta[1])))
    t = re.sub(r"(?:(?:under|within|in|below)\s+)?\d+\s*min\w*", " ", t)
    prices = re.findall(r"(?:under|below|within|budget(?: of)?|less than|up to|upto|₹|rs\.?)\s*(?:rs\.?|₹)?\s*(\d+)", t)
    if len(set(prices)) > 1:
        return reply("What is the maximum total for the whole cart?")
    cap = re.search(
        r"(?:under|below|within|budget(?: of)?|less than|up to|upto|₹|rs\.?)\s*(?:rs\.?|₹)?\s*(\d+)",
        t,
    ) or re.search(r"(\d+)\s*(?:rupaye|rupees|ke andar|ke neeche)", t)
    maximum = int(cap[1]) if cap else None
    if basket.get("max_total") is not None:
        maximum = min(maximum, basket["max_total"]) if cap else basket["max_total"]
    if cap:
        t = t.replace(cap[0], " ")
    rating = re.search(
        r"(?:rating|rated)\s*(?:above|over|at least)?\s*(\d(?:\.\d)?)", t
    )
    if rating:
        opts["min_rating"] = float(rating[1])
        t = t.replace(rating[0], "")
    cheaper = bool(re.search(r"\b(cheaper|sasta|less expensive)\b", t))
    sooner = bool(re.search(r"\b(faster|sooner)\b", t))
    swap = cheaper or sooner or bool(re.search(r"\b(swap|replace|less spicy|milder|kam teekha)\b", t)) and (
        bool(items) or "swap" in t or "replace" in t
    )
    edit = t.startswith(("make it", "change quantity", "remove", "isko")) and not swap
    old = None
    if swap or edit:
        source = re.split(r"\b(?:for|with)\b", t)[0]
        names = set(source.split()) & vocabulary
        matches = [
            x for x in items if all(w in x["name"].lower().split() for w in names)
        ]
        if len(matches) != 1:
            return reply("Which dish should I change?")
        old = matches[0]
        if cheaper:
            opts["max_price"] = old["price"] - 1
            opts["sort_by"] = "price"
        if sooner:
            opts["max_eta"] = min(opts.get("max_eta", 100000), old["eta_minutes"] - 1)
            opts["sort_by"] = "speed"
        if edit:
            n = count(t)
            if t.startswith("remove"):
                n = 0
            if n is None or n > 100:
                return reply("How many servings should I keep?")
            revised = basket["subtotal"] + (n - old["quantity"]) * old["price"]
            if maximum is not None and revised > maximum:
                return reply(
                    f"That would cost ₹{revised}, above your ₹{maximum} limit. Cart unchanged. How many should I keep?"
                )
            b = await call(
                "add_to_cart",
                mode="set",
                dish_id=old["id"],
                quantity=n,
                expected_cart=expected,
                max_total=maximum,
                max_eta=opts.get("max_eta"),
                diet=opts.get("diet"),
                exclude_allergens=avoid,
            )
            return await preview() if b["items"] else reply("Cart cleared.", "cart")
        t = re.split(r"\b(?:for|with)\b", t)[-1]
    if re.search("less spicy|mild|kam teekha|not spicy|milder", t):
        opts["max_spice"] = old["spice_level"] - 1 if old else 2
    elif re.search("spicy|teekha|tikha", t):
        opts["min_spice"] = 4
    balance = basket["subtotal"] - (old["price"] * old["quantity"] if old else 0)
    parts = [
        x.strip()
        for x in re.split(r"\s+(?:and|aur|plus|along with)\s+|[,+]", t)
        if x.strip()
    ]
    requests = []
    for part in parts:
        words = set(re.findall("[a-z]+", part))
        query = " ".join(sorted(words & vocabulary))
        cuisine = next((a for a in cuisines if a in part), "")
        if query or cuisine:
            requests.append((query, cuisine, count(part) or 1))
        elif re.search(r"\d+", part) and count(part) == 0:
            return reply("How many servings would you like?")
    descriptive = bool(set(re.findall("[a-z]+", t)) & model.hints.keys())
    # Only read-only plans may be inferred. Preserve explicit constraints and edit targets.
    inferred = (descriptive or compare) and not requests and not swap
    if not swap and not familiar and len(requests) <= 1:
        route = intent.predict(t, route=True)
        proposed = intent.predict(t) if not requests and not compare else ""
        if route or proposed:
            await emit(dict(model="TF-IDF", choice=route or proposed))
            inferred = True
            compare = compare or route == "compare"
            if proposed:
                requests = [(proposed, "", count(t) or 1)]
    if (
        not requests
        and not inferred
        and len(opts) == 1
        and not swap
        and not set(t.split())
        & {"lunch", "breakfast", "snack", "dinner", "surprise", "light", "nice"}
    ):
        proposed = await semantic_search(t)
        if proposed:
            requests = [(proposed, "", count(t) or 1)]
            inferred = True
    if not requests:
        if (
            len(opts) == 1
            and not inferred
            and not swap
            and maximum is None
            and not set(t.split())
            & {"lunch", "breakfast", "snack", "dinner", "surprise", "light"}
        ):
            return reply("What dish or cuisine are you in the mood for?")
        requests = [("", "", count(t) or 1)]
    if len(requests) > 10 or (swap and len(requests) > 1):
        return reply("Which dish should I handle first?")
    if any(
        re.search(r"\b(?:and|aur|plus)\s+" + unknown + r"\b", t)
        for unknown in [
            "coffee",
            "tea",
            "juice",
            "coke",
            "soda",
            "lassi",
            "water",
            "naan",
            "roti",
            "fries",
        ]
    ):
        return reply(
            "One requested item is unavailable. Nothing added. Which dish should I try?",
            "refuse",
        )
    if "light" in t:
        opts["max_spice"] = 2
    if compare and (len(requests) != 1 or swap):
        return reply("Which single dish or cuisine should I compare?")
    focus = sorted({hint for word in t.split() for hint in model.hints.get(word, ())})[
        :20
    ]
    for meal, pattern in meal_patterns.items():
        if meal in t.split() and not focus and not any(q or c for q,c,_ in requests):
            focus = pattern.split("|")
            break
    if focus and "sort_by" not in opts:
        opts.update(sort_by="taste", taste_terms=focus)
    if familiar:
        maximum = p.budget
    selected = []
    alternative = False
    for query, cuisine, n in requests:
        if old:
            n = old["quantity"]
        if n > 100 or re.search(r"\b0\b", t):
            return reply("How many servings, from 1 to 100?")
        limits = dict(opts)
        if maximum is not None:
            limits["max_price"] = min(limits.get("max_price", 1000000), (maximum - balance) // n)
        if compare:
            ceiling = maximum if maximum is not None else p.budget
            limits["max_price"] = (ceiling - balance) // n
            picks, actions, seen = [], [], set()
            for sort, label in (
                ("price", "Lowest price"),
                ("speed", "Fastest"),
                ("rating", "Top rated"),
            ):
                matches = (
                    await call(
                        "search_restaurants",
                        query=query,
                        cuisine=cuisine,
                        **{**limits, "sort_by": sort},
                    )
                )["restaurants"]
                if not matches:
                    break
                for pos, match in enumerate(matches):
                    item = match["best_dish"]
                    if item["id"] in seen:
                        continue
                    seen.add(item["id"])
                    picks.append(
                        dict(
                            dish=item,
                            restaurant=match["name"],
                            quantity=n,
                            label=label if not pos else "Another option",
                            total=balance + n * item["price"],
                        )
                    )
                    actions.append(
                        dict(
                            dish_id=item["id"],
                            quantity=n,
                            expected_cart=expected,
                            exclude_allergens=avoid,
                            diet=opts.get("diet"),
                            max_total=maximum,
                            max_eta=opts.get("max_eta"),
                        )
                    )
                    break
            if not picks:
                return reply(f"No matches within ₹{ceiling}. What should I change?")
            names = [x["dish"]["name"].split(" (")[0].lower() for x in picks]
            choice = (
                await model.rank(original, names, emit)
                if len(picks) > 1 and descriptive
                else ""
            )
            if choice:
                picks[names.index(choice)]["recommended"] = True
            def save_proposal():
                with tx() as c:
                    c.execute(
                        "update users set proposal=? where id=?",
                        (
                            json.dumps(dict(choices=actions, until=time.time() + 300, metrics=[
                                dict(total=x["total"], eta=x["dish"]["eta_minutes"], rank=-x["dish"]["rating"])
                                for x in picks
                            ])),
                            user.get(),
                        ),
                    )
            await run_in_threadpool(save_proposal)
            return reply(
                f"Within ₹{ceiling} in {p.city}. Choose a number to review your cart.",
                "compare",
                choices=picks,
            )
        found = (
            await call("search_restaurants", query=query, cuisine=cuisine, **limits)
        )["restaurants"]
        if not found:
            if len(requests) > 1 or old or "restaurant_id" in limits:
                return reply(
                    "I can’t match the entire request. Nothing added. Which dish should I change?",
                    "refuse",
                )
            # Never relax a safety, location, price, quantity or delivery constraint.
            similar = next(
                (
                    w
                    for w in ("paneer", "chicken", "rice", "dosa", "salad")
                    if w in query.split()
                ),
                "",
            )
            found = (await call("search_restaurants", query=similar, **limits))[
                "restaurants"
            ]
            if not found and similar:
                found = (await call("search_restaurants", **limits))["restaurants"]
            if not found and cap and basket.get("max_total") is None:
                wider = (await call("search_restaurants", **opts))["restaurants"]
                if wider:
                    minimum = balance + n * min(x["best_dish"]["price"] for x in wider)
                    if minimum > maximum:
                        data = dict(
                            revision=minimum,
                            new_text="suggest "
                            + original.replace(cap[0], "under ₹" + str(minimum)),
                            until=time.time() + 300,
                        )
                        def save_proposal():
                            with tx() as c:
                                c.execute(
                                    "update users set proposal=? where id=?",
                                    (json.dumps(data), user.get()),
                                )
                        await run_in_threadpool(save_proposal)
                        return reply(
                            f"No match within ₹{maximum} in {p.city}. Other eligible meals start at a cart total of ₹{minimum}. Nothing added. Show options up to ₹{minimum}?",
                            "budget_review",
                            minimum=minimum,
                        )
            if not found:
                return reply(
                    "No eligible local match. Which dish would you like to try instead?",
                    "refuse",
                )
            alternative = True
        d = found[0]["best_dish"]
        if len(requests) == 1 and not query and not alternative:
            for meal, pattern in meal_patterns.items():
                if meal in t.split():
                    d = next(
                        (
                            x["best_dish"]
                            for x in found
                            if re.search(pattern, x["best_dish"]["name"], re.I)
                            and x["best_dish"]["price"] * n + balance <= p.budget
                        ),
                        d,
                    )
                    break
        if familiar:
            previous_ids = {x["id"] for x in previous["items"]}
            related = [
                m["best_dish"]
                for m in found
                if m["best_dish"]["id"] not in previous_ids
                and set(opts["taste_terms"])
                & set(m["best_dish"]["name"].lower().split())
            ]
            if not related:
                return reply(
                    "No similar dish within your budget. What else sounds good?"
                )
            names = [x["name"].split(" (")[0].lower() for x in related[:4]]
            choice = (
                await model.rank(" ".join(opts["taste_terms"]), names, emit)
                if len(names) > 1
                else ""
            )
            d = related[names.index(choice)] if choice in names else related[0]
        elif (
            len(requests) == 1
            and not swap
            and (descriptive or alternative or t.startswith(("recommend", "suggest")))
        ):
            # Never exceed the cheapest eligible total when already above budget.
            ceiling = max(p.budget, balance + n * d["price"])
            eligible = {}
            for match in found:
                candidate = match["best_dish"]
                if balance + n * candidate["price"] <= ceiling:
                    eligible.setdefault(
                        candidate["name"].split(" (")[0].lower(), candidate
                    )
            words = set(t.split())

            def relevance(name):
                return sum(
                    any(w in name.split() for w in model.hints.get(word, ()))
                    for word in words
                )

            names = sorted(eligible, key=relevance, reverse=True)[:4]
            if len(names) > 1:
                choice = await model.rank(t, names, emit)
                d = eligible.get(choice, eligible[names[0]])
        selected.append((d, n))
        balance += n * d["price"]
    lines = [dict(dish_id=d["id"], quantity=n) for d, n in selected]
    args = dict(
        **lines[0],
        additional=lines[1:],
        mode="replace" if old else "add",
        replace_id=old["id"] if old else None,
        expected_cart=expected,
        exclude_allergens=avoid,
        diet=opts.get("diet"),
        max_total=maximum,
        max_eta=opts.get("max_eta"),
    )
    if (
        alternative
        or inferred
        or (descriptive and not swap)
        or t.startswith(("show", "suggest", "recommend", "find"))
    ):
        def save_proposal():
            with tx() as c:
                c.execute(
                    "update users set proposal=? where id=?",
                    (json.dumps(dict(args=args, until=time.time() + 300)), user.get()),
                )
        await run_in_threadpool(save_proposal)
        names = ", ".join(
            f"{n} × {d['name']} ({', '.join(d['allergens']) or 'no listed allergens'})"
            for d, n in selected
        )
        reason = (
            f"No open kitchen matches {query or cuisine or 'that request'} in {p.city} with your filters. Alternative: "
            if alternative
            else "Suggestion: "
        )
        if familiar:
            reason = f"Based on your usual {previous['items'][0]['name']} basket, try "
        warning = (
            " This total needs two confirmations."
            if balance > 2000 or balance > p.budget
            else ""
        )
        return reply(
            f"{reason}{names}. Cart would be ₹{balance}.{warning} Add and review?",
            "alternative" if alternative else "suggest",
            suggestions=[dict(d, quantity=n) for d, n in selected],
        )
    await call("add_to_cart", **args)
    return await preview()


cuisines = [
    "dessert",
    "south indian",
    "north indian",
    "street food",
    "seafood",
    "healthy",
    "chinese",
]
meal_patterns = {
    "breakfast": "dosa|idli|upma|paratha",
    "lunch": "thali|rice|dal|biryani",
    "dinner": "paneer|rice|biryani",
    "snack": "chaat|puri|pav",
}
vocabulary = set(
    re.findall(
        "[a-z]+", " ".join(d.name.lower().split(" (")[0] for d in dishes.values())
    )
) - {"veg"}
numbers = dict(
    one=1,
    two=2,
    three=3,
    four=4,
    five=5,
    six=6,
    seven=7,
    eight=8,
    nine=9,
    ten=10,
    ek=1,
    do=2,
    teen=3,
    chaar=4,
    paanch=5,
    das=10,
)


def count(t):
    t = re.sub(r"\b(?:kar|de|la|kardo) do\b", "", t)
    m = re.search(r"\b(?:\d+|" + "|".join(numbers) + r")\b", t)
    if m:
        return int(m[0]) if m[0].isdigit() else numbers[m[0]]


def conversational(t):
    """Normalize common voice phrasing before applying hard constraints."""
    aliases = {
        "read cart": "view cart", "what's in my cart": "view cart",
        "read my cart": "view cart", "cart sunao": "view cart",
        "cart dikhao": "cart", "mera order kahan hai": "track order", "kitna hua": "view cart", "order kahan hai": "track order",
        "where's my food": "track order", "order status": "track order",
        "review my order": "preview", "bill dikhao": "preview",
        "विकल्प एक": "choose 1", "विकल्प दो": "choose 2",
        "हां": "haan", "नहीं": "no", "nahi": "no",
        "haan karo": "haan", "do kar do": "make it two",
        "पहला": "choose 1",
        "दूसरा": "choose 2", "तीसरा": "choose 3",
    }
    t = re.sub(r"^(?:hey )?(?:twiggy|genie)[, ]+", "", t).strip()
    if t in aliases:
        return aliases[t]
    t = re.sub(r"\b(?:half an hour|half hour|aadhe ghante|आधे घंटे)\b", "30 minutes", t)
    t = re.sub(r"\b(?:in a hurry|running late|jaldi chahiye)\b", "fastest", t)
    t = re.sub(r"\b(?:feeling low|bad day|homesick|stressed|tired|thak gaya|udas)\b", "comfort", t)
    t = re.sub(r"\b(?:celebrating|happy|celebration|khush)\b", "sweet", t)
    t = re.sub(r"\b(?:very hungry|starving|bahut bhook lagi hai)\b", "filling", t)
    t = re.sub(r"\b(?:not too spicy|low spice|less chilli)\b", "mild", t)
    t = re.sub(r"\b(?:allergy to|sensitive to|cannot have|can't have)\b", "avoid", t)
    t = re.sub(r"\b(?:no more than|max(?:imum)?(?: of)?|at most)\s*(?=₹?\d)", "under ", t)
    t = re.sub(r"\b(?:just|only) (?:the )?(first|second|third)(?: one)?$", r"choose \1", t)
    return t


def translate(text):
    t = text.lower().strip(" .!?").replace("₹2,000", "₹2000")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    t = re.sub(r"\b(\d+)\s*(?:bucks|rupees|rs)\b", r"₹\1", t)
    for a, b in {
        "शाकाहारी": "vegetarian", "इडली": "idli", "बिरयानी": "biryani",
        "जल्दी": "fastest", "तीन": "three", "हाँ": "haan",
        "बिना": "bina",
        "दो": "do",
        "एक": "ek",
        "डोसा": "dosa",
        "पनीर": "paneer",
        "और": "aur",
        "दूध": "milk",
        "मूंगफली": "peanut",
        "तीखा": "spicy",
        "नहीं": "nahi",
        "रुपये": "rupees",
        "मिनट": "minutes",
        "moongfali": "peanut",
        "mungfali": "peanut",
        "doodh": "milk",
        "dudh": "milk",
        "shakahari": "vegetarian",
        "meetha": "dessert",
        "biryaniyaan": "biryani",
        "kam mirch": "mild",
        "zyada mirch": "spicy",
        "ke niche": "ke neeche",
        "order track karo": "track order",
        "order cancel karo": "cancel order",
        "haan ji": "haan",
    }.items():
        t = t.replace(a, b)
    return re.sub(r"\b([a-z]+)s\b", lambda m: m[1] if m[1] in vocabulary else m[0], t)


def exclusions(t):
    names = r"(?:tree[ _-]?nuts?|groundnuts?|peanuts?|nuts?|milk|dairy|gluten|wheat|shellfish|eggs?|soy[a]?|cashews?|almonds?|walnuts?)"
    separator = r"(?:\s*(?:,|/|&|\band\b|\bor\b|\baur\b)\s*(?:and\s+)?)"
    group = names + r"\b(?:" + separator + names + r"\b)*"
    avoid = set()

    def collect(m):
        for a in re.findall(names, m[0]):
            a = normalize(a.replace("-", " "))
            avoid.add("tree_nut" if a in ("cashew", "almond", "walnut") else a)
        return " "

    # Parse lists with conjunctions before the dish splitter. Unknown exclusions fail closed.
    if re.search(
        r"\b(?:no|without|allergic to|avoid|exclude|bina)\s+"
        + group
        + separator
        + r"(?!(?:"
        + names
        + r")\b)(?!(?:i|under|within|in|vegetarian|veg|jain|spicy|mild|make|please|delivered|arriv\w*|for|with|no|without|avoid|allergic|bina)\b)[a-z]+",
        t,
    ):
        return None, []
    t = re.sub(
        r"\b(?:no|without|allergic to|avoid|exclude|bina|free of)\s+" + group,
        collect,
        t,
    )
    t = re.sub(
        r"\b" + group + r"[- ](?:free|allergy|allergies|nahi|mat dalna)\b", collect, t
    )
    if re.search(r"\b(?:without|allerg\w*|avoid|exclude|bina|no|free|nahi)\b", t):
        return None, []
    return t.strip(), sorted(avoid)


async def semantic_search(phrase):
    """Optional local Ollama tool caller. A suggestion must still pass normal policy and consent."""
    import httpx, os

    model = os.getenv("OLLAMA_MODEL")
    if not model:
        return ""
    schema = {
        "type": "function",
        "function": {
            "name": "search_restaurants",
            "description": "Find a dish by name. Do not call for ambiguous requests.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    }
    try:
        async with httpx.AsyncClient(timeout=12, trust_env=False) as client:
            r = await client.post(
                "http://127.0.0.1:11434/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "tools": [schema],
                    "messages": [
                        {
                            "role": "system",
                            "content": "Translate clear food requests into a short English menu query. Do not guess vague meals or process checkout.",
                        },
                        {"role": "user", "content": phrase},
                    ],
                },
            )
            fn = r.raise_for_status().json()["message"]["tool_calls"][0]["function"]
            words = fn["arguments"]["query"].lower().split()
            if (
                fn["name"] == "search_restaurants"
                and 1 <= len(words) <= 5
                and set(words) <= vocabulary
            ):
                return " ".join(words)
    except (
        httpx.HTTPError,
        ValueError,
        TypeError,
        AttributeError,
        IndexError,
        KeyError,
    ):
        pass
    return ""
