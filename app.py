import asyncio, json, time, secrets, hashlib
from contextlib import asynccontextmanager
from collections import OrderedDict
from threading import BoundedSemaphore
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from pydantic import BaseModel, Field
import httpx
import model
from commerce import (
    catalogue, effective, checked_cart,
    centres, distance, menus, OFFERS, restrictions,
    restaurants,
    dishes,
    safe,
    save_cart,
    PgTransaction,
    Profile,
    tx,
    state,
    user,
    digest,
    mcp,
    db,
)
from genie import respond, invoke

remote = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    # Load weights and initialise CPU kernels before accepting the first chat request.
    if model.path:
        await asyncio.to_thread(model.select, "crispy", ["dosa", "rice"])
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan)
assets = {"chilli.webp", "genie.webp", "paneer.webp", "dishes.webp", "specials.webp"}
public = {"/api/start", "/", "/api/signup", "/api/login", "/api/eval/token"}


def session_owner(token):
    with tx(lock_user=False, readonly=True) as c:
        return c.execute(
            "select uid from sessions where hash=? and expires>?",
            (digest(token), time.time()),
        ).fetchone()


class BurstGuard:
    """Bounded, per-worker token buckets. Use edge limits across replicas."""
    def __init__(self):
        self.buckets = OrderedDict()

    def allow(self, key, capacity, now):
        left, then = self.buckets.pop(key, (capacity, now))
        left = min(capacity, left + (now - then) * capacity / 60)
        accepted = left >= 1
        self.buckets[key] = (left - int(accepted), now)
        if len(self.buckets) > 4096:
            self.buckets.popitem(last=False)
        return accepted


