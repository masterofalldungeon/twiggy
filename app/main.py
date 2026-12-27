"""Twiggy web, REST and Streamable HTTP entry point."""

import asyncio
import os
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

from . import commerce as c
from .genie import Turn
from .store import (
    ROOT,
    Profile,
    RuleError,
    account,
    actor,
    create,
    digest,
    identify,
    init,
    issue,
    key,
    pack,
    password_hash,
    read,
    tx,
)
from .tools import invoke, server

remote = server.streamable_http_app(
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        validate_host=False, validate_origin=False
    ),
)


@asynccontextmanager
async def lifespan(app):
    init()
    async with server.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)
limits = defaultdict(deque)
locks = defaultdict(asyncio.Lock)


def error(exc):
    return JSONResponse(
        {"error": exc.code, "message": exc.message},
        status_code=exc.status,
        headers={"WWW-Authenticate": "Bearer"} if exc.status == 401 else {},
    )


@app.exception_handler(RuleError)
async def handle_error(req, exc):
    return error(exc)


@app.middleware("http")
async def identity(req: Request, call_next):
    path = req.url.path.rstrip("/")
    if not (path.startswith("/api/") or path == "/mcp"):
        return await call_next(req)
    origin = req.headers.get("origin")
    if origin and urlsplit(origin).netloc != req.headers.get("host"):
        return error(RuleError("ORIGIN", "Use the same site for this request.", 403))
    if int(req.headers.get("content-length", "0") or 0) > 131072:
        return Response(status_code=413)
    public = path in {
        "/api/eval/token",
        "/api/auth/login",
        "/api/auth/signup",
        "/api/guest",
        "/api/health",
    }
    if public or path == "/api/chat":
        now = time.time()
        events = limits[(req.client.host if req.client else "local", path)]
        while events and events[0] < now - 60:
            events.popleft()
        if len(events) >= (30 if path.startswith("/api/auth") else 600):
            return error(RuleError("SLOW_DOWN", "Try again in one minute.", 429))
        events.append(now)
    if public:
        res = await call_next(req)
        res.headers["Cache-Control"] = "no-store"
        return res
    header = req.headers.get("authorization", "")
    bearer = header.lower().startswith("bearer ")
    token = header[7:] if bearer else req.cookies.get("twiggy", "")
    if path == "/mcp" and not bearer:
        return error(RuleError("UNAUTHORIZED", "Supply a bearer token.", 401))
    if bearer and path in ("/api/profile", "/api/tokens") and req.method != "GET":
        return error(RuleError("SESSION_ONLY", "Edit the profile in Twiggy.", 403))
    try:
        uid = identify(token, bearer)
    except RuleError as exc:
        return error(exc)
    req.state.token = token
    ctx = actor.set(uid)
    try:
        res = await call_next(req)
        res.headers["Cache-Control"] = "no-store"
        return res
    finally:
        actor.reset(ctx)


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "restaurants": len(c.shops),
        "dishes": len(c.food),
        "model_enabled": bool(os.getenv("GENIE_MODEL_KEY")),
    }


@app.post("/api/eval/token")
def evaluation(profile: Profile):
    return {"token": create(profile)}


class Credentials(BaseModel):
    email: str = Field(
        min_length=5, max_length=180, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )
    password: str = Field(min_length=8, max_length=128)
    profile: Profile = Field(default_factory=Profile)


def cookie(req, res, token):
    res.set_cookie(
        "twiggy",
        token,
        httponly=True,
        samesite="lax",
        secure=req.url.scheme == "https" or os.getenv("SECURE_COOKIE") == "1",
        max_age=604800,
    )
    return {"ok": True}


@app.post("/api/guest")
def guest(req: Request, res: Response):
    return cookie(req, res, create(Profile(), "guest"))


@app.post("/api/auth/signup")
def signup(body: Credentials, req: Request, res: Response):
    return cookie(
        req, res, create(body.profile, "member", body.email.lower(), body.password)
    )


@app.post("/api/auth/login")
def login(body: Credentials, req: Request, res: Response):
    with tx() as db:
        row = db.execute(
            "SELECT * FROM users WHERE email=?", (body.email.lower(),)
        ).fetchone()
    saved = row["password"] if row else ""
    guess = password_hash(body.password, saved.split(":")[0])
    if not saved or not secrets.compare_digest(guess, saved):
        raise RuleError("LOGIN", "Check email and password.", 401)
    with tx(True) as db:
        token = issue(db, row["id"], "browser")
    return cookie(req, res, token)


@app.post("/api/auth/logout")
def logout(req: Request, res: Response):
    with tx(True) as db:
        db.execute("DELETE FROM sessions WHERE hash=?", (digest(req.state.token),))
    res.delete_cookie("twiggy")
    return {"ok": True}


@app.post("/api/tokens")
def token():
    with tx(True) as db:
        return {"token": issue(db, actor.get(), "assistant")}


@app.delete("/api/tokens")
def revoke():
    with tx(True) as db:
        db.execute(
            "DELETE FROM sessions WHERE uid=? AND scope='assistant'", (actor.get(),)
        )
    return {"ok": True}


@app.get("/api/profile")
def profile():
    with tx() as db:
        a = account(db, actor.get())
        return {**read(a, "profile"), "email": a["email"], "kind": a["kind"]}


@app.put("/api/profile")
def update(profile: Profile):
    uid = actor.get()
    with tx(True) as db:
        _p, lines, bound, _rev = c.state(db, uid)
        rules = c.merge(profile.model_dump(), bound)
        safe = {
            i: q
            for i, q in lines.items()
            if not c.eligible(c.food[i], rules)
            and c.shops[c.food[i]["restaurant_id"]]["city"] == profile.city
        }
        db.execute(
            "UPDATE users SET profile=?,chat='{}' WHERE id=?",
            (pack(profile.model_dump()), uid),
        )
        db.execute("DELETE FROM groups WHERE uid=?", (uid,))
        c.save(db, uid, safe, bound)
        return {"removed": len(lines) - len(safe)}


