import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import commerce as c
from app import store


def test_auth(client, user):
    creds = {"email": "customer@example.org", "password": "test-only-secret"}
    assert client.post("/mcp").status_code == 401
    assert (
        client.post("/mcp", headers={"Authorization": "Bearer invalid"}).status_code
        == 401
    )
    assert client.post("/api/auth/signup", json=creds).status_code == 200
    assert client.post("/mcp").status_code == 401
    assert client.get("/api/profile").json()["email"] == creds["email"]
    token = client.post("/api/tokens").json()["token"]
    h = {"Authorization": "Bearer " + token}
    assert client.put("/api/profile", headers=h, json={}).status_code == 403
    assert client.get("/api/profile", headers=h).status_code == 200
    assert client.delete("/api/tokens").status_code == 200
    assert client.get("/api/profile", headers=h).status_code == 401
    assert client.post("/api/cart/items", json={"dish_id": "D0010"}).is_success
    old = client.post("/api/orders/preview").json()["confirmation_id"]
    assert (
        client.put("/api/profile", json={"allergens": ["peanuts"]}).json()["removed"]
        == 1
    )
    assert client.post("/api/orders", json={"confirmation_id": old}).status_code == 409
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/cart").status_code == 401
    assert (
        client.post(
            "/api/auth/login", json={**creds, "password": "wrong-pass"}
        ).status_code
        == 401
    )
    assert client.post("/api/auth/login", json=creds).status_code == 200
    assert client.get("/api/profile").json()["allergens"] == ["peanut"]
    client.post("/api/auth/logout")
    assert (
        client.post("/api/eval/token", json={"allergens": ["unknown"]}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/eval/token", json={}, headers={"Origin": "https://other.example"}
        ).status_code
        == 403
    )


@pytest.mark.parametrize("allergen", sorted(store.ALLERGENS))
def test_allergens_block_direct_add(user, allergen):
    d = next(
        d
        for d in c.food.values()
        if allergen in d["allergens"] and c.shops[d["restaurant_id"]]["is_open"]
    )
    u = user(
        city=c.shops[d["restaurant_id"]]["city"], diet="nonveg", allergens=[allergen]
    )
    assert (
        u.add(d["id"], diet="nonveg", exclude_allergens=[]).json()["error"]
        == "ALLERGEN_CONFLICT"
    )
    assert not u.get("cart")["items"]


@pytest.mark.parametrize(
    "diet,dish", [("veg", "D0002"), ("jain", "D0001"), ("eggetarian", "D0002")]
)
def test_cannot_relax_diet(user, diet, dish):
    assert user(diet=diet).add(dish, diet="nonveg").json()["error"] == "DIET_CONFLICT"


def test_eggetarian(user):
    d = next(
        d
        for d in c.food.values()
        if d["veg_type"] == "egg" and c.shops[d["restaurant_id"]]["is_open"]
    )
    city = c.shops[d["restaurant_id"]]["city"]
    assert user(city=city, diet="eggetarian").add(d["id"]).is_success
    assert user(city=city, diet="veg").add(d["id"]).status_code == 409


def test_filters(user):
    u = user(diet="nonveg", budget=800)
    r = u.get(
        "restaurants?veg_only=true&max_price=300&max_total=350&min_rating=3.5&cuisine=South%20Indian&max_eta_minutes=30&min_spice=3"
    )
    assert r["matches"]
    for shop in r["restaurants"]:
        assert (
            shop["cuisine"] == "South Indian"
            and shop["rating"] >= 3.5
            and shop["is_open"]
        )
        for item in shop["dishes"]:
            assert item["price"] <= 300 and item["veg_type"] == "veg"
            assert item["eta_minutes"] <= 30 and item["spice_level"] >= 3
    assert u.add("D0002").json()["error"] == "DIET_CONFLICT"
    assert u.add("D0001", quantity=2).json()["error"] == "BUDGET_EXCEEDED"
    assert u.get("cart")["budget"] == 350


def test_closed_cross_city_mixed(user):
    u = user(budget=2000)
    assert u.add("D0301").json()["error"] == "CLOSED"
    assert u.add("D0407").json()["error"] == "CITY_MISMATCH"
    assert u.add().is_success
    assert u.add("D0151").json()["error"] == "DIFFERENT_RESTAURANT"
    assert (
        u.add(mode="swap", replace_dish_id="D0001", dish_id="D0002").status_code == 409
    )
    assert u.get("cart")["items"][0]["dish_id"] == "D0001"


