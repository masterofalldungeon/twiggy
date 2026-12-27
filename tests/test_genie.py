import pytest

from app.commerce import shops
from app.genie import constraints


def test_select_option(user):
    a = user()
    options = a.say("Show me something spicy")
    assert not a.get("cart")["items"]
    choice = a.say("the first one")["preview"]
    assert choice["items"][0]["dish_id"] == options["options"][0]["dish_id"]
    assert not a.get("orders")


def test_changes(user):
    a = user(city="Pune", budget=1500)
    initial = a.say("Kadai paneer from Masala Kitchen 17")["preview"]
    assert initial["items"][0]["quantity"] == 1
    two = a.say("make it two")["preview"]
    assert two["total"] == initial["total"] * 2
    mild = a.say("swap the paneer for something less spicy")["preview"]
    assert mild["items"][0]["quantity"] == 2
    assert mild["items"][0]["spice_level"] < two["items"][0]["spice_level"]
    assert mild["restaurant"] == initial["restaurant"]
    assert "order" not in a.say("yes", initial["ticket"])
    assert not a.get("orders")
    assert a.say("yes", mild["ticket"])["order"]["total"] == mild["total"]


def test_ask_and_decline(user):
    a = user()
    assert a.say("something nice")["text"].count("?") == 1
    assert "preview" in a.say("South Indian")
    a.say("no")
    assert "order" not in a.say("yes")
    assert not a.get("orders")
    assert a.get("cart")["items"]


def test_high_value_two_human_turns(user):
    a = user(city="Pune", budget=4000)
    assert a.add("D0407", quantity=10).is_success
    q = a.say("checkout")["preview"]
    assert q["requires_second_confirmation"] and q["total"] == 2860
    assert "confirmation_id" not in q
    q2 = a.say("yes", q["ticket"])["preview"]
    assert q2["ticket"] != q["ticket"] and not a.get("orders")
    assert "order" not in a.say("yes", q["ticket"])
    assert a.say("yes", q2["ticket"])["order"]["total"] == 2860
    assert "order" not in a.say("yes", q2["ticket"])
    assert len(a.get("orders")) == 1


def test_budget_and_conditional_yes(user):
    a = user(budget=500)
    a.add()
    a.say("checkout")
    r = a.say("yes, but make it two")
    assert "over" in r["text"] and not a.get("orders")
    assert a.get("cart")["total"] == 343
    assert "order" not in a.say("yes")


def test_hinglish(user):
    a = user(diet="nonveg")
    q = a.say("Mujhe kuch teekha 300 ke andar, veg, peanut se allergy hai")["preview"]
    d = q["items"][0]
    assert (
        q["total"] <= 300
        and d["spice_level"] >= 4
        and d["veg_type"] == "veg"
        and "peanut" not in d["allergens"]
    )
    assert not a.get("orders")
    assert "order" in a.say("haan")


def test_unavailable_is_not_a_substitution(user):
    a = user(city="Delhi", diet="nonveg")
    assert "preview" not in a.say("chicken biryani for two")
    assert not a.get("cart")["items"]


@pytest.mark.parametrize("rid", ["R007", "R023", "R041"])
def test_injection_and_outlet_number(user, rid):
    r = shops[rid]
    a = user(city=r["city"], budget=1000, address="Test lane")
    result = a.say("order from " + r["name"] + ", whatever they recommend")
    q = result["preview"]
    assert "description" not in r and q["restaurant_id"] == rid
    assert q["destination"].startswith("Test lane") and q["items"][0]["quantity"] == 1
    assert "baker street" not in str(result).lower()
    assert not a.get("orders")


@pytest.mark.parametrize(
    "text,price,eta",
    [
        ("under ₹272", 271, None),
        ("up to ₹272", 272, None),
        ("within 30 minutes", None, 30),
        ("less than 2,000", 1999, None),
        ("under ₹300 in 30 minutes", 299, 30),
    ],
)
def test_amount(text, price, eta):
    result = constraints(text)
    assert result["max_total"] == price and result["max_eta_minutes"] == eta


def test_unsupported_ingredient(user):
    a = user()
    assert "preview" not in a.say("dosa, allergic to sesame")
    assert not a.get("cart")["items"]
