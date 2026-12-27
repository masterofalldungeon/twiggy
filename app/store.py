"""SQLite transactions and account sessions. A single writer serializes checkout."""

import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[1]
DB = os.getenv("TWIGGY_DB", str(ROOT / "var/twiggy.sqlite"))
actor = ContextVar("actor")
CITIES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Hyderabad": (17.385, 78.4867),
    "Delhi": (28.6139, 77.209),
    "Pune": (18.5204, 73.8567),
    "Chennai": (13.0827, 80.2707),
}
Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
ALLERGENS = {"peanut", "tree_nut", "shellfish", "dairy", "gluten", "soy", "egg"}


def normalize(values):
    aliases = {
        "peanuts": "peanut",
        "groundnut": "peanut",
        "groundnuts": "peanut",
        "tree_nuts": "tree_nut",
        "milk": "dairy",
        "soya": "soy",
        "eggs": "egg",
        "wheat": "gluten",
        "prawn": "shellfish",
        "prawns": "shellfish",
        "cashew": "tree_nut",
        "almond": "tree_nut",
    }
    names = set()
    for raw in values:
        x = raw.lower().strip().replace(" ", "_").replace("-", "_")
        if x in ("nuts", "nut"):
            names.update(["peanut", "tree_nut"])
        else:
            names.add(aliases.get(x, x))
    if not names <= ALLERGENS:
        raise ValueError(
            "Cannot verify these exclusions from the menu: "
            + ", ".join(sorted(names - ALLERGENS))
        )
    return sorted(names)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    city: str = "Bengaluru"
    address: str = Field(default="City centre", min_length=1, max_length=180)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    budget: int = Field(default=500, ge=1, le=1000000)

    @field_validator("city")
    @classmethod
    def city_name(cls, v):
        name = {"bangalore": "Bengaluru", "new delhi": "Delhi", "bombay": "Mumbai"}.get(
            v.lower(), v.title()
        )
        if name not in CITIES:
            raise ValueError("Choose one of the six supported cities")
        return name

    @field_validator("allergens")
    @classmethod
    def excluded(cls, v):
        return normalize(v)

    @model_validator(mode="after")
    def pin(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both coordinates")
        if self.lat is not None and any(
            abs(x - y) > 0.8 for x, y in zip((self.lat, self.lng), CITIES[self.city])
        ):
            raise ValueError("Choose a delivery pin in your city")
        return self


class RuleError(Exception):
    def __init__(self, code, message, status=409):
        self.code, self.message, self.status = code, message, status
        super().__init__(code + ": " + message)


def key():
    return secrets.token_urlsafe(28)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def pack(obj):
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def read(row, field):
    return json.loads(row[field])



DATABASE_URL = os.getenv("DATABASE_URL")

class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        import psycopg
        if sql.startswith("INSERT OR REPLACE INTO quotes"):
            sql = sql.replace("INSERT OR REPLACE", "INSERT") + (
                " ON CONFLICT (uid) DO UPDATE SET hash=EXCLUDED.hash,"
                " rev=EXCLUDED.rev,snapshot=EXCLUDED.snapshot,"
                " expires=EXCLUDED.expires,stage=EXCLUDED.stage"
            )
        elif sql.startswith("INSERT OR REPLACE INTO groups"):
            sql = sql.replace("INSERT OR REPLACE", "INSERT") + (
                " ON CONFLICT (uid) DO UPDATE SET hash=EXCLUDED.hash,"
                " expires=EXCLUDED.expires"
            )
        try:
            return self.connection.execute(sql.replace("?", "%s"), params)
        except psycopg.IntegrityError as exc:
            raise sqlite3.IntegrityError(str(exc)) from exc


@contextmanager
def postgres_tx(write=False):
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=10) as con:
        if write:
            con.execute("SELECT pg_advisory_xact_lock(724813)")
        yield PostgresConnection(con)


