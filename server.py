"""Browser and commerce HTTP API, streamed conversations and remote MCP."""

import asyncio
import json
import time
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.routing import Route

import commerce
import protocol
from genie import Turn, moment
from store import (
    ALLERGENS,
    BASE,
    CITIES,
    Problem,
    Profile,
    allow_auth_attempt,
    chat_turn_lock,
    connect,
    create,
    digest,
    identify,
    init,
    key,
    meal_rules,
    user,
)
from voice import transcribe


@asynccontextmanager
async def lifespan(app):
    init()
    try:
        async with protocol.mcp.session_manager.run():
            yield
    finally:
        from postgres import shutdown

        shutdown()


app = FastAPI(title="Twiggy Genie", lifespan=lifespan)


class McpEndpoint:
    async def __call__(self, scope, receive, send):
        await protocol.endpoint(scope, receive, send)


app.router.routes.append(
    Route("/mcp", McpEndpoint(), methods=["GET", "POST", "DELETE"])
)
app.mount("/assets", StaticFiles(directory=BASE / "web"), name="assets")


@app.exception_handler(Problem)
async def bad(request, error):
    return JSONResponse({"detail": str(error)}, status_code=409)


def owner(request):
    uid = identify(request.headers.get("authorization"))
    if not uid:
        raise HTTPException(
            401, "Sign in to continue", headers={"WWW-Authenticate": "Bearer"}
        )
    return uid


@app.get("/")
def index():
    return FileResponse(BASE / "web/index.html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "restaurants": len(commerce.restaurants),
        "dishes": len(commerce.dishes),
    }


@app.post("/api/voice/transcribe")
async def voice_note(request: Request):
    await asyncio.to_thread(owner, request)
    return await transcribe(request)


@app.get("/api/config")
def config():
    return {
        "cities": list(CITIES),
        "allergens": ALLERGENS,
        "cuisines": sorted({r["cuisine"] for r in commerce.restaurants.values()}),
        "moment": moment(),
    }


@app.post("/api/eval/token")
def token(profile: Profile):
    return create(profile)


class Credentials(BaseModel):
    email: str = Field(
        min_length=5, max_length=130, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )
    password: str = Field(min_length=8, max_length=128)
    profile: Profile = Field(default_factory=Profile)


@app.post("/api/auth/signup")
def signup(body: Credentials, request: Request):
    host = request.client.host if request.client else "unknown"
    if not allow_auth_attempt("signup", host, 60) or not allow_auth_attempt(
        "signup", body.email.casefold()
    ):
        raise HTTPException(
            429,
            "Too many attempts. Try again in five minutes.",
            headers={"Retry-After": "300"},
        )
    try:
        return create(body.profile, body.email.casefold(), body.password)
    except Exception as e:
        if type(e).__name__ == "UniqueViolation":
            raise Problem("That email is already registered") from None
        raise


@app.post("/api/auth/login")
def login(body: Credentials, request: Request):
    host = request.client.host if request.client else "unknown"
    if not allow_auth_attempt("login", host, 60) or not allow_auth_attempt(
        "login", body.email.casefold()
    ):
        raise HTTPException(
            429,
            "Too many attempts. Try again in five minutes.",
            headers={"Retry-After": "300"},
        )
    try:
        return create(body.profile, body.email.casefold(), body.password, True)
    except Problem:
        raise HTTPException(401, "Invalid credentials") from None


@app.post("/api/auth/logout")
def logout(request: Request):
    owner(request)
    with connect(True) as db:
        db.execute(
            "DELETE FROM sessions WHERE token=?",
            (digest(request.headers["authorization"].split()[1]),),
        )
    return {"signed_out": True}


@app.get("/api/me")
def me(request: Request):
    uid = owner(request)
    with connect() as db:
        row = user(db, uid)
        rules = meal_rules(db, uid)
        orders = commerce.read_history(db, uid)
        pending = row["chat"].get("pending")
        if pending:
            valid = db.execute(
                "SELECT id FROM quotes WHERE id=? AND owner=? AND version=? AND expires>?",
                (pending["confirmation_id"], uid, row["version"], time.time()),
            ).fetchone()
            if not valid:
                pending = None
    return {
        "meal_rules": rules,
        "profile": row["profile"],
        "cart": commerce.build_cart(row, check_diet=False),
        "orders": orders,
        "offers": row["chat"].get("offers", []),
        "pending": pending,
    }


@app.put("/api/me")
def preferences(profile: Profile, request: Request):
    uid = owner(request)
    with connect(True) as db:
        row = user(db, uid)
        row["profile"] = profile.model_dump()
        commerce.build_cart(row)
        db.execute(
            "UPDATE users SET profile=?,version=version+1,chat='{}' WHERE id=?",
            (profile.model_dump_json(), uid),
        )
    return profile


