"""A bounded ordering agent. Only the confirmation branch can place an order."""

import json
import os
import re

import httpx

from . import commerce as c
from .store import RuleError, account, actor, digest, key, pack, read, tx
from .tools import invoke

YES = {
    "yes",
    "yes please",
    "yes place it",
    "yes place the order",
    "confirm",
    "haan",
    "ha",
    "haan ji",
    "हाँ",
    "place it",
    "yes i confirm",
}
CATEGORIES = {
    "north indian": "North Indian",
    "south indian": "South Indian",
    "chinese": "Chinese",
    "dessert": "Desserts",
    "sweets": "Desserts",
    "healthy": "Healthy",
    "seafood": "Seafood",
    "street food": "Street Food",
}
DISHES = sorted(
    {d["name"].split(" (")[0].lower() for d in c.food.values()}
    | {
        "biryani",
        "paneer",
        "dosa",
        "rice",
        "noodles",
        "khichdi",
        "idli",
        "chaat",
        "chicken",
        "prawn",
        "curry",
        "salad",
        "fish",
        "paratha",
        "vada",
        "thali",
        "brownie",
        "pizza",
        "burger",
        "momos",
        "pasta",
        "sushi",
    }
    | {
        "chicken biryani",
        "veg biryani",
        "fried rice",
        "paneer butter masala",
        "masala dosa",
    },
    key=lambda x: (-len(x), x),
)
ALLERGY_WORDS = {
    "peanut": r"peanuts?|groundnuts?|mungfali|moongfali",
    "tree_nut": r"tree[ _-]?nuts?|cashews?|almonds?|walnuts?",
    "shellfish": r"shellfish|prawns?|shrimp|crab",
    "gluten": r"gluten|wheat",
    "egg": r"eggs?|anda",
    "dairy": r"dairy|milk|doodh|cheese",
    "soy": r"soy|soya",
}
NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "ten": 10,
    "ek": 1,
    "do": 2,
    "teen": 3,
}


def clean(text):
    return re.sub(r"\s+", " ", text.lower().replace("’", "'")).strip(" .!,")


def amount(text):
    m = re.search(
        r"\b(?:under|below|less than|up to|upto|within|budget(?: of| is| to)?|at most|max(?:imum)?)\s*(?:rs\.?|inr|₹)?\s*(\d[\d,]*)(?![\d,])(?!\s*(?:min|hour))",
        text,
    )
    if m:
        return int(m[1].replace(",", "")) - int(
            m[0].startswith(("under", "below", "less"))
        )
    m = re.search(
        r"\b(\d+)\s*(?:ke andar|tak|rupees)|(?:₹|rs\.?|inr)\s*(\d[\d,]*)", text
    )
    return int((m[1] or m[2]).replace(",", "")) if m else None


def constraints(text):
    exclusions = []
    for name, pattern in ALLERGY_WORDS.items():
        term = r"\b(?:" + pattern + r")\b"
        if re.search(
            r"(?:no |avoid |without |allerg\w* |exclude |bina |free of |can't eat |don't eat )[^,.]{0,32}"
            + term
            + "|"
            + term
            + r"[ -]*(?:free|allergy|se allergy|nahi|mat)",
            text,
        ):
            exclusions.append(name)
    if re.search(
        r"\b(?:(?:no|without|avoid|allergic to) nuts?|nuts?[ -](?:free|allergy))\b",
        text,
    ):
        exclusions += ["tree_nut", "peanut"]
    if "vegan" in text:
        exclusions.append("dairy")
    if re.search(r"\b(jain|no onion|no garlic)\b", text):
        diet = "jain"
    elif "eggetarian" in text:
        diet = "eggetarian"
    elif re.search(
        r"\b(veg|vegetarian|vegan|shakahari)\b",
        re.sub(r"\bnon[ -]?veg(etarian)?", "", text),
    ):
        diet = "veg"
    else:
        diet = None
    m = re.search(r"(\d+)\s*(?:min|minute)", text)
    return {
        "diet": diet,
        "allergens": sorted(set(exclusions)),
        "max_total": amount(text),
        "max_eta_minutes": int(m[1]) if m else None,
    }