class Auth:
    def __init__(self, app):
        self.app = app
        self.guard = BurstGuard()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        original = send
        async def send(message):
            if message["type"] == "http.response.start":
                from starlette.datastructures import MutableHeaders
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Frame-Options"] = "DENY"
                headers["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'"
                if scope["path"].startswith(("/api/", "/mcp")):
                    headers.setdefault("Cache-Control", "private, no-store")
            await original(message)
        req = Request(scope)
        path = scope["path"]
        if path in ("/api/login", "/api/signup", "/api/start", "/api/eval/token", "/api/chat"):
            source_key = req.client.host if req.client else "unknown"
            capacity = 20 if path in ("/api/login", "/api/signup") else 180
            if not self.guard.allow((source_key,path), capacity, time.monotonic()):
                return await JSONResponse({"detail":"Too many requests. Try again shortly."}, 429,
                                          headers={"Retry-After":"3"})(scope,receive,send)
        size = req.headers.get("content-length", "0")
        if not size.isascii() or not size.isdigit() or len(size)>7 or int(size)>65536:
            return await JSONResponse({"detail":"Request too large"},413)(scope,receive,send)
        if scope["method"] in {"POST","PUT","PATCH"}:
            buf = bytearray()
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    return
                buf.extend(event.get("body",b""))
                if len(buf)>65536:
                    return await JSONResponse({"detail":"Request too large"},413)(scope,receive,send)
                if not event.get("more_body"):
                    break
            source = receive
            async def receive():
                nonlocal buf
                if buf is None:
                    return await source()
                body, buf = bytes(buf), None
                return {"type":"http.request","body":body,"more_body":False}
        origin = req.headers.get("origin")
        if origin and origin not in [
            "https://" + req.headers.get("host", ""),
            "http://" + req.headers.get("host", ""),
        ]:
            return await JSONResponse({"detail": "Origin rejected"}, 403)(
                scope, receive, send
            )
        if scope["path"] in public or scope["path"] in {"/" + a for a in assets}:
            return await self.app(scope, receive, send)
        auth = req.headers.get("authorization", "")
        row = await asyncio.to_thread(session_owner, auth[7:]) if auth[:7].lower() == "bearer " and len(auth)==50 else None
        if not row:
            return await JSONResponse(
                {"detail": "Sign in again"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )(scope, receive, send)
        token = user.set(row[0])
        try:
            await self.app(scope, receive, send)
        finally:
            user.reset(token)


app.add_middleware(Auth)


@app.get("/{filename}.webp", include_in_schema=False)
def image(filename: str):
    path = filename + ".webp"
    if path not in assets:
        raise HTTPException(404)
    return FileResponse(
        path,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/")
def home():
    return FileResponse("index.html", headers={"Cache-Control": "public, max-age=0, must-revalidate", "Vercel-CDN-Cache-Control": "public, max-age=300"})


def issue(c, uid):
    token = secrets.token_urlsafe(32)
    c.execute(
        "insert into sessions values(?,?,?)",
        (digest(token), uid, int(time.time()) + 86400),
    )
    return {"token": token}


class Login(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=150)


class Signup(Login):
    profile: Profile


hash_slots = BoundedSemaphore(3)


def derive(password, salt):
    if not hash_slots.acquire(timeout=1):
        raise HTTPException(503, "Sign-in busy. Please retry shortly.")
    try:
        return hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
    finally:
        hash_slots.release()


def create(p, email=None, password=None):
    uid = secrets.token_hex(16)
    key = derive(password, uid) if password else None
    with tx() as c:
        created = c.execute(
            "insert into users(id,email,password,profile) values(?,?,?,?) on conflict(email) do nothing",
            (uid, email, key, p.model_dump_json()),
        )
        if not created.rowcount:
            raise HTTPException(409, "Email already registered")
        return issue(c, uid)


@app.post("/api/eval/token")
def mint(profile: Profile):
    return create(profile)


@app.post("/api/signup")
def signup(a: Signup):
    return create(a.profile, a.email.lower(), a.password)


@app.post("/api/login")
def login(a: Login):
    with tx() as c:
        row = c.execute(
            "select id,password from users where email=?", (a.email.lower(),)
        ).fetchone()
    key = derive(a.password, row[0] if row else "unknown")
    if not row or not secrets.compare_digest(row[1], key):
        raise HTTPException(401, "Invalid credentials")
    with tx() as c:
        return issue(c, row[0])


@app.post("/api/logout")
def logout(request: Request):
    with tx() as c:
        c.execute(
            "delete from sessions where hash=?",
            (digest(request.headers["authorization"][7:]),),
        )
    return {"ok": True}


@app.get("/api/profile")
def profile():
    with tx(readonly=True) as c:
        return Profile.model_validate_json(
            c.execute("select profile from users where id=?", (user.get(),)).fetchone()[
                0
            ]
        )


@app.put("/api/profile")
def update(p: Profile):
    with tx() as c:
        c.execute(
            "update users set profile=?,ticket=null,cart='{}',extra=0,proposal=null,invite=null,rules=null where id=?",
            (p.model_dump_json(), user.get()),
        )
    return p


@app.post("/api/tools/{name}")
async def tool(name: str, args: dict):
    try:
        return await invoke(name, **args)
    except Exception as e:
        raise HTTPException(400, str(e))


class Turn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    ticket: str | None = None
    extra: bool = False


@app.post("/api/chat")
async def chat(turn: Turn):
    async def stream():
        queue = asyncio.Queue()
        task = asyncio.create_task(
            respond(turn.text, turn.ticket, turn.extra, queue.put)
        )
        task.add_done_callback(lambda _: queue.put_nowait(None))
        try:
            prefix = ""
            while (event := await queue.get()) is not None:
                prefix += event.get("delta", "")
                yield json.dumps(event) + "\n"
            try:
                result = task.result()
            except Exception as e:
                result = dict(kind="error", message=str(e), trace=[])
            # Keep the final machine-readable record and send readable phrases before it.
            remainder = result["message"].removeprefix(prefix)
            while remainder:
                end = remainder.find(" ", 14)
                end = len(remainder) if end == -1 else end + 1
                yield json.dumps({"delta": remainder[:end]}) + "\n"
                remainder = remainder[end:]
                await asyncio.sleep(0)
            yield json.dumps(result) + "\n"
        finally:
            task.cancel()

    return StreamingResponse(
        stream(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store, no-transform"}
    )


@app.get("/api/events/{oid}")
async def events(oid: str):
    async def stream():
        last = None
        while True:
            try:
                o = await invoke("track_order", order_id=oid)
            except Exception:
                return
            if last != o["status"]:
                last = o["status"]
                yield "data: " + json.dumps(o) + "\n\n"
            if last in ["CANCELLED", "DELIVERED"]:
                return
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/invite")
def invite(revoke: bool = False):
    key = None if revoke else secrets.token_urlsafe(24)
    until = int(time.time()) + 1800
    with tx() as c:
        c.execute(
            "update users set invite=?, invite_until=? where id=?",
            (digest(key) if key else None, until, user.get()),
        )
    return {"key": key, "expires_at": until}


class Contribution(BaseModel):
    key: str = Field(min_length=30, max_length=48)
    query: str = Field("", max_length=80)
    dish_id: str | None = None
    quantity: int = Field(1, ge=1, le=10)


@app.post("/api/group")
def group_edit(data: Contribution):
    """A capability permits additions only. Neither the host's address nor a checkout ticket leaves this route."""
    with tx(lock_user=False) as c:
        guest_id = user.get()
        owner = c.execute(
            "select id from users where invite=? and cast(invite_until as integer)>?",
            (digest(data.key), time.time()),
        ).fetchone()
        if not owner:
            raise HTTPException(410, "Link closed or expired.")
        if isinstance(c, PgTransaction):
            # Serialize both identities in a stable order, including reciprocal invites.
            for uid in sorted({guest_id, owner[0]}):
                c.execute("select pg_advisory_xact_lock(hashtextextended(?,0))", (uid,))
            if not c.execute(
                "select 1 from users where id=? and invite=? and cast(invite_until as bigint)>?",
                (owner[0], digest(data.key), time.time()),
            ).fetchone():
                raise HTTPException(410, "Link closed or expired.")
        guest, _ = state(c)
        token = user.set(owner[0])
        try:
            host, bag = state(c)

            def eligible(d):
                r = restaurants[d.restaurant_id]
                return (
                    r.is_open
                    and r.city == host.city
                    and safe(d, host)
                    and safe(d, guest)
                )

            if not data.dish_id:
                matches = [
                    d
                    for d in dishes.values()
                    if eligible(d) and data.query.lower() in d.name.lower()
                ]
                matches.sort(key=lambda d: (d.price, -d.rating))
                return dict(city=host.city, choices=matches[:24])
            d = dishes.get(data.dish_id)
            if not d or not eligible(d):
                raise HTTPException(400, "This item cannot be added.")
            if sum(bag.values()) + data.quantity > 100:
                raise HTTPException(400, "Group cart limit reached.")
            bag[d.id] = bag.get(d.id, 0) + data.quantity
            try:
                save_cart(c, host, bag)
            except ValueError:
                raise HTTPException(400, "Outside the host’s cart limits.")
            return dict(added=d.name, quantity=data.quantity)
        finally:
            user.reset(token)


@app.get("/api/discover")
def discover():
    """Only expose trusted fields and profile-compatible menu statistics."""
    with tx(readonly=True) as c:
        profile, _ = state(c)
    return discovery(profile)


def discovery(profile):
    places = []
    for r in restaurants.values():
        if r.city != profile.city:
            continue
        eligible = [d for d in menus[r.id] if safe(d, profile)]
        top = sorted(eligible, key=lambda d: (-d.rating, d.price))
        places.append(dict(
            **r.model_dump(),
            distance_km=round(distance(r, profile), 1),
            count=len(eligible),
            lowest=min((d.price for d in eligible), default=None),
            highest=max((d.price for d in eligible), default=None),
            highlights=list(dict.fromkeys(d.name.split(" (")[0] for d in top))[:3],
        ))
    return dict(places=sorted(places, key=lambda x: (not x["is_open"], x["distance_km"])),
                origin="city centre" if profile.lat is None else "delivery coordinates",
                offers=OFFERS)


def dashboard(profile, bag, rules):
    active = effective(profile.model_copy(deep=True), rules)
    return dict(profile=profile, cart=checked_cart(None, active, bag, rules),
                matches=catalogue(active, max_price=profile.budget),
                discovery=discovery(active))


@app.post("/api/start")
def start_guest():
    p = Profile()
    return {**create(p), **dashboard(p, {}, {})}


@app.get("/api/home")
def load_home():
    with tx(readonly=True) as c:
        raw, bag, rules = c.execute("select profile,cart,rules from users where id=?", (user.get(),)).fetchone()
    return dashboard(Profile.model_validate_json(raw), json.loads(bag), json.loads(rules or "{}"))


class OfferChoice(BaseModel):
    enabled: bool
    expected_cart: dict[str, int]


@app.post("/api/offers")
def apply_offer(choice: OfferChoice):
    with tx() as c:
        profile, bag = state(c)
        if not bag or choice.expected_cart != bag:
            raise HTTPException(409, "Cart changed. Check the items and try again.")
        rules = restrictions(c)
        rules["offers_enabled"] = choice.enabled
        c.execute("update users set rules=? where id=?", (json.dumps(rules), user.get()))
        return save_cart(c, profile, bag)


@app.post("/api/clear")
def clear():
    with tx() as c:
        c.execute(
            "update users set cart='{}',ticket=null,extra=0,proposal=null,rules=null,invite=null where id=?",
            (user.get(),),
        )
        p, b = state(c)
        result = checked_cart(c, p, b, {})
    return {"cleared": True, "cart": result}


weather_cache = {}


@app.get("/api/weather")
async def weather():
    # Only public city-centre coordinates, never customer coordinates.
    with tx() as c:
        p, _ = state(c)
    city = p.city
    temp, rain = None, None
    if city not in weather_cache or weather_cache[city][0] < time.time():
        try:
            lat, lng = centres[city]
            async with httpx.AsyncClient(timeout=4) as client:
                res = await client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": lat,
                        "longitude": lng,
                        "current": "temperature_2m,precipitation",
                    },
                )
                now = res.raise_for_status().json()["current"]
                weather_cache[city] = (
                    time.time() + 900,
                    float(now["temperature_2m"]),
                    float(now["precipitation"]),
                )
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
    if weather_cache.get(city, [0])[0] > time.time():
        _, temp, rain = weather_cache[city]
    return dict(city=city, temp=temp, rain=rain)


app.mount("/", remote)