@app.get("/api/restaurants")
async def search(req: Request):
    return await invoke("search_restaurants", dict(req.query_params))


@app.get("/api/restaurants/{rid}/menu")
async def menu(rid: str):
    return await invoke("get_menu", {"restaurant_id": rid})


@app.get("/api/cart")
async def cart():
    return await invoke("view_cart", {})


@app.post("/api/cart/items")
async def edit(body: dict):
    return await invoke("add_to_cart", body)


@app.post("/api/orders/preview")
async def preview(body: dict | None = None):
    return await invoke("preview_order", body or {})


@app.post("/api/orders")
async def place(body: dict):
    return await invoke("place_order", body)


@app.get("/api/orders")
def history():
    with tx() as db:
        return [
            c.describe(x)
            for x in db.execute(
                "SELECT * FROM orders WHERE uid=? ORDER BY created DESC LIMIT 30",
                (actor.get(),),
            )
        ]


@app.get("/api/orders/{oid}")
async def track(oid: str):
    return await invoke("track_order", {"order_id": oid})


@app.post("/api/orders/{oid}/cancel")
async def cancel(oid: str):
    return await invoke("cancel_order", {"order_id": oid})


def event(name, data):
    return f"event: {name}\ndata: {pack(data)}\n\n"


HEADERS = {"X-Accel-Buffering": "no", "Cache-Control": "no-store"}


@app.get("/api/orders/{oid}/events")
async def events(oid: str, req: Request):
    uid = actor.get()
    with tx() as db:
        c.track(db, uid, oid)

    async def follow():
        previous = None
        for _ in range(180):
            with tx() as db:
                current = c.track(db, uid, oid).model_dump()
            if current != previous:
                yield event("order", current)
            else:
                yield ": heartbeat\n\n"
            previous = current
            if current["status"] in ("CANCELLED", "DELIVERED"):
                break
            await asyncio.sleep(1)

    return StreamingResponse(follow(), media_type="text/event-stream", headers=HEADERS)


class Message(BaseModel):
    message: str = Field(min_length=1, max_length=1200)
    ticket: str | None = None


@app.post("/api/chat")
async def chat(body: Message):
    uid = actor.get()
    if locks[uid].locked():
        raise RuleError("BUSY", "Please wait for the previous reply.")

    async def stream():
        q = asyncio.Queue()

        def emit(name, data):
            q.put_nowait(event(name, data))

        async def work():
            try:
                async with locks[uid]:
                    turn = Turn(emit)
                    try:
                        reply = await turn.act(body.message, body.ticket)
                    except RuleError as exc:
                        reply = exc.message
                        if exc.code == "BUDGET_EXCEEDED":
                            reply += " Your cart is unchanged. Would you like a cheaper option?"
                    turn.persist()
                    for word in reply.split(" "):
                        emit("text", word + " ")
                        await asyncio.sleep(0.012)
            except Exception:
                import logging

                logging.getLogger(__name__).exception("Chat request interrupted")
                emit("text", "I lost the connection. Check Orders before trying again.")
            finally:
                q.put_nowait(None)

        task = asyncio.create_task(work())
        try:
            while (data := await q.get()) is not None:
                yield data
            yield event("done", {})
        finally:
            task.cancel()

    return StreamingResponse(stream(), media_type="text/event-stream", headers=HEADERS)


# A share code grants append-only access to one active restaurant cart.
@app.post("/api/groups")
def invite():
    code = key()
    with tx(True) as db:
        cart = c.snapshot(*c.state(db, actor.get()))
        if not cart.items:
            raise RuleError("EMPTY", "Choose a restaurant by adding one dish first.")
        db.execute(
            "INSERT OR REPLACE INTO groups VALUES(?,?,?)",
            (digest(code), actor.get(), time.time() + 3600),
        )
    return {"code": code}


@app.delete("/api/groups")
def close():
    with tx(True) as db:
        db.execute("DELETE FROM groups WHERE uid=?", (actor.get(),))
    return {"ok": True}


class Contribution(BaseModel):
    code: str
    dish_id: str | None = None


@app.post("/api/join")
def join(body: Contribution):
    with tx(True) as db:
        row = db.execute(
            "SELECT uid FROM groups WHERE hash=? AND expires>?",
            (digest(body.code), time.time()),
        ).fetchone()
        if not row:
            raise RuleError("EXPIRED", "Group link is no longer active.")
        host = row["uid"]
        p, lines, rules, _rev = c.state(db, host)
        if not lines:
            raise RuleError("CLOSED", "Group cart is closed.")
        guest = read(account(db, actor.get()), "profile")
        rules = c.merge(rules, guest)
        shop = c.shops[c.food[next(iter(lines))]["restaurant_id"]]
        if guest["city"] != p["city"]:
            raise RuleError(
                "CITY_MISMATCH", "Select " + p["city"] + " in your profile to join."
            )
        if body.dish_id:
            if c.eligible(c.lookup(c.food, body.dish_id), c.merge(p, rules)):
                raise RuleError(
                    "UNSAFE", "This dish conflicts with a group restriction."
                )
            c.edit(db, host, body.dish_id, 1, "add", restaurant_id=shop["id"])
        return c.catalog(p, rid=shop["id"], limits=rules)[0]


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
async def index():
    return FileResponse(ROOT / "static/index.html")


app.mount("/", remote)