def quantity(text):
    m = re.search(
        r"\b(\d+|one|two|three|four|five|ten|ek|teen|do)\b(?!\s*(?:min|hour|rupees|ke andar|tak))",
        re.sub(
            r"(?:₹|rs\.?|inr|under|within|below|less than|up to|upto|budget(?: of| is| to)?|at most|max(?:imum)?)\s*[\d,]+",
            "",
            text,
        ),
    )
    if (
        m
        and m[1] == "do"
        and not re.search(r"\bdo (?:plate|log|portion|dosa|biryani|paneer|thali)", text)
    ):
        return None
    return (int(m[1]) if m[1].isdigit() else NUMBERS[m[1]]) if m else None


def latest(uid, usual=False, shop=""):
    with tx() as db:
        orders = db.execute(
            "SELECT * FROM orders WHERE uid=? ORDER BY created DESC LIMIT 50", (uid,)
        ).fetchall()
    for row in orders:
        order = c.describe(row)
        if usual and (
            order.status != "DELIVERED" or shop and order.restaurant.lower() != shop
        ):
            continue
        return order


async def model_hint(text):
    """Optional read-only search planning. The model never sees restaurant prose or checkout authority."""
    secret = os.getenv("GENIE_MODEL_KEY")
    if not secret:
        return None
    tool = {
        "type": "function",
        "function": {
            "name": "find_food",
            "description": "Suggest one dish search term for the request. Use empty when ambiguous.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "enum": [""] + DISHES}},
                "required": ["query"],
            },
        },
    }
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            result = await client.post(
                os.getenv(
                    "GENIE_MODEL_URL", "https://api.openai.com/v1/chat/completions"
                ),
                headers={"Authorization": "Bearer " + secret},
                json={
                    "model": os.getenv("GENIE_MODEL", "gpt-4.1-mini"),
                    "messages": [{"role": "user", "content": text}],
                    "tools": [tool],
                    "tool_choice": "required",
                },
            )
            arg = result.json()["choices"][0]["message"]["tool_calls"][0]["function"][
                "arguments"
            ]
            query = json.loads(arg)["query"]
            return query if query in DISHES else None
    except (httpx.HTTPError, KeyError, TypeError, IndexError, ValueError):
        return None


