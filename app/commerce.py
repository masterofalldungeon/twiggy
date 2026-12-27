"""Deterministic catalogue, cart, checkout and simulated fulfilment."""

import json
import math
import os
import time
from typing import Literal

from pydantic import BaseModel

from .store import CITIES, ROOT, RuleError, account, digest, key, normalize, pack, read


def load(name):
    return json.loads((ROOT / "data" / f"{name}.json").read_text())


# No restaurant prose crosses the data boundary. Even a novel injection is inert.
shops = {
    r["id"]: {
        k: r[k]
        for k in (
            "id",
            "name",
            "city",
            "cuisine",
            "lat",
            "lng",
            "rating",
            "is_open",
            "price_band",
        )
    }
    for r in load("restaurants")
}
food = {d["id"]: d for d in load("dishes")}
if (
    len(shops) != 120
    or len(food) != 3000
    or not all(d["restaurant_id"] in shops for d in food.values())
):
    raise RuntimeError("Invalid catalogue")
MENU = {rid: [d for d in food.values() if d["restaurant_id"] == rid] for rid in shops}
DIETS = ("jain", "veg", "eggetarian", "nonveg")
STATES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
TTL = 300


class Dish(BaseModel):
    dish_id: str
    restaurant_id: str
    name: str
    price: int
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[str]
    spice_level: int
    rating: float
    prep_minutes: int
    eta_minutes: int


