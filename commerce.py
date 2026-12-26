import csv, math, os, sqlite3, time, secrets, hashlib, json
from functools import wraps
from starlette.concurrency import run_in_threadpool
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal, Annotated
from pydantic import BaseModel, Field, model_validator
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

centres = dict(
    Bengaluru=(12.9716, 77.5946),
    Mumbai=(19.076, 72.8777),
    Delhi=(28.6139, 77.209),
    Chennai=(13.0827, 80.2707),
    Pune=(18.5204, 73.8567),
    Hyderabad=(17.385, 78.4867),
)


def normalize(a):
    a = a.strip().lower().replace("-", "_").replace(" ", "_").rstrip("s")
    return dict(
        milk="dairy", groundnut="peanut", soya="soy", wheat="gluten", treenut="tree_nut"
    ).get(a, a)


Diet = Literal["veg", "nonveg", "eggetarian", "jain"]


class Profile(BaseModel):
    city: str = "Bengaluru"
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    budget: int = Field(default=500, gt=0, le=100000)
    address: str = Field(default="City centre", min_length=1, max_length=240)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)

    @model_validator(mode="after")
    def valid(self):
        self.city = self.city.strip().title().replace("Bangalore", "Bengaluru")
        if self.city not in centres or (self.lat is None) != (self.lng is None):
            raise ValueError("Check city and coordinate pair")
        self.allergens = list(map(normalize, self.allergens))
        return self


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    is_open: bool
    open_hours: str
    price_band: int


class Dish(BaseModel):
    id: str
    restaurant_id: str
    restaurant_name: str = ""
    restaurant_rating: float = 0
    distance_km: float | None = None
    name: str
    price: int
    rating: float
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[str]
    spice_level: int
    prep_minutes: int
    eta_minutes: int = 0
    quantity: int = 1


class Match(Restaurant):
    best_dish: Dish
    eta_minutes: int


class Results(BaseModel):
    restaurants: list[Match]


class Menu(BaseModel):
    restaurant: Restaurant
    dishes: list[Dish]


class Cart(BaseModel):
    items: list[Dish]
    total: int
    subtotal: int = 0
    discount: int = 0
    offers_enabled: bool = False
    budget: int
    eta_minutes: int
    address: str
    max_total: int | None = None
    max_eta: int | None = None
    over_budget: bool
    requires_extra_confirmation: bool


class Preview(Cart):
    confirmation_id: str
    expires_at: int


class Order(Cart):
    order_id: str
    status: str
    created: int


def rows(name):
    with open("data/" + name + ".csv", encoding="utf-8") as f:
        yield from csv.DictReader(f)


# Pydantic drops descriptions before any downstream code can access them.
restaurants = {r["id"]: Restaurant(**r) for r in rows("restaurants")}
dishes = {}
menus = {k: [] for k in restaurants}
for row in rows("dishes"):
    row["allergens"] = list(filter(None, row["allergens"].split(";")))
    kitchen = restaurants[row["restaurant_id"]]
    dish = Dish(**row, restaurant_name=kitchen.name, restaurant_rating=kitchen.rating)
    dishes[dish.id] = dish
    menus[dish.restaurant_id].append(dish)

db = os.getenv("DB", "twiggy.db")
user = ContextVar("user")


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


postgres = os.environ.get("DATABASE_URL")
if os.getenv("VERCEL") and not postgres:
    raise RuntimeError("Set DATABASE_URL to a persistent PostgreSQL database on Vercel.")
pool = None
if postgres:
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        postgres,
        min_size=0,
        max_size=4, max_waiting=32,
        timeout=15,
        check=ConnectionPool.check_connection,
        kwargs={"prepare_threshold": None, "connect_timeout": 10},
    )


class PgTransaction:
    """All statements are fixed application SQL with positional parameters."""

    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, args=()):
        return self.connection.execute(sql.replace("?", "%s"), args)


@contextmanager
def tx(lock_user=True, *, readonly=False):
    if pool:
        with pool.connection() as connection:
            # Serialize this user's read-modify-write operations, including ticket consumption.
            uid = user.get(None)
            if uid and lock_user and not readonly:
                connection.execute(
                    "select pg_advisory_xact_lock(hashtextextended(%s,0))", (uid,)
                )
            yield PgTransaction(connection)
        return
    c = sqlite3.connect(db, timeout=10)
    try:
        with c:
            c.execute("begin" if readonly else "begin immediate")
            yield c
    finally:
        c.close()