class Turn:
    def __init__(self, emit):
        self.uid = actor.get()
        self.emit = emit
        with tx() as db:
            self.chat = read(account(db, self.uid), "chat")
            self.profile, self.lines, self.limits, self.rev = c.state(db, self.uid)
        self.hindi = False

    def persist(self):
        with tx(True) as db:
            db.execute(
                "UPDATE users SET chat=? WHERE id=?", (pack(self.chat), self.uid)
            )

    async def call(self, name, **args):
        self.emit("tool", {"name": name})
        try:
            data = await invoke(name, args)
        except RuleError as exc:
            self.emit("trace", {"name": name, "ok": False, "summary": exc.message})
            raise
        summary = (
            f"{data['matches']} eligible dishes"
            if name == "search_restaurants"
            else f"{len(data['dishes'])} menu items"
            if name == "get_menu"
            else f"{data['status'].lower().replace('_', ' ')} · ₹{data['total']}"
            if "status" in data
            else f"{sum(x['quantity'] for x in data['items'])} portions · ₹{data['total']}"
        )
        self.emit("trace", {"name": name, "ok": True, "summary": summary})
        if name in ("view_cart", "add_to_cart"):
            self.emit("cart", data)
        return data

    async def quote(self, previous=None):
        result = await self.call("preview_order", previous_confirmation_id=previous)
        self.chat["pending"] = result.pop("confirmation_id")
        self.chat["stage"] = result["stage"]
        self.chat["ticket"] = key()
        result["ticket"] = self.chat["ticket"]
        self.persist()
        self.emit("preview", result)
        if previous:
            return f"One more check for this large order. Confirm ₹{result['total']} for {result['restaurant']}?"
        if self.hindi:
            return f"₹{result['total']} mein, kareeb {result['eta_minutes']} minute lagenge. Order kar doon?"
        if result["requires_second_confirmation"]:
            return f"This comes to ₹{result['total']}. Above ₹2,000 I’ll ask twice. Continue?"
        allergies = set(self.profile["allergens"]) | set(
            self.limits.get("allergens", [])
        )
        note = (
            (
                " No "
                + ", ".join(sorted(allergies)).replace("_", " ")
                + " listed. Shared kitchens may have traces."
            )
            if allergies
            else ""
        )
        return f"₹{result['total']} total, about {result['eta_minutes']} minutes.{note} Shall I place this order?"

    async def act(self, text, ticket=None):
        t = clean(text)
        self.hindi = bool(
            re.search(
                r"\b(kuch|chahiye|mujhe|teekha|tikha|andar|mangwa|bhejo|khana|haan)\b",
                t,
            )
        )
        if ticket and ticket != self.chat.get("ticket"):
            return "That preview is no longer current. Ask me to review your cart."
        pending = self.chat.pop("pending", None)
        self.chat.pop("ticket", None)
        shown = self.chat.pop("options", None)
        self.persist()
        if pending and t not in YES:
            with tx(True) as db:
                db.execute(
                    "DELETE FROM quotes WHERE uid=? AND hash=?",
                    (self.uid, digest(pending)),
                )
        if t in YES:
            if not pending:
                return "I need a current preview first. Would you like to review your cart?"
            if self.chat.get("stage") == "first_of_two":
                return await self.quote(pending)
            order = await self.call("place_order", confirmation_id=pending)
            self.chat.clear()
            self.emit("order", order)
            return f"Order placed at {order['restaurant']}. I’ll keep you updated here."
        if t in (
            "no",
            "no thanks",
            "stop",
            "wait",
            "nahi",
            "don't order",
            "cancel checkout",
        ):
            return "I’ve paused checkout. Your cart is unchanged."
        if t in ("clear", "clear cart", "empty cart", "start over", "reset"):
            await self.call("add_to_cart", mode="clear")
            self.chat.clear()
            return "Your cart is empty. What would you like instead?"
        if t in (
            "preview",
            "checkout",
            "show preview",
            "review cart",
            "review my cart",
            "check out",
        ):
            return await self.quote()
        if t in ("my cart", "cart", "show cart", "view cart"):
            cart = await self.call("view_cart")
            return (
                f"Your cart comes to ₹{cart['total']}."
                if cart["items"]
                else "Your cart is empty."
            )
        if re.search(
            r"\b(track|status|where is|where's|cancel my order|cancel order|cancel the order)\b",
            t,
        ):
            last = latest(self.uid)
            if not last:
                return "You don’t have an order to track yet."
            order = await self.call(
                "cancel_order" if t.startswith("cancel") else "track_order",
                order_id=last.order_id,
            )
            self.emit("order", order)
            return (
                "Your latest order is "
                + order["status"].lower().replace("_", " ")
                + "."
            )
        selected = re.fullmatch(
            r"(?:(?:i'll take|i want|order|add|choose|get|pick) )?(?:the |option |number )?(first|second|third|1st|2nd|3rd|[123])(?: one| option)?(?: please)?",
            t,
        )
        if selected and shown:
            i = {"first": 0, "second": 1, "third": 2}.get(selected[1])
            if i is None:
                i = int(selected[1][0]) - 1
            if i >= len(shown["ids"]):
                return "Which of the displayed dishes would you like?"
            await self.call(
                "add_to_cart",
                dish_id=shown["ids"][i],
                quantity=shown["quantity"],
                expected_version=shown["version"],
                **shown["edit"],
            )
            return await self.quote()
        if re.search(
            r"\b(sesame|mustard|sulphite|lactose|celery|fish allergy)\b", t
        ) or ("allerg" in t and not constraints(t)["allergens"]):
            return "I can only check the seven menu allergen labels. Which allergy should I check? For others, please verify with the kitchen."
        requested = constraints(t)
        if any(
            v is not None and v < 1
            for v in (requested["max_total"], requested["max_eta_minutes"])
        ):
            return (
                "Nothing fits that limit. What budget and delivery time should I try?"
            )
        if any(requested.values()):
            with tx(True) as db:
                removed = c.tighten(db, self.uid, requested)
                self.profile, self.lines, self.limits, self.rev = c.state(db, self.uid)
            if removed:
                await self.call("view_cart")
                return "I removed items that conflict with your updated restrictions. What would you like instead?"
        existing = await self.call("view_cart") if self.lines else None
        if (
            existing
            and existing["warnings"]
            and not re.search(r"\b(remove|swap|replace|halve|make it)\b", t)
        ):
            return (
                existing["warnings"][0].split(": ")[-1]
                + " Please reduce the cart or start over."
            )
        if re.search(
            r"\b(?:do not|don't|never) (?:add|buy|order|place|swap|remove|double|repeat)\b",
            t,
        ):
            return "Nothing added. Which options would you like to see?"
        if "usual" in t or "order again" in t or t == "repeat":
            shop = next(
                (r["name"].lower() for r in c.shops.values() if r["name"].lower() in t),
                "",
            )
            if "from " in t and not shop:
                return "I can’t find that restaurant. Which outlet did you mean?"
            old = latest(self.uid, True, shop)
            if not old:
                return (
                    "I don’t have a delivered order for that yet. What are you craving?"
                )
            if self.lines:
                return "Please clear the current cart before repeating an order."
            if len(old.items) > 1:
                return "Which item from your last order would you like? " + ", ".join(
                    d.name for d in old.items
                )
            line = old.items[0]
            await self.call(
                "add_to_cart",
                dish_id=line.dish_id,
                quantity=line.quantity,
                expected_version=self.rev,
            )
            return await self.quote()
        swap = bool(
            re.search(r"\b(swap|replace|change to)\b", t)
            or self.lines
            and re.search(r"\b(milder|less spicy|kam teekha)\b", t)
        )
        resize = bool(
            re.search(
                r"\b(make (it|that)|double|halve|change quantity|one more|make them|remove)\b",
                t,
            )
        )
        named = next(
            (
                r
                for r in c.shops.values()
                if re.search(r"\b" + re.escape(r["name"].lower()) + r"\b", t)
            ),
            None,
        )
        n = quantity(t.replace(named["name"].lower(), "") if named else t)
        target = None
        if swap or resize:
            possible = existing["items"] if existing else []
            if len(possible) > 1:
                possible = [
                    d
                    for d in possible
                    if any(
                        w in t.split() for w in d["name"].lower().split() if len(w) > 3
                    )
                ]
            if len(possible) != 1:
                return "Which dish should I change?"
            target = possible[0]
            if resize and not swap:
                if "double" in t:
                    n = target["quantity"] * 2
                if "halve" in t:
                    n = max(1, target["quantity"] // 2)
                if "one more" in t:
                    n = target["quantity"] + 1
                if "remove" in t:
                    n = 0
                if n is None:
                    return "How many portions would you like?"
                if n > 99:
                    return "I can take up to 99 portions per dish."
                cart = await self.call(
                    "add_to_cart",
                    dish_id=target["dish_id"],
                    mode="set",
                    quantity=n,
                    expected_version=self.rev,
                )
                return (
                    await self.quote()
                    if cart["items"]
                    else "Removed. Your cart is empty."
                )
        if t in (
            "something nice",
            "surprise me",
            "something good",
            "kuch accha sa mangwa do",
            "hi",
            "hello",
            "food",
            "i'm hungry",
            "order food",
        ):
            return (
                "What sounds good today — a cuisine, a favourite dish or a spice level?"
            )
        if re.search(
            r"\b(don't|do not|don't add|just show|show me|suggest|options|what if|how much|can i|find|recommend)\b",
            t,
        ) or t.endswith("?"):
            browse = True
        else:
            browse = False
        if "don't" in t or "do not" in t:
            return "Nothing added. Which options would you like to see?"
        if not named and re.search(r"\bfrom\s+[a-z]", t) and not swap:
            return "That restaurant isn’t listed here. Which other restaurant should I check?"
        if named:
            t = t.replace(named["name"].lower(), "")
            if t.startswith("order from") and "whatever they recommend" in t:
                browse = False
        if swap:
            t = re.split(r"\b(?:for|with|to)\b", t)[-1]
        t = (
            t.replace("biryanis", "biryani")
            .replace("biriyani", "biryani")
            .replace("dosas", "dosa")
            .replace("kuch halka", "light")
        )
        match = next(
            (word for word in DISHES if re.search(r"\b" + word + r"\b", t)), None
        )
        if (
            swap
            and match
            and not re.search(" for | with | to ", text.lower())
            and "less spicy" in t
        ):
            match = None
        cuisine = next((v for k, v in CATEGORIES.items() if k in t), "")
        low = bool(
            re.search(r"mild|less spicy|not spicy|non.spicy|light|halka|kam teekha", t)
        )
        spicy = bool(re.search(r"spicy|teekha|tikha|teekhi|chatpata", t)) and not low
        if not any(
            [
                named,
                match,
                cuisine,
                spicy,
                low,
                swap,
                requested["max_total"],
                requested["max_eta_minutes"],
                requested["diet"],
                re.search(r"lunch|dinner|breakfast|meal|snack", t),
            ]
        ):
            hint = await model_hint(text)
            if hint:
                self.emit(
                    "trace",
                    {
                        "name": "find_food",
                        "summary": "Suggested search · " + hint,
                        "ok": True,
                    },
                )
            if not hint:
                return "Which dish or cuisine would you like to try?"
            match = hint
            browse = True
        if n and n > 99:
            return "I can take up to 99 portions per dish. How many should I look for?"
        if n == 0:
            return "How many portions would you like?"
        q = target["quantity"] if swap else n or 1
        max_spice = target["spice_level"] - 1 if swap and low else (2 if low else 5)
        if max_spice < 0:
            return "That’s already at the mildest spice level. Should I keep it?"
        search = await self.call(
            "search_restaurants",
            query=named["name"] if named else match or "",
            cuisine=cuisine,
            quantity=q,
            min_spice=4 if spicy else 0,
            max_spice=max_spice,
        )
        candidates = [
            (d, r)
            for r in search["restaurants"]
            for d in r["dishes"]
            if (not existing or r["restaurant_id"] == existing["restaurant_id"])
            and (not target or target["dish_id"] != d["dish_id"])
            and (
                not match
                or match in d["name"].lower()
                or match == "veg biryani"
                and d["veg_type"] == "veg"
                and "biryani" in d["name"].lower()
            )
        ]
        if existing:
            credit = target["line_total"] if swap else 0
            remaining = existing["budget"] - existing["total"] + credit
            candidates = [(d, r) for d, r in candidates if d["price"] * q <= remaining]
        if named:
            candidates = [
                (d, r) for d, r in candidates if r["restaurant_id"] == named["id"]
            ]
        if not candidates:
            if named and not named["is_open"]:
                return (
                    f"{named['name']} is closed. Which other restaurant should I check?"
                )
            if match:
                rules = c.merge(self.profile, self.limits)
                matching = [d for d in c.food.values() if match in d["name"].lower()]
                if matching and all(c.eligible(d, rules) for d in matching):
                    return f"I can’t add {match} because it conflicts with your diet or allergies. Would you like another dish?"
            subject = match or cuisine or (named and named["name"]) or "that meal"
            return f"I couldn’t find {subject} in {self.profile['city']} that fits your restrictions and budget. Nothing added. Would you like a different dish?"
        kwargs = {"mode": "swap", "replace_dish_id": target["dish_id"]} if swap else {}
        if browse:
            self.chat["options"] = {
                "ids": [d["dish_id"] for d, r in candidates[:3]],
                "quantity": q,
                "version": self.rev,
                "edit": kwargs,
            }
            self.emit(
                "options",
                [
                    dict(d, restaurant=r["name"], option=i + 1)
                    for i, (d, r) in enumerate(candidates[:3])
                ],
            )
            return "These fit your filters. Which one would you like?"
        d, _r = candidates[0]
        await self.call(
            "add_to_cart",
            dish_id=d["dish_id"],
            quantity=q,
            expected_version=self.rev,
            **kwargs,
        )
        return await self.quote()