class Restaurant(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    distance_km: float
    dishes: list[Dish]


class Results(BaseModel):
    restaurants: list[Restaurant]
    matches: int


class Line(Dish):
    quantity: int
    line_total: int


class Cart(BaseModel):
    version: int
    restaurant_id: str | None
    restaurant: str | None
    items: list[Line]
    total: int
    budget: int
    eta_minutes: int
    destination: str
    warnings: list[str]


class Preview(Cart):
    confirmation_id: str
    expires_at: float
    requires_second_confirmation: bool
    stage: Literal["first_of_two", "final"]
    instruction: str


class Order(BaseModel):
    order_id: str
    status: Literal[
        "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
    ]
    created_at: float
    eta_minutes: int
    minutes_remaining: int
    total: int
    restaurant: str
    items: list[Line]


def distance(p, r):
    a, b = CITIES[p["city"]] if p["lat"] is None else (p["lat"], p["lng"])
    a, b, c, e = map(math.radians, [a, b, r["lat"], r["lng"]])
    h = (
        math.sin((a - c) / 2) ** 2
        + math.cos(a) * math.cos(c) * math.sin((b - e) / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(h))


def present(p, d):
    eta = d["prep_minutes"] + math.ceil(distance(p, shops[d["restaurant_id"]]) * 3)
    return Dish(**d, dish_id=d["id"], eta_minutes=eta)


def lookup(mapping, id):
    if id not in mapping:
        raise RuleError("NOT_FOUND", "That menu entry does not exist.", 404)
    return mapping[id]


def merge(a, b):
    try:
        exclusions = normalize((a.get("allergens") or []) + (b.get("allergens") or []))
    except ValueError as e:
        raise RuleError("UNKNOWN_ALLERGEN", str(e))
    merged = {
        "diet": min(
            a.get("diet") or "nonveg", b.get("diet") or "nonveg", key=DIETS.index
        ),
        "allergens": exclusions,
    }
    for field in ["max_total", "max_eta_minutes"]:
        vals = [x[field] for x in (a, b) if x.get(field) is not None]
        if vals:
            merged[field] = min(vals)
    return merged


def eligible(d, rules):
    diet = rules["diet"]
    if not d.get("veg_type") or not isinstance(d.get("allergens"), list):
        return "MISSING_DATA"
    if diet == "jain" and not d["jain_friendly"]:
        return "DIET_CONFLICT"
    if diet in ("jain", "veg") and d["veg_type"] != "veg":
        return "DIET_CONFLICT"
    if diet == "eggetarian" and d["veg_type"] == "nonveg":
        return "DIET_CONFLICT"
    if set(d["allergens"]) & set(rules["allergens"]):
        return "ALLERGEN_CONFLICT"
    return None


def catalog(
    p,
    query="",
    cuisine="",
    rid="",
    min_rating=0,
    min_spice=0,
    max_spice=5,
    max_price=None,
    limits=None,
    quantity=1,
    limit=20,
):
    rules = merge(p, limits or {})
    ceiling = min(p["budget"], rules.get("max_total", p["budget"]))
    found = []
    if rid:
        lookup(shops, rid)
    words = query.casefold().split()
    for r in shops.values():
        if r["city"] != p["city"] or (rid and r["id"] != rid):
            continue
        if not rid and (
            not r["is_open"]
            or r["rating"] < min_rating
            or cuisine.lower() not in r["cuisine"].lower()
        ):
            continue
        matches = []
        for d in MENU[r["id"]]:
            if eligible(d, rules) or not min_spice <= d["spice_level"] <= max_spice:
                continue
            if words and not any(
                all(w in field.casefold() for w in words)
                for field in (r["name"], d["name"], r["cuisine"], r["id"], d["id"])
            ):
                continue
            if max_price is not None and d["price"] > max_price:
                continue
            if d["price"] * quantity > ceiling:
                continue
            item = present(p, d)
            if item.eta_minutes <= rules.get("max_eta_minutes", 10000):
                matches.append(item)
        matches.sort(key=lambda d: (-d.rating, d.eta_minutes, d.price, d.dish_id))
        if matches or rid:
            found.append(
                Restaurant(
                    **r,
                    restaurant_id=r["id"],
                    distance_km=round(distance(p, r), 2),
                    dishes=matches,
                )
            )
    if rid and not found:
        raise RuleError(
            "CITY_MISMATCH", "That restaurant does not deliver to your city."
        )
    if not rid:
        found.sort(
            key=lambda r: (
                -r.dishes[0].rating,
                r.dishes[0].eta_minutes,
                r.restaurant_id,
            )
        )
    return found[:limit]


def state(db, uid):
    p = read(account(db, uid), "profile")
    row = db.execute("SELECT * FROM cart WHERE uid=?", (uid,)).fetchone()
    return p, read(row, "lines"), read(row, "limits"), row["rev"]


def snapshot(p, lines, limits, rev, strict=True):
    rules = merge(p, limits)
    budget = min(p["budget"], rules.get("max_total", p["budget"]))
    items = []
    restaurant = None
    warnings = []

    def check(code, text):
        if strict:
            raise RuleError(code, text)
        warnings.append(code + ": " + text)

    for id, q in lines.items():
        d = lookup(food, id)
        shop = shops[d["restaurant_id"]]
        if restaurant and shop != restaurant:
            check(
                "DIFFERENT_RESTAURANT",
                "Choose one restaurant per order. Clear your cart before switching.",
            )
        restaurant = shop
        if not shop["is_open"]:
            check("CLOSED", "This restaurant is closed.")
        if shop["city"] != p["city"]:
            check("CITY_MISMATCH", "That restaurant does not deliver to your city.")
        conflict = eligible(d, rules)
        if conflict:
            check(
                conflict, d["name"] + " conflicts with your dietary or allergy rules."
            )
        if not 1 <= q <= 99:
            check("QUANTITY", "Quantity must be between 1 and 99.")
        items.append(
            Line(**present(p, d).model_dump(), quantity=q, line_total=d["price"] * q)
        )
    total = sum(d.line_total for d in items)
    eta = max((d.eta_minutes for d in items), default=0)
    if total > budget:
        check(
            "BUDGET_EXCEEDED",
            f"₹{total} is ₹{total - budget} over your ₹{budget} limit.",
        )
    if eta > rules.get("max_eta_minutes", 10000):
        check("ETA_EXCEEDED", f"This would take {eta} minutes, above your time limit.")
    return Cart(
        version=rev,
        restaurant_id=restaurant and restaurant["id"],
        restaurant=restaurant and restaurant["name"],
        items=items,
        total=total,
        budget=budget,
        eta_minutes=eta,
        destination=p["address"] + ", " + p["city"],
        warnings=warnings,
    )


def save(db, uid, lines, limits):
    db.execute(
        "UPDATE cart SET lines=?,limits=?,rev=rev+1 WHERE uid=?",
        (pack(lines), pack(limits), uid),
    )
    db.execute("DELETE FROM quotes WHERE uid=?", (uid,))
    if not lines:
        db.execute("DELETE FROM groups WHERE uid=?", (uid,))


def tighten(db, uid, extra):
    p, lines, limits, _rev = state(db, uid)
    new = merge(limits, extra)
    if new == merge({}, limits):
        return
    rules = merge(p, new)
    safe = {i: n for i, n in lines.items() if not eligible(food[i], rules)}
    save(db, uid, safe, new)
    return len(safe) != len(lines)


def edit(
    db,
    uid,
    dish_id,
    quantity,
    mode,
    replace_dish_id=None,
    expected_version=None,
    extra=None,
    restaurant_id=None,
):
    p, lines, limits, rev = state(db, uid)
    if expected_version is not None and rev != expected_version:
        raise RuleError("STALE_CART", "The cart changed. Please review it again.")
    removing = mode in ("remove", "clear") or mode == "set" and quantity == 0
    if mode == "clear":
        lines, limits = {}, {}
    else:
        d = lookup(food, dish_id)
        if restaurant_id and d["restaurant_id"] != restaurant_id:
            raise RuleError("MISMATCH", "Dish and restaurant do not match.")
        if mode == "swap":
            if replace_dish_id not in lines:
                raise RuleError("NO_LINE", "Choose an item in your cart to replace.")
            old = lines.pop(replace_dish_id)
            quantity = quantity if quantity is not None else old
        if removing:
            if dish_id not in lines:
                raise RuleError("NO_LINE", "That item is not in your cart.")
            del lines[dish_id]
        else:
            qty = quantity if quantity is not None else 1
            if not 1 <= qty <= 99:
                raise RuleError("QUANTITY", "Choose 1 to 99 portions.")
            lines[dish_id] = qty if mode == "set" else lines.get(dish_id, 0) + qty
            limits = merge(limits, extra or {})
    result = snapshot(p, lines, limits, rev + 1, not removing)
    save(db, uid, lines, limits)
    return result


def valid(db, uid, token, cart):
    quote = db.execute(
        "SELECT * FROM quotes WHERE hash=? AND uid=?", (digest(token), uid)
    ).fetchone()
    if (
        not quote
        or quote["rev"] != cart.version
        or quote["snapshot"] != pack(cart.model_dump())
    ):
        raise RuleError(
            "PREVIEW_INVALID", "Get a fresh preview and confirm that exact cart."
        )
    if quote["expires"] <= time.time():
        raise RuleError(
            "PREVIEW_EXPIRED", "Preview expired. Please review your cart again."
        )
    return quote


def preview(db, uid, previous=None):
    cart = snapshot(*state(db, uid))
    if not cart.items:
        raise RuleError("EMPTY_CART", "Add a dish first.")
    stage = "first_of_two" if cart.total > 2000 else "final"
    if previous:
        if valid(db, uid, previous, cart)["stage"] != "first_of_two":
            raise RuleError("WRONG_STAGE", "Get a new preview.")
        stage = "final"
    code = key()
    expires = time.time() + TTL
    db.execute(
        "INSERT OR REPLACE INTO quotes VALUES(?,?,?,?,?,?)",
        (digest(code), uid, cart.version, pack(cart.model_dump()), expires, stage),
    )
    first = stage == "first_of_two"
    return Preview(
        **cart.model_dump(),
        confirmation_id=code,
        expires_at=expires,
        stage=stage,
        requires_second_confirmation=first,
        instruction="Ask once about the amount. After yes call preview_order with previous_confirmation_id, then ask again."
        if first
        else "Show this preview. Only after a new explicit yes call place_order.",
    )


def place(db, uid, confirmation_id):
    cart = snapshot(*state(db, uid))
    quote = valid(db, uid, confirmation_id, cart)
    if quote["stage"] != "final":
        raise RuleError(
            "SECOND_APPROVAL_REQUIRED",
            "After first yes call preview_order with previous_confirmation_id and ask again.",
        )
    order_id = "TW-" + key()[:12]
    speed = max(1, min(600, float(os.getenv("SIM_SPEED", "60"))))
    db.execute(
        "INSERT INTO orders VALUES(?,?,?,?,?,NULL,?)",
        (order_id, uid, quote["snapshot"], quote["hash"], time.time(), speed),
    )
    save(db, uid, {}, {})
    return track(db, uid, order_id)


def describe(row, now=None):
    c = Cart.model_validate_json(row["receipt"])
    now = time.time() if now is None else now
    elapsed = max(0, (now - row["created"]) * row["speed"] / 60)
    prep = max(i.prep_minutes for i in c.items)
    stage = sum(
        elapsed >= m
        for m in (min(1, prep * 0.1), min(2, prep * 0.3), prep, c.eta_minutes)
    )
    return Order(
        order_id=row["id"],
        status="CANCELLED" if row["cancelled"] else STATES[stage],
        created_at=row["created"],
        total=c.total,
        items=c.items,
        restaurant=c.restaurant,
        eta_minutes=c.eta_minutes,
        minutes_remaining=0
        if row["cancelled"]
        else max(0, math.ceil(c.eta_minutes - elapsed)),
    )


def track(db, uid, order_id, cancel=False):
    row = db.execute(
        "SELECT * FROM orders WHERE id=? AND uid=?", (order_id, uid)
    ).fetchone()
    if not row:
        raise RuleError("ORDER_NOT_FOUND", "Order not found.", 404)
    result = describe(row)
    if cancel and not row["cancelled"]:
        if result.status not in STATES[:2]:
            raise RuleError("TOO_LATE", "The kitchen has started preparing this order.")
        db.execute(
            "UPDATE orders SET cancelled=? WHERE id=? AND uid=?",
            (time.time(), order_id, uid),
        )
        return track(db, uid, order_id)
    return result
