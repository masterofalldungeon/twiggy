import json

import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import app


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    with pytest.MonkeyPatch.context() as m:
        m.setattr(store, "DB", str(tmp_path_factory.mktemp("test") / "db.sqlite"))
        m.setenv("SIM_SPEED", "1")
        m.delenv("GENIE_MODEL_KEY", raising=False)
        with TestClient(app) as test_client:
            yield test_client


class User:
    def __init__(self, client, **profile):
        self.client = client
        r = client.post("/api/eval/token", json=profile)
        assert r.status_code == 200 and list(r.json()) == ["token"]
        self.headers = {"Authorization": "Bearer " + r.json()["token"]}

    def post(self, path, **data):
        return self.client.post("/api/" + path, headers=self.headers, json=data)

    def get(self, path):
        return (
            self.client.get("/api/" + path, headers=self.headers)
            .raise_for_status()
            .json()
        )

    def add(self, dish_id="D0001", **params):
        return self.post("cart/items", dish_id=dish_id, **params)

    def preview(self, **params):
        return (
            self.post("orders/preview", **params)
            .raise_for_status()
            .json()["confirmation_id"]
        )

    def place(self, code):
        return self.post("orders", confirmation_id=code)

    def say(self, message, ticket=None):
        response = self.post("chat", message=message, ticket=ticket).raise_for_status()
        events = {"text": "", "calls": []}
        for block in response.text.strip().split("\n\n"):
            name, data = block.split("\n")
            name = name.removeprefix("event: ")
            value = json.loads(data.removeprefix("data: "))
            if name == "text":
                events["text"] += value
            elif name == "trace":
                events["calls"].append(value["name"])
            else:
                events[name] = value
        assert "done" in events and "lost the connection" not in events["text"]
        return events


@pytest.fixture
def user(client):
    return lambda **kwargs: User(client, **kwargs)