def menu_filters(
    cuisine: str | None = None,
    veg: bool = False,
    max_price: int | None = Query(None, ge=0),
    min_rating: float = Query(0, ge=0, le=5),
    max_eta: int | None = Query(None, ge=0),
    query: str = Query("", max_length=150),
):
    return dict(
        cuisine=cuisine,
        veg=veg,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        query=query,
    )


@app.get("/api/restaurants")
def restaurants(request: Request, filters: dict = Depends(menu_filters)):
    return commerce.search(owner(request), **filters)


@app.get("/api/restaurants/{rid}/menu")
def menu(rid: str, request: Request, filters: dict = Depends(menu_filters)):
    return commerce.search(owner(request), restaurant_id=rid, **filters)


@app.get("/api/cart")
def cart(request: Request):
    return commerce.view(owner(request))


@app.post("/api/cart/items")
async def cart_edit(request: Request, body: dict):
    await asyncio.to_thread(owner, request)
    return await protocol.invoke(request.headers["authorization"], "add_to_cart", body)


@app.post("/api/orders/preview")
def preview(request: Request):
    return commerce.preview(owner(request))


class Placement(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


@app.post("/api/orders")
def place(body: Placement, request: Request):
    return commerce.place(owner(request), **body.model_dump())


@app.get("/api/orders")
def orders(request: Request):
    return commerce.history(owner(request))


@app.get("/api/orders/{oid}")
def track(oid: str, request: Request):
    return commerce.order(owner(request), oid)


@app.post("/api/orders/{oid}/cancel")
def cancel(oid: str, request: Request):
    return commerce.order(owner(request), oid, True)


@app.get("/api/events/orders")
async def watch(request: Request):
    uid = await asyncio.to_thread(owner, request)

    async def updates():
        previous = None
        for _ in range(30):
            rows = await asyncio.to_thread(commerce.history, uid)
            current = json.dumps([r.model_dump() for r in rows])
            if current != previous:
                yield "data: " + current + "\n\n"
                previous = current
            if not any(r.status not in ("DELIVERED", "CANCELLED") for r in rows):
                break
            await asyncio.sleep(2)

    return StreamingResponse(
        updates(), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
    )


class Chat(BaseModel):
    message: str = Field("", max_length=1500)
    action: Literal[
        "chat",
        "add",
        "menu_add",
        "plus",
        "minus",
        "remove",
        "clear",
        "reset",
        "preview",
        "track",
        "cancel",
    ] = "chat"
    dish_id: str | None = Field(None, max_length=100)
    version: int | None = None
    confirmation_id: str | None = Field(None, max_length=100)


@app.post("/api/chat")
async def chat(body: Chat, request: Request):
    uid = await asyncio.to_thread(owner, request)
    queue = asyncio.Queue()

    async def send(event, data):
        await queue.put(
            json.dumps({"event": event, "data": data}, ensure_ascii=False) + "\n"
        )

    async def generate():
        async def work():
            try:
                async with chat_turn_lock(uid):
                    turn = await asyncio.to_thread(
                        Turn, uid, request.headers["authorization"], send
                    )
                    await turn.respond(
                        body.message,
                        body.action,
                        body.dish_id,
                        body.version,
                        body.confirmation_id,
                    )
            except Exception:
                await send(
                    "failure",
                    "Could not complete this turn. Check your cart before retrying.",
                )
                raise
            finally:
                await queue.put(None)

        task = asyncio.create_task(work())
        try:
            while (chunk := await queue.get()) is not None:
                yield chunk
        finally:
            # Finish an accepted turn before releasing its account lock, even
            # when the client stops reading the stream.
            await asyncio.shield(asyncio.gather(task, return_exceptions=True))

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@app.post("/api/group")
def group(request: Request):
    uid = owner(request)
    with connect(True) as db:
        code = key()
        db.execute("UPDATE users SET group_key=? WHERE id=?", (code, uid))
    return {"path": "/?group=" + code}


def group_owner(code):
    with connect() as db:
        row = db.execute("SELECT id FROM users WHERE group_key=?", (code,)).fetchone()
    if not row:
        raise HTTPException(404, "Group link expired")
    return row["id"]


@app.get("/api/group/{code}")
def group_view(code: str):
    uid = group_owner(code)
    cart = commerce.view(uid)
    data = commerce.search(
        uid, restaurant_id=cart.items[0].restaurant_id if cart.items else None, limit=50
    )
    names = {r.id: r.name for r in data.restaurants}
    return {
        "cart": cart,
        "options": [
            d.model_dump() | {"restaurant": names[d.restaurant_id]} for d in data.dishes
        ],
    }


class Contribution(BaseModel):
    dish_id: str
    quantity: int = Field(1, ge=1, le=10)
    expected_version: int


@app.post("/api/group/{code}")
def contribute(code: str, body: Contribution):
    return commerce.edit(group_owner(code), **body.model_dump(), group=code)
