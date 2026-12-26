import random

import pytest
from fastapi.testclient import TestClient

from app.server import create_app
from tests.conftest import NOW


@pytest.fixture
def client():
    with TestClient(create_app(":memory:", lambda: NOW, login=False), base_url="http://localhost") as c:
        yield c


def test_pages_load(client):
    for path in ("/", "/staff", "/patients", "/results", "/static/call.js", "/static/staff.js"):
        assert client.get(path).status_code == 200


def test_booking_and_staff_view(client):
    call = client.post("/api/calls", json={"phone": "9111111111"}).json()
    for line in ("appointment chahiye", "nahi", "11 baje", "राम", "haan"):
        out = client.post(f"/api/calls/{call['id']}/say", json={"text": line}).json()
    assert out["outcome"] == "booked"
    client.post(f"/api/calls/{call['id']}/hangup")
    assert client.post(f"/api/calls/{call['id']}/say", json={"text": "x"}).status_code == 404
    assert client.get("/api/staff").json()["appointments"][0]["name"] == "राम"


def test_scan_must_be_complete(client):
    scan = client.post("/api/prescriptions", json={"patient_id": 3, "document": "1. X - 1 drop"}).json()
    bad = {"items": [{"medicine": "X", "drops": 1}]}
    assert client.post(f"/api/prescriptions/{scan['id']}/approve", json=bad).status_code == 422


def test_startup_queues_calls_and_dialling_works_once(client):
    waiting = client.get("/api/staff").json()["outbound"]
    assert len(waiting) == 3
    assert client.post(f"/api/outbound/{waiting[0]['id']}/dial").status_code == 200
    assert client.post(f"/api/outbound/{waiting[0]['id']}/dial").status_code == 409


def test_random_calls_keep_the_safety_rules(client):
    rng = random.Random(7)
    scan = client.post("/api/prescriptions", json={"patient_id": 3, "document":
                       client.get("/api/staff").json()["sample"]}).json()["id"]
    items = client.get("/api/staff").json()["prescriptions"][0]["items"]
    assert client.post(f"/api/prescriptions/{scan}/approve", json={"items": items}).status_code == 200
    lines = ["haan", "nahi", "appointment chahiye", "11 baje", "koi bhi", "kal", "shaam ko", "5 baje",
             "operation karana hai", "agli jaanch kab hai", "parcha samjhao", "jalan hai", "Ormanjhi",
             "1961", "Ratu", "राम कुमार", "phir se boliye", "bas", "xyz", "somvar 11 baje", "saadhe barah"]
    for _ in range(250):
        phone = rng.choice(["9000000001", "9000000002", "9000000003", "9111111111"])
        call = client.post("/api/calls", json={"phone": phone}).json()
        said = []
        for _ in range(rng.randint(1, 12)):
            line = rng.choice(lines)
            said.append(line)
            call = client.post(f"/api/calls/{call['id']}/say", json={"text": line}).json()
            if "Moxifloxacin" in call["reply"]:
                assert phone == "9000000003" and "Ormanjhi" in said
            if call["ended"]:
                break
        if not call["ended"]:
            end = client.post(f"/api/calls/{call['id']}/say", json={"text": "achanak dikhai nahi de raha"}).json()
            assert end["ended"] and end["outcome"] == "transferred", said
    state = client.get("/api/staff").json()
    assert not [h for h in state["handovers"] if h["reason"] == "agent problem"]
    starts = [a["start"] for a in state["appointments"]]
    assert len(starts) == len(set(starts))