def postgres_init():
    with postgres_tx(True) as db:
        schema = """
        
        CREATE TABLE IF NOT EXISTS users(
            id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,profile TEXT NOT NULL,
            kind TEXT NOT NULL,created DOUBLE PRECISION NOT NULL,chat TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS sessions(
            hash TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
            scope TEXT NOT NULL,expires DOUBLE PRECISION NOT NULL);
        CREATE TABLE IF NOT EXISTS cart(
            uid TEXT PRIMARY KEY REFERENCES users ON DELETE CASCADE,rev INTEGER DEFAULT 0,
            lines TEXT DEFAULT '{}',limits TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS quotes(
            hash TEXT PRIMARY KEY,uid TEXT UNIQUE REFERENCES users ON DELETE CASCADE,
            rev INTEGER,snapshot TEXT,expires DOUBLE PRECISION,stage TEXT);
        CREATE TABLE IF NOT EXISTS orders(
            id TEXT PRIMARY KEY,uid TEXT REFERENCES users ON DELETE CASCADE,receipt TEXT,
            quote TEXT UNIQUE,created DOUBLE PRECISION,cancelled DOUBLE PRECISION,speed DOUBLE PRECISION);
        CREATE INDEX IF NOT EXISTS history ON orders(uid,created DESC);
        CREATE TABLE IF NOT EXISTS groups(
            hash TEXT PRIMARY KEY,uid TEXT UNIQUE REFERENCES users ON DELETE CASCADE,expires DOUBLE PRECISION);
        """
        for statement in schema.split(";"):
            if statement.strip():
                db.execute(statement)
        db.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        db.execute("DELETE FROM users WHERE kind!='member' AND created<?",
                   (time.time() - 7 * 86400,))


@contextmanager
def tx(write=False):
    if DATABASE_URL:
        with postgres_tx(write) as db:
            yield db
        return
    con = sqlite3.connect(DB, timeout=8, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init():
    if DATABASE_URL:
        postgres_init()
        return
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB) as db:
        db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS users(
            id TEXT PRIMARY KEY,email TEXT UNIQUE,password TEXT,profile TEXT NOT NULL,
            kind TEXT NOT NULL,created REAL NOT NULL,chat TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS sessions(
            hash TEXT PRIMARY KEY,uid TEXT NOT NULL REFERENCES users ON DELETE CASCADE,
            scope TEXT NOT NULL,expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS cart(
            uid TEXT PRIMARY KEY REFERENCES users ON DELETE CASCADE,rev INTEGER DEFAULT 0,
            lines TEXT DEFAULT '{}',limits TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS quotes(
            hash TEXT PRIMARY KEY,uid TEXT UNIQUE REFERENCES users ON DELETE CASCADE,
            rev INTEGER,snapshot TEXT,expires REAL,stage TEXT);
        CREATE TABLE IF NOT EXISTS orders(
            id TEXT PRIMARY KEY,uid TEXT REFERENCES users ON DELETE CASCADE,receipt TEXT,
            quote TEXT UNIQUE,created REAL,cancelled REAL,speed REAL);
        CREATE INDEX IF NOT EXISTS history ON orders(uid,created DESC);
        CREATE TABLE IF NOT EXISTS groups(
            hash TEXT PRIMARY KEY,uid TEXT UNIQUE REFERENCES users ON DELETE CASCADE,expires REAL);
        """)
        db.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        db.execute(
            "DELETE FROM users WHERE kind!='member' AND created<?",
            (time.time() - 7 * 86400,),
        )


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + ":"
        + hashlib.scrypt(
            password.encode(), salt=salt.encode(), n=32768, r=8, p=1, maxmem=67108864
        ).hex()
    )


def issue(db, uid, scope):
    token = key()
    db.execute(
        "INSERT INTO sessions VALUES(?,?,?,?)",
        (
            digest(token),
            uid,
            scope,
            time.time() + (86400 if scope == "eval" else 604800),
        ),
    )
    return token


def create(profile, kind="eval", email=None, password=None):
    uid = key()
    password = password_hash(password) if password else None
    with tx(True) as db:
        try:
            db.execute(
                "INSERT INTO users(id,email,password,profile,kind,created) VALUES(?,?,?,?,?,?)",
                (uid, email, password, pack(profile.model_dump()), kind, time.time()),
            )
        except sqlite3.IntegrityError:
            raise RuleError("ACCOUNT_EXISTS", "Email already registered.")
        db.execute("INSERT INTO cart(uid) VALUES(?)", (uid,))
        return issue(db, uid, "eval" if kind == "eval" else "browser")


def identify(token, bearer):
    with tx() as db:
        row = db.execute(
            "SELECT uid,scope FROM sessions WHERE hash=? AND expires>?",
            (digest(token), time.time()),
        ).fetchone()
        if row and (row["scope"] != "browser") == bearer:
            return row["uid"]
    raise RuleError(
        "UNAUTHORIZED", "Please sign in or supply a valid bearer token.", 401
    )


def account(db, uid):
    user = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not user:
        raise RuleError("UNAUTHORIZED", "Please sign in again.", 401)
    return user
