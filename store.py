"""Durable account, cart and order state. All writes occur inside short SQL transactions."""

import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, model_validator

load_dotenv()
BASE = Path(__file__).parent
DATA = BASE / "data" / "twiggy_genie_v1"
DB = os.getenv("TWIGGY_DB", str(BASE / "twiggy.sqlite"))
CITIES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Delhi": (28.6139, 77.209),
    "Hyderabad": (17.385, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]
passwords = PasswordHasher()


class Problem(ValueError):
    pass


class Profile(BaseModel):
    name: str = Field(default="Guest", min_length=1, max_length=50)
    city: str = "Bengaluru"
    address: str = Field(default="City centre", min_length=1, max_length=150)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    diet: Diet = "nonveg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    budget: int | None = Field(None, ge=1, le=1000000)

    @field_validator("city")
    @classmethod
    def validate_city(cls, v):
        city = v.strip().title().replace("Bangalore", "Bengaluru")
        if city not in CITIES:
            raise ValueError("Unsupported city")
        return city

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, values):
        result = set()
        for v in values:
            a = v.strip().lower().replace(" ", "_").replace("-", "_").removesuffix("s")
            if a in {"nut", "groundnut"}:
                result.update(["peanut", "tree_nut"] if a == "nut" else ["peanut"])
            else:
                result.add(
                    {"milk": "dairy", "soya": "soy", "wheat": "gluten"}.get(a, a)
                )
        if result.difference(ALLERGENS):
            raise ValueError("Unsupported allergen. Check the catalog declarations.")
        return sorted(result)

    @model_validator(mode="after")
    def coordinates(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Supply both coordinates or neither")
        return self


def key():
    return secrets.token_urlsafe(26)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def connect(write=False):
    if os.getenv("DATABASE_URL"):
        from postgres import transaction

        with transaction(os.environ["DATABASE_URL"], write) as db:
            yield db
        return
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def chat_turn_lock(uid):
    """Serialize complete chat turns across workers without locking cart transactions."""
    url = os.getenv("DATABASE_URL")
    if url:
        from psycopg import AsyncConnection

        # Use a dedicated transaction: tool calls need independent connections,
        # even when all the application's pooled connections are busy.
        lock_id = int.from_bytes(
            hashlib.sha256(uid.encode()).digest()[:8], "big", signed=True
        )
        async with await AsyncConnection.connect(url, connect_timeout=10) as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(%s)", (lock_id,))
            yield
        return

    # A separate SQLite file per account keeps the application's DB writable.
    # SQLite releases the reservation on close or process exit.
    directory = Path(str(DB) + ".chat-locks")
    directory.mkdir(exist_ok=True)
    conn = sqlite3.connect(directory / digest(uid), timeout=0)
    try:
        while True:
            try:
                conn.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
                await asyncio.sleep(0.05)
        yield
    finally:
        conn.close()


def init():
    with connect(True) as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(
            id TEXT PRIMARY KEY, email TEXT UNIQUE, password TEXT, profile TEXT NOT NULL,
            cart TEXT NOT NULL DEFAULT '{}', version INTEGER NOT NULL DEFAULT 0,
            chat TEXT NOT NULL DEFAULT '{}', group_key TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY, owner TEXT REFERENCES users(id), expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS quotes(
            id TEXT PRIMARY KEY, owner TEXT REFERENCES users(id), version INTEGER,
            total INTEGER, expires REAL, extra INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orders(
            id TEXT PRIMARY KEY, owner TEXT REFERENCES users(id), quote TEXT UNIQUE REFERENCES quotes(id),
            created REAL, snapshot TEXT NOT NULL, cancelled REAL);
        CREATE INDEX IF NOT EXISTS history ON orders(owner,created);
        CREATE TABLE IF NOT EXISTS auth_attempts(
            bucket TEXT PRIMARY KEY, window_start INTEGER NOT NULL, attempts INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS daily_model_calls(day TEXT PRIMARY KEY, calls INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS meal_rules(owner TEXT PRIMARY KEY REFERENCES users(id), rules TEXT NOT NULL);
        """)


def meal_rules(db, uid):
    row = db.execute("SELECT rules FROM meal_rules WHERE owner=?", (uid,)).fetchone()
    return json.loads(row["rules"]) if row else {}


def declare_meal_rules(
    uid, changes, personal_allergens=(), *, tighten=False, resolves_unknown=False
):
    """Serialize declarations with cart writes and invalidate earlier approvals."""
    with connect(bool(changes)) as db:
        profile_changed = False
        if changes:
            current = user(db, uid)
            if personal_allergens:
                profile = current["profile"]
                saved = sorted(set(profile["allergens"]).union(personal_allergens))
                if saved != profile["allergens"]:
                    profile["allergens"] = saved
                    db.execute(
                        "UPDATE users SET profile=? WHERE id=?",
                        (json.dumps(profile), uid),
                    )
                    profile_changed = True
        old = meal_rules(db, uid)
        rules = old | changes
        if tighten:
            for key in ("max_price", "max_eta"):
                if key in old and key in changes:
                    rules[key] = min(old[key], changes[key])
        for name in ("allergens", "unverified"):
            if name in changes:
                combined = set(old.get(name, [])) | set(changes[name])
                rules[name] = sorted(combined)
        if (
            resolves_unknown
            and changes.get("allergens")
            and "unspecified ingredient" not in changes.get("unverified", [])
            and "unspecified ingredient" in rules.get("unverified", [])
        ):
            rules["unverified"] = [
                v for v in rules["unverified"] if v != "unspecified ingredient"
            ]
        if "diet" in changes and "diet" in old:
            order = ["nonveg", "eggetarian", "veg", "jain"]
            rules["diet"] = max([old["diet"], changes["diet"]], key=order.index)
        if rules != old:
            db.execute(
                "INSERT INTO meal_rules(owner,rules) VALUES(?,?) ON CONFLICT(owner) DO UPDATE SET rules=excluded.rules",
                (uid, json.dumps(rules)),
            )
        if rules != old or profile_changed:
            db.execute(
                "UPDATE quotes SET expires=0 WHERE owner=? AND expires>?",
                (uid, time.time()),
            )
        return rules


def reserve_model_call():
    """A conditional upsert keeps the public endpoint within a global daily limit."""
    day = time.strftime("%Y-%m-%d", time.gmtime())
    with connect(True) as db:
        row = db.execute(
            """INSERT INTO daily_model_calls(day,calls) VALUES(?,1)
            ON CONFLICT(day) DO UPDATE SET calls=daily_model_calls.calls+1
            WHERE daily_model_calls.calls<50 RETURNING calls""",
            (day,),
        ).fetchone()
    return bool(row)


def allow_auth_attempt(operation, identity, limit=10):
    """Reserve a slot before doing expensive password work across workers."""
    window = int(time.time()) // 300
    with connect(True) as db:
        db.execute("DELETE FROM auth_attempts WHERE window_start < ?", (window,))
        row = db.execute(
            """INSERT INTO auth_attempts(bucket, window_start, attempts) VALUES(?,?,1)
               ON CONFLICT(bucket) DO UPDATE SET attempts=auth_attempts.attempts+1
               WHERE auth_attempts.attempts < ? RETURNING attempts""",
            (digest(f"{operation}:{identity}:{window}"), window, limit),
        ).fetchone()
    return row is not None


def create(profile, email=None, password=None, login=False):
    token, uid = key(), key()
    hashed = passwords.hash(password) if password and not login else None
    if login:
        with connect() as db:
            row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        try:
            if not row or not passwords.verify(row["password"], password):
                raise Problem("Invalid credentials")
        except VerificationError:
            raise Problem("Invalid credentials") from None
        uid = row["id"]
    with connect(True) as db:
        if not login:
            try:
                db.execute(
                    "INSERT INTO users(id,email,password,profile) VALUES(?,?,?,?)",
                    (uid, email, hashed, profile.model_dump_json()),
                )
            except sqlite3.IntegrityError:
                raise Problem("That email is already registered") from None
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (digest(token), uid, time.time() + 86400 * 7),
        )
    return {"token": token}


def identify(header):
    kind, _, token = (header or "").partition(" ")
    if kind.lower() != "bearer" or not token:
        return None
    with connect() as db:
        row = db.execute(
            "SELECT owner FROM sessions WHERE token=? AND expires>?",
            (digest(token), time.time()),
        ).fetchone()
    return row["owner"] if row else None


def user(db, uid):
    row = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not row:
        raise Problem("Sign in again")
    return dict(row) | {k: json.loads(row[k]) for k in ("profile", "chat", "cart")}
