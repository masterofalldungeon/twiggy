"""One typed tool registry for HTTP MCP, the web API and Genie."""

from functools import wraps
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from . import commerce as c
from .store import Diet, RuleError, actor, tx

server = MCPServer(
    "Twiggy Genie",
    instructions="Apply all customer constraints. Never substitute without permission. Show a new preview, wait for the person's yes, then place. Above INR 2000 follow the second preview instructions.",
)
Positive = Annotated[int, Field(ge=1, le=1000000)]
Spice = Annotated[int, Field(ge=0, le=5)]
Qty = Annotated[int, Field(ge=1, le=99)]
Mode = Literal["add", "set", "swap", "remove", "clear"]


def tool(fn):
    @wraps(fn)
    def guarded(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except RuleError as exc:
            raise ToolError(str(exc)) from exc

    return server.tool(structured_output=True)(guarded)


def limits(
    diet=None,
    veg_only=False,
    exclude_allergens=None,
    max_total=None,
    max_eta_minutes=None,
):
    return c.merge(
        {"diet": "veg" if veg_only else None},
        {
            "diet": diet,
            "allergens": exclude_allergens,
            "max_total": max_total,
            "max_eta_minutes": max_eta_minutes,
        },
    )


@tool
def search_restaurants(
    query: str = "",
    cuisine: str = "",
    veg_only: bool = False,
    diet: Diet | None = None,
    exclude_allergens: list[str] | None = None,
    max_price: Positive | None = None,
    max_total: Positive | None = None,
    min_rating: Annotated[float, Field(ge=0, le=5)] = 0,
    min_spice: Spice = 0,
    max_spice: Spice = 5,
    max_eta_minutes: Positive | None = None,
    quantity: Qty = 1,
    limit: Annotated[int, Field(ge=1, le=20)] = 20,
) -> c.Results:
    """Open restaurants in the profile city and eligible dishes. Query by dish or restaurant name. Prices in INR. Explicit diet, exclusions, max_total and max_eta_minutes persist until checkout or clear. Incompatible dietary items are removed. max_price only filters unit prices."""
    uid = actor.get()
    rules = limits(diet, veg_only, exclude_allergens, max_total, max_eta_minutes)
    with tx(True) as db:
        if diet or veg_only or exclude_allergens or max_total or max_eta_minutes:
            c.tighten(db, uid, rules)
        p, _, bound, _ = c.state(db, uid)
        rows = c.catalog(
            p,
            query,
            cuisine,
            min_rating=min_rating,
            min_spice=min_spice,
            max_spice=max_spice,
            max_price=max_price,
            limits=c.merge(bound, rules),
            quantity=quantity,
            limit=limit,
        )
        return c.Results(restaurants=rows, matches=sum(len(r.dishes) for r in rows))


@tool
def get_menu(
    restaurant_id: str,
    veg_only: bool = False,
    diet: Diet | None = None,
    exclude_allergens: list[str] | None = None,
    max_price: Positive | None = None,
    min_spice: Spice = 0,
    max_spice: Spice = 5,
    max_eta_minutes: Positive | None = None,
) -> c.Restaurant:
    """Read a restaurant menu filtered for this profile. Diet, allergy restrictions and max_eta_minutes persist for this cart. Incompatible dietary items are removed. Closed restaurants cannot take orders."""
    uid = actor.get()
    with tx(True) as db:
        if diet or veg_only or exclude_allergens or max_eta_minutes:
            c.tighten(
                db,
                uid,
                limits(
                    diet, veg_only, exclude_allergens, max_eta_minutes=max_eta_minutes
                ),
            )
        p, _, bound, _ = c.state(db, uid)
        return c.catalog(
            p,
            rid=restaurant_id,
            max_price=max_price,
            min_spice=min_spice,
            max_spice=max_spice,
            limits=c.merge(bound, {"max_eta_minutes": max_eta_minutes}),
        )[0]


@tool
def add_to_cart(
    dish_id: str = "",
    quantity: Annotated[int, Field(ge=0, le=99)] | None = None,
    mode: Mode = "add",
    replace_dish_id: str | None = None,
    restaurant_id: str | None = None,
    expected_version: int | None = None,
    diet: Diet | None = None,
    exclude_allergens: list[str] | None = None,
    max_total: Positive | None = None,
    max_eta_minutes: Positive | None = None,
) -> c.Cart:
    """Add portions (default one), set quantity, remove, swap replace_dish_id for dish_id or clear the entire cart. max_total and max_eta_minutes bind the whole cart. Clear only on explicit request."""
    with tx(True) as db:
        return c.edit(
            db,
            actor.get(),
            dish_id,
            quantity,
            mode,
            replace_dish_id,
            expected_version,
            limits(diet, False, exclude_allergens, max_total, max_eta_minutes),
            restaurant_id,
        )


@tool
def view_cart() -> c.Cart:
    """Show your live cart, totals, applied budget, delivery estimate and warnings."""
    with tx() as db:
        return c.snapshot(*c.state(db, actor.get()), strict=False)


@tool
def preview_order(previous_confirmation_id: str | None = None) -> c.Preview:
    """Issue a five-minute quote. Show items, total, destination and ETA. Above ₹2,000 after the first yes, pass its ID as previous_confirmation_id and ask again."""
    with tx(True) as db:
        return c.preview(db, actor.get(), previous_confirmation_id)


@tool
def place_order(confirmation_id: Annotated[str, Field(min_length=1)]) -> c.Order:
    """Commit the current final preview exactly once, only after the customer explicitly approves this amount."""
    with tx(True) as db:
        return c.place(db, actor.get(), confirmation_id)


@tool
def track_order(order_id: str) -> c.Order:
    """Return current delivery progress and minutes remaining for your order."""
    with tx() as db:
        return c.track(db, actor.get(), order_id)


@tool
def cancel_order(order_id: str) -> c.Order:
    """Cancel your order before preparation starts, only on explicit request."""
    with tx(True) as db:
        return c.track(db, actor.get(), order_id, True)


async def invoke(name, args):
    try:
        result = await server.call_tool(name, args)
        return result.structured_content
    except ToolError as e:
        code, sep, message = str(e.__cause__ or e).partition(": ")
        if sep and code.isupper():
            raise RuleError(code, message)
        raise RuleError(
            "INVALID_INPUT", "Check the requested dish, quantity and filters.", 400
        )