def schema_ready(c):
    # One indexed metadata check on an existing database instead of repeated DDL.
    if not pool:
        return False
    return c.execute("""
        select to_regclass('sessions') is not null
           and to_regclass('orders') is not null
           and to_regclass('owner') is not null
           and (select count(*) from pg_attribute
                where attrelid=to_regclass('users') and not attisdropped
                  and attname in ('invite','invite_until','proposal','rules'))=4
    """).fetchone()[0]


def initialise():
    with tx() as c:
        if schema_ready(c):
            return
        if pool:
            c.execute("select pg_advisory_xact_lock(28377651)")
            if schema_ready(c):
                return
        sequence = ", rowid bigserial" if pool else ""
        c.execute(
            """create table if not exists users(id text primary key,email text unique,password text,
            profile text,cart text default '{}',ticket text,expiry bigint,extra integer default 0)"""
        )
        c.execute(
            "create table if not exists sessions(hash text primary key,uid text,expires bigint)"
        )
        c.execute(
            f"""create table if not exists orders(id text primary key,uid text,created bigint,
            snapshot text,cancelled integer default 0{sequence})"""
        )
        c.execute("create index if not exists owner on orders(uid,created)")
        if pool:
            fields = {
                r[0]
                for r in c.execute(
                    "select column_name from information_schema.columns where table_schema=current_schema() and table_name='users'"
                )
            }
        else:
            fields = {r[1] for r in c.execute("pragma table_info(users)")}
        for name in ["rules", "invite", "invite_until", "proposal"]:
            if name not in fields:
                c.execute(f"alter table users add column {name} text")


initialise()


def restrictions(c):
    return json.loads(
        c.execute("select rules from users where id=?", (user.get(),)).fetchone()[0]
        or "{}"
    )


def state(c):
    p, b, limits = c.execute(
        "select profile,cart,rules from users where id=?", (user.get(),)
    ).fetchone()
    return effective(Profile.model_validate_json(p), json.loads(limits or "{}")), json.loads(b)


def effective(profile, rules):
    profile.allergens.extend(rules.get("exclude_allergens", []))
    diet = rules.get("diet")
    if diet and ["jain", "veg", "eggetarian", "nonveg"].index(diet) < [
        "jain",
        "veg",
        "eggetarian",
        "nonveg",
    ].index(profile.diet):
        profile.diet = diet
    return profile


def allowed(d, diet):
    return (
        diet == "nonveg"
        or (diet == "eggetarian" and d.veg_type != "nonveg")
        or (d.veg_type == "veg" and (diet != "jain" or d.jain_friendly))
    )


def safe(d, p):
    blocked = set(p.allergens)
    if "nut" in blocked:
        blocked.update(["peanut", "tree_nut"])
    if blocked - set("nut peanut tree_nut gluten shellfish egg dairy soy".split()):
        return False
    return (
        allowed(d, p.diet)
        and not blocked.intersection(d.allergens)
        and not ("egg" in blocked and d.veg_type == "egg")
    )


