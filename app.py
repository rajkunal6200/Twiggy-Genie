import asyncio, json, time, secrets, hashlib, sqlite3
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from pydantic import BaseModel, Field
from commerce import Profile, tx, state, user, digest, mcp, db
from genie import respond, invoke

remote = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan)
public = {"/", "/api/signup", "/api/login", "/api/eval/token"}


class Auth:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        req = Request(scope)
        origin = req.headers.get("origin")
        if origin and origin not in [
            "https://" + req.headers.get("host", ""),
            "http://" + req.headers.get("host", ""),
        ]:
            return await JSONResponse({"detail": "Origin rejected"}, 403)(scope, receive, send)
        if scope["path"] in public:
            return await self.app(scope, receive, send)
        auth = req.headers.get("authorization", "")
        with tx() as c:
            row = c.execute(
                "select uid from sessions where hash=? and expires>?", (digest(auth[7:]), time.time())
            ).fetchone()
        if not row or auth[:7].lower() != "bearer ":
            return await JSONResponse(
                {"detail": "Sign in again"}, 401, headers={"WWW-Authenticate": "Bearer"}
            )(scope, receive, send)
        token = user.set(row[0])
        try:
            await self.app(scope, receive, send)
        finally:
            user.reset(token)


app.add_middleware(Auth)


@app.get("/")
def home():
    return FileResponse("index.html", headers={"Cache-Control": "no-store"})


def issue(c, uid):
    token = secrets.token_urlsafe(32)
    c.execute("insert into sessions values(?,?,?)", (digest(token), uid, int(time.time()) + 86400))
    return {"token": token}


class Login(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=150)


class Signup(Login):
    profile: Profile


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()


def create(p, email=None, password=None):
    uid = secrets.token_hex(16)
    key = derive(password, uid) if password else None
    with tx() as c:
        try:
            c.execute(
                "insert into users(id,email,password,profile) values(?,?,?,?)",
                (uid, email, key, p.model_dump_json()),
            )
        except sqlite3.IntegrityError:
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
        row = c.execute("select id,password from users where email=?", (a.email.lower(),)).fetchone()
    key = derive(a.password, row[0] if row else "unknown")
    if not row or not secrets.compare_digest(row[1], key):
        raise HTTPException(401, "Invalid credentials")
    with tx() as c:
        return issue(c, row[0])


@app.post("/api/logout")
def logout(request: Request):
    with tx() as c:
        c.execute("delete from sessions where hash=?", (digest(request.headers["authorization"][7:]),))
    return {"ok": True}


@app.get("/api/profile")
def profile():
    with tx() as c:
        return state(c)[0]


@app.put("/api/profile")
def update(p: Profile):
    with tx() as c:
        c.execute(
            "update users set profile=?,ticket=null,cart='{}',extra=0 where id=?",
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
        task = asyncio.create_task(respond(turn.text, turn.ticket, turn.extra, queue.put))
        task.add_done_callback(lambda _: queue.put_nowait(None))
        try:
            while (event := await queue.get()) is not None:
                yield json.dumps(event) + "\n"
            try:
                result = task.result()
            except Exception as e:
                result = dict(kind="error", message=str(e), trace=[])
            for word in result["message"].split():
                yield json.dumps(dict(delta=word + " ")) + "\n"
                await asyncio.sleep(0.012)
            yield json.dumps(result) + "\n"
        finally:
            task.cancel()

    return StreamingResponse(
        stream(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"}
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


app.mount("/", remote)