def test_budget_quantity_eta_and_version(user):
    u = user(budget=500)
    assert u.add(quantity=-1).status_code == 400
    assert u.add(quantity=0).status_code == 409
    assert u.add(max_eta_minutes=1).json()["error"] == "ETA_EXCEEDED"
    assert u.add(expected_version=0).is_success
    assert u.add(expected_version=0).json()["error"] == "STALE_CART"
    assert u.add().json()["error"] == "BUDGET_EXCEEDED"
    assert u.get("cart")["total"] == 343
    v = user(budget=1000, lat=13.04221, lng=77.61355)
    assert v.add().json()["eta_minutes"] == 10
    assert v.add("D0003").json()["eta_minutes"] == max(
        10, c.food["D0003"]["prep_minutes"]
    )
    assert u.get("cart")["eta_minutes"] > 10


def test_checkout_isolation_and_replay(user):
    a, b = user(), user()
    assert a.headers != b.headers
    a.add()
    assert not b.get("cart")["items"]
    b.add()
    code = a.preview()
    assert a.post("orders").status_code == 400
    assert b.place(code).status_code == 409
    assert a.place("bogus").status_code == 409
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(a.place, [code] * 4))
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409]
    assert len(a.get("orders")) == 1
    path = "orders/" + a.get("orders")[0]["order_id"]
    assert b.post(path + "/cancel").status_code >= 400
    assert not b.get("orders")
    assert a.get(path)["status"] == "PLACED"
    assert a.post(path + "/cancel").json()["status"] == "CANCELLED"
    assert a.get(path)["status"] == "CANCELLED"
    assert a.place(code).status_code == 409


def test_quote_stale_expired_closed_price(user, monkeypatch):
    a = user(budget=1000)
    a.add()
    code = a.preview()
    a.add()
    assert a.place(code).status_code == 409
    code = a.preview()
    with store.tx(True) as db:
        db.execute("UPDATE quotes SET expires=0 WHERE hash=?", (store.digest(code),))
    assert a.place(code).json()["error"] == "PREVIEW_EXPIRED"
    code = a.preview()
    monkeypatch.setitem(c.food["D0001"], "price", 300)
    assert a.place(code).json()["error"] == "PREVIEW_INVALID"
    code = a.preview()
    monkeypatch.setitem(c.shops["R001"], "is_open", False)
    assert a.place(code).json()["error"] == "CLOSED"
    assert not a.get("orders")


@pytest.mark.parametrize("total", [2000, 2001])
def test_amount_boundary(user, total, monkeypatch):
    monkeypatch.setitem(c.food["D0001"], "price", total)
    a = user(budget=3000)
    a.add()
    code = a.preview()
    if total > 2000:
        assert a.place(code).json()["error"] == "SECOND_APPROVAL_REQUIRED"
        code2 = a.preview(previous_confirmation_id=code)
        assert a.place(code).status_code == 409
        code = code2
    assert a.place(code).is_success


def test_lifecycle_and_memory(user):
    a = user()
    a.add()
    oid = a.place(a.preview()).json()["order_id"]
    with store.tx() as db:
        row = db.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    assert [
        c.describe(row, row["created"] + 60 * m).status for m in [0, 1, 2, 10, 150]
    ] == list(c.STATES)
    with store.tx(True) as db:
        db.execute("UPDATE orders SET created=? WHERE id=?", (time.time() - 9999, oid))
    assert a.post("orders/" + oid + "/cancel").json()["error"] == "TOO_LATE"
    assert a.say("my usual")["preview"]["items"][0]["dish_id"] == "D0001"
    assert "preview" not in user().say("my usual")


def test_group_append_only(user):
    a = user(budget=2000)
    b = user(allergens=["peanut"])
    a.add()
    code = a.post("groups").json()["code"]
    quote = a.preview()
    assert b.post("join", code=code, dish_id="D0010").status_code == 409
    assert b.post("join", code=code, dish_id="D0002").status_code == 409
    assert b.post("join", code=code, dish_id="D0001").is_success
    assert a.place(quote).status_code == 409
    assert a.get("cart")["items"][0]["quantity"] == 2
    assert not b.get("cart")["items"]
    a.add(mode="clear")
    a.add()
    assert b.post("join", code=code, dish_id="D0001").status_code == 409