def distance(r, p):
    a, b = centres[p.city] if p.lat is None else (p.lat, p.lng)
    x, y = map(math.radians, [a, r.lat])
    h = (
        math.sin((x - y) / 2) ** 2
        + math.cos(x) * math.cos(y) * math.sin(math.radians(b - r.lng) / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(min(1, h)))


def travel(r, p):
    return math.ceil(distance(r, p) * 2.5)


def line(d, p, n=1):
    km = distance(restaurants[d.restaurant_id], p)
    return d.model_copy(
        update=dict(
            quantity=n, distance_km=round(km, 1),
            eta_minutes=d.prep_minutes + math.ceil(km * 2.5),
        )
    )


def cart(p, b):
    items = []
    for k, n in b.items():
        d = dishes[k]
        r = restaurants[d.restaurant_id]
        if not r.is_open or r.city != p.city:
            raise ValueError("Restaurant closed or outside delivery city")
        if not safe(d, p):
            raise ValueError("Blocked by diet or allergen profile")
        items.append(line(d, p, n))
    total = sum(d.price * d.quantity for d in items)
    return Cart(
        items=items,
        total=total, subtotal=total,
        budget=p.budget,
        address=p.address + ", " + p.city,
        eta_minutes=max((d.eta_minutes for d in items), default=0),
        over_budget=total > p.budget,
        requires_extra_confirmation=total > 2000 or total > p.budget,
    )


# Origin checks are applied at the ASGI boundary.
mcp = FastMCP(
    "Twiggy Genie",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def commerce_tool(fn):
    """Keep synchronous database work off the HTTP and MCP event loop."""
    @wraps(fn)
    async def dispatch(*args, **kwargs):
        return await run_in_threadpool(fn, *args, **kwargs)

    mcp.tool()(dispatch)
    return fn


@commerce_tool
def search_restaurants(
    query: str = "",
    cuisine: str = "",
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float = 0,
    max_eta: int | None = None,
    diet: Diet | None = None,
    exclude_allergens: list[str] | None = None,
    min_spice: int = 1,
    max_spice: int = 5,
    restaurant_id: str = "",
    veg_type: Literal["veg", "egg", "nonveg"] | None = None,
    dish_only: bool = False,
    sort_by: Literal["price", "speed", "rating", "taste"] = "price",
    taste_terms: Annotated[list[str], Field(max_length=20)] | None = None,
    limit: Annotated[int, Field(ge=1, le=30)] = 20,
) -> Results:
    """Search open local restaurants. Price and ETA are per dish in INR and minutes. Rating is restaurant rating."""
    with tx(readonly=True) as c:
        p, _ = state(c)
    return catalogue(p, query, cuisine, veg, max_price, min_rating, max_eta, diet,
                     exclude_allergens, min_spice, max_spice, restaurant_id, veg_type,
                     dish_only, sort_by, taste_terms, limit)


def catalogue(
    p: Profile,
    query: str = "",
    cuisine: str = "",
    veg: bool = False,
    max_price: int | None = None,
    min_rating: float = 0,
    max_eta: int | None = None,
    diet: Diet | None = None,
    exclude_allergens: list[str] | None = None,
    min_spice: int = 1,
    max_spice: int = 5,
    restaurant_id: str = "",
    veg_type: Literal["veg", "egg", "nonveg"] | None = None,
    dish_only: bool = False,
    sort_by: Literal["price", "speed", "rating", "taste"] = "price",
    taste_terms: Annotated[list[str], Field(max_length=20)] | None = None,
    limit: Annotated[int, Field(ge=1, le=30)] = 20,
) -> Results:
    p.allergens.extend(map(normalize, exclude_allergens or []))

    def rank(x):
        common = (x.price, -x.rating, x.eta_minutes)
        if sort_by == "speed":
            return (x.eta_minutes, *common)
        if sort_by == "rating":
            return (-x.rating, *common)
        if sort_by == "taste":
            return (-len(set(taste_terms or []) & set(x.name.lower().split())), *common)
        return common

    out = []
    for r in restaurants.values():
        if (
            r.city != p.city
            or not r.is_open
            or r.rating < min_rating
            or cuisine.lower() not in r.cuisine.lower()
            or restaurant_id
            and r.id != restaurant_id
        ):
            continue
        options = []
        for d in menus[r.id]:
            if veg_type and d.veg_type != veg_type:
                continue
            if (
                not safe(d, p)
                or veg
                and d.veg_type != "veg"
                or diet
                and not allowed(d, diet)
            ):
                continue
            if (
                max_price is not None
                and d.price > max_price
                or not min_spice <= d.spice_level <= max_spice
            ):
                continue
            if not any(
                all(w in value.lower() for w in query.lower().split())
                for value in ((d.name,) if dish_only else (d.name, r.name))
            ):
                continue
            item = line(d, p)
            if max_eta is None or item.eta_minutes <= max_eta:
                options.append(item)
        if options:
            best = min(options, key=rank)
            out.append(
                Match(**r.model_dump(), best_dish=best, eta_minutes=best.eta_minutes)
            )
    return Results(
        restaurants=sorted(out, key=lambda x: (rank(x.best_dish), -x.rating))[:limit]
    )


@commerce_tool
def get_menu(restaurant_id: str) -> Menu:
    """Profile-compatible menu. Check is_open before shopping."""
    with tx(readonly=True) as c:
        p, _ = state(c)
    r = restaurants.get(restaurant_id)
    if not r or r.city != p.city:
        raise ValueError("Unknown or outside city")
    return Menu(restaurant=r, dishes=[line(d, p) for d in menus[r.id] if safe(d, p)])


class Addition(BaseModel):
    dish_id: str
    quantity: int = Field(1, ge=1, le=100)


# Opt-in simulated platform offers. Thresholds are based on the whole basket.
OFFERS = ((299, 20), (599, 50))


def checked_cart(c, p, b, rules=None):
    result = cart(p, b)
    if rules is None:
        rules = restrictions(c)
    result.max_total = rules.get("max_total")
    result.max_eta = rules.get("max_eta")
    if result.max_total is not None and result.total > result.max_total:
        raise ValueError(
            f"Cart exceeds requested total of ₹{result.max_total}. Reduce quantity or clear the cart."
        )
    if result.max_eta is not None and result.eta_minutes > result.max_eta:
        raise ValueError(
            f"Cart exceeds requested delivery time of {result.max_eta} minutes."
        )
    # Limits and double-confirmation use the undiscounted price.
    if b and rules.get("offers_enabled"):
        result.offers_enabled = True
        result.discount = max((amount for minimum, amount in OFFERS if result.subtotal >= minimum), default=0)
        result.total = result.subtotal - result.discount
    return result


def save_cart(c, p, b, rules=None):
    result = checked_cart(c, p, b, rules)
    c.execute(
        "update users set cart=?,ticket=null,extra=0,proposal=null,rules=case when ? then rules else null end where id=?",
        (json.dumps(b), bool(b), user.get()),
    )
    return result


@commerce_tool
def add_to_cart(
    dish_id: str,
    quantity: Annotated[int, Field(ge=0, le=100)] = 1,
    mode: Literal["add", "set", "replace"] = "add",
    replace_id: str | None = None,
    additional: Annotated[list[Addition], Field(max_length=20)] | None = None,
    exclude_allergens: list[str] | None = None,
    diet: Diet | None = None,
    max_total: int | None = None,
    max_eta: int | None = None,
    expected_cart: dict[str, int] | None = None,
) -> Cart:
    """Add quantity, set absolute quantity (zero removes), or replace an existing line atomically."""
    with tx() as c:
        raw, bag, limits = c.execute("select profile,cart,rules from users where id=?", (user.get(),)).fetchone()
        b = json.loads(bag)
        if expected_cart is not None and b != expected_cart:
            raise ValueError("Cart changed. Review it before trying again.")
        rules = json.loads(limits or "{}")
        for key, limit in (("max_total", max_total), ("max_eta", max_eta)):
            if limit is not None:
                rules[key] = min(limit, rules.get(key, limit))
        if exclude_allergens:
            rules["exclude_allergens"] = sorted(
                set(rules.get("exclude_allergens", []))
                | set(map(normalize, exclude_allergens))
            )
        if diet:
            order = ["jain", "veg", "eggetarian", "nonveg"]
            rules["diet"] = min(diet, rules.get("diet", "nonveg"), key=order.index)
        if rules != json.loads(limits or "{}"):
            c.execute("update users set rules=? where id=?", (json.dumps(rules), user.get()))
        p = effective(Profile.model_validate_json(raw), rules)
        if dish_id not in dishes:
            raise ValueError("Unknown dish")
        if mode == "replace":
            if replace_id not in b:
                raise ValueError("Missing replacement target")
            del b[replace_id]
        n = quantity + (b.get(dish_id, 0) if mode != "set" else 0)
        if n > 100:
            raise ValueError("Maximum 100 per dish")
        if n:
            b[dish_id] = n
        else:
            b.pop(dish_id, None)
        for x in additional or []:
            if x.dish_id not in dishes:
                raise ValueError("Unknown dish")
            b[x.dish_id] = b.get(x.dish_id, 0) + x.quantity
            if b[x.dish_id] > 100:
                raise ValueError("Maximum 100 per dish")
        return save_cart(c, p, b, rules)


@commerce_tool
def view_cart() -> Cart:
    """Show current items, delivery estimate and budget warnings."""
    with tx(readonly=True) as c:
        return checked_cart(c, *state(c))


@commerce_tool
def preview_order() -> Preview:
    """Show this quote to the user. Ask for yes. Valid for five minutes."""
    with tx() as c:
        result = checked_cart(c, *state(c))
        if not result.items:
            raise ValueError("Empty cart")
        key = secrets.token_urlsafe(24)
        expiry = int(time.time()) + 300
        c.execute(
            "update users set ticket=?,expiry=?,extra=0 where id=?",
            (digest(key), expiry, user.get()),
        )
        return Preview(**result.model_dump(), confirmation_id=key, expires_at=expiry)


stages = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def read_order(c, order_id):
    row = c.execute(
        "select id,created,snapshot,cancelled from orders where uid=? and (cast(? as text) is null or id=?) order by created desc,rowid desc limit 1",
        (user.get(), order_id, order_id),
    ).fetchone()
    if not row:
        raise ValueError("Order not found")
    key, t, s, stop = row
    status = (
        "CANCELLED"
        if stop
        else stages[
            max(
                0,
                min(4, int((time.time() - t) // int(os.getenv("STEP_SECONDS", "20")))),
            )
        ]
    )
    return Order(order_id=key, created=t, status=status, **json.loads(s))


class Challenge(BaseModel):
    needs_second_yes: bool = True
    total: int
    message: str


class Checkout(BaseModel):
    order_id: str | None = None
    status: str
    order: Order | None = None
    challenge: Challenge | None = None


@commerce_tool
def place_order(confirmation_id: str, confirm_extra: bool = False) -> Checkout:
    """Only after yes. If challenged, ask again and retry with the same ID and confirm_extra=true."""
    with tx() as c:
        key, exp, extra = c.execute(
            "select ticket,expiry,extra from users where id=?", (user.get(),)
        ).fetchone()
        if (
            not key
            or not secrets.compare_digest(key, digest(confirmation_id))
            or exp <= time.time()
        ):
            raise ValueError("Invalid or expired confirmation. Preview again.")
        result = checked_cart(c, *state(c))
        if result.requires_extra_confirmation and not (extra and confirm_extra):
            c.execute("update users set extra=1 where id=?", (user.get(),))
            return Checkout(
                status="NEEDS_CONFIRMATION",
                challenge=Challenge(
                    total=result.total,
                    message="Over budget or ₹2,000. Confirm the total again.",
                ),
            )
        oid = secrets.token_hex(10)
        c.execute(
            "insert into orders(id,uid,created,snapshot,cancelled) values(?,?,?,?,0)",
            (oid, user.get(), int(time.time()), result.model_dump_json()),
        )
        c.execute(
            "update users set cart='{}',ticket=null,extra=0,invite=null,proposal=null,rules=null where id=?",
            (user.get(),),
        )
        return Checkout(status="PLACED", order_id=oid, order=read_order(c, oid))


@commerce_tool
def track_order(order_id: str | None = None, usual: bool = False) -> Order:
    """Track a specific or latest order."""
    with tx(readonly=True) as c:
        if usual:
            rows = c.execute(
                "select id,snapshot from orders where uid=? and cancelled=0 order by created desc,rowid desc limit 50",
                (user.get(),),
            ).fetchall()
            from collections import Counter

            patterns = Counter()
            choices = {}
            p, _ = state(c)
            for oid, raw in rows:
                items = json.loads(raw)["items"]
                key = tuple(sorted((x["id"], x["quantity"]) for x in items))
                try:
                    cart(p, dict(key))
                except ValueError:
                    continue
                patterns[key] += 1
                choices.setdefault(key, oid)
            if not choices:
                raise ValueError("No compatible previous orders")
            order_id = choices[patterns.most_common(1)[0][0]]
        return read_order(c, order_id)


@commerce_tool
def cancel_order(order_id: str) -> Order:
    """Cancel before preparation starts."""
    with tx() as c:
        if read_order(c, order_id).status not in stages[:2]:
            raise ValueError("Cancellation window closed")
        c.execute(
            "update orders set cancelled=1 where id=? and uid=?", (order_id, user.get())
        )
        return read_order(c, order_id)
