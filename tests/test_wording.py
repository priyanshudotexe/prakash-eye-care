import pytest
from fastapi.testclient import TestClient

from app import playbooks
from app.auth import Accounts
from app.db import Database
from app.records import NotFound, Refused
from app.server import create_app
from tests.conftest import NOW

TOPIC, PASSWORD = "consultation_nudge", "test-only-password"


@pytest.fixture
def spoken(db):
    db.run("INSERT INTO call_log (id,direction,phone,started_at) VALUES ('c','in','9111',?)", NOW.isoformat())
    return lambda: playbooks.get(db, TOPIC, "c")


def test_new_wording_is_spoken_only_after_approval(db, spoken):
    old = spoken()
    playbooks.draft(db, TOPIC, "नया  वाक्य।\n", "Asha")
    assert spoken() == old
    playbooks.approve(db, TOPIC, "नया वाक्य।", "Dr Test", "2026-12-28")
    assert spoken() == "नया वाक्य।"
    rows = db.all("SELECT version,written_by,approved_by FROM playbooks WHERE topic=? ORDER BY version", TOPIC)
    assert rows[0]["approved_by"] == playbooks.DEMO         # the old version is kept
    assert rows[1] == {"version": 2, "written_by": "Asha", "approved_by": "Dr Test"}


def test_wording_changed_after_the_doctor_read_it(db, spoken):
    old = spoken()
    playbooks.draft(db, TOPIC, "एक", "Asha")
    playbooks.draft(db, TOPIC, "दो", "Asha")
    with pytest.raises(Refused):
        playbooks.approve(db, TOPIC, "एक", "Dr Test", "2026-12-28")
    playbooks.discard(db, TOPIC)
    with pytest.raises(Refused):
        playbooks.approve(db, TOPIC, "दो", "Dr Test", "2026-12-28")
    assert spoken() == old


def test_bad_wording(db):
    for text in ("  ", "x" * 501):
        with pytest.raises(Refused):
            playbooks.draft(db, TOPIC, text, "Asha")
    with pytest.raises(NotFound):
        playbooks.draft(db, "nonsense", "x", "Asha")


def test_staff_write_and_only_the_doctor_approves(tmp_path):
    path = str(tmp_path / "x.db")
    accounts = Accounts(Database(path), lambda: NOW)
    accounts.add("asha", "Asha", "staff", PASSWORD)
    accounts.add("doc", "Dr Test", "doctor", PASSWORD)
    with TestClient(create_app(path, lambda: NOW), base_url="http://localhost") as c:
        for user, status in (("asha", 403), ("doc", 200)):
            c.post("/api/login", json={"username": user, "password": PASSWORD})
            assert c.post(f"/api/wording/{TOPIC}", json={"text": "नया"}).status_code == 200
            assert c.post(f"/api/wording/{TOPIC}/approve", json={"text": "नया"}).status_code == status


def test_clinic_start_has_no_made_up_patients_or_approved_wording(monkeypatch):
    monkeypatch.setenv("DEMO_DATA", "0")
    with TestClient(create_app(":memory:", lambda: NOW, login=False), base_url="http://localhost") as c:
        state = c.get("/api/staff").json()
        assert state["patients"] == [] and not state["switches"]["any_hour"]
        assert not any(p["approved_by"] for p in state["playbooks"])
        call = c.post("/api/calls", json={"phone": "9111111111"}).json()
        for line in ("aankh mein jalan hai", "nahi"):       # needs wording nobody has approved
            call = c.post(f"/api/calls/{call['id']}/say", json={"text": line}).json()
        assert call["outcome"] == "transferred"
        call = c.post("/api/calls", json={"phone": "9111111111"}).json()
        call = c.post(f"/api/calls/{call['id']}/say", json={"text": "achanak dikhai nahi de raha"}).json()
        assert call["outcome"] == "transferred"
