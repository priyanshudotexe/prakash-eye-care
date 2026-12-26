import sqlite3
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth import Accounts
from app.config import IST
from app.db import Database
from app.records import Records
from app.scheduler import queue_missed_follow_ups
from app.server import create_app
from tests.conftest import NOW

NEW = {"name": " Test Patient ", "phone": "9000000009", "village": "Ratu", "village_hi": "रातू", "birth_year": 1970}
TODAY = NOW.date()


@pytest.fixture
def records(tools):
    return Records(tools)


@pytest.fixture
def client():
    with TestClient(create_app(":memory:", lambda: NOW, login=False), base_url="http://localhost") as c:
        yield c


def test_added_patient_can_be_verified_and_found(client):
    made = client.post("/api/patients", json=NEW).json()["id"]
    assert [p["name"] for p in client.get("/api/patients?search=000009").json()] == ["Test Patient"]
    assert client.get("/api/patients?search=%25").json() == []
    call = client.post("/api/calls", json={"phone": NEW["phone"]}).json()
    for line in ("agli jaanch kab hai", "nahi", "Ratu"):
        call = client.post(f"/api/calls/{call['id']}/say", json={"text": line}).json()
    assert "दर्ज नहीं है" in call["reply"]
    assert client.get(f"/api/patients/{made}").json()["visits"] == []


@pytest.mark.parametrize("change", [{"phone": "12"}, {"phone": "९०००००००९९"}, {"name": "  "}, {"birth_year": 1700},
                                    {"birth_year": 2030}, {"last_glaucoma_check": "2027-01-01"}, {"village_hi": ""}])
def test_wrong_details_are_refused(client, change):
    before = len(client.get("/api/patients").json())
    assert client.post("/api/patients", json=NEW | change).status_code == 422
    assert len(client.get("/api/patients").json()) == before


def test_missing_things(client):
    assert client.get("/api/patients/999").status_code == 404
    assert client.post("/api/patients/999", json=NEW).status_code == 404
    assert client.post("/api/patients/999/next-check", json={"due_date": None}).status_code == 404
    assert client.post("/api/appointments/999/cancel").status_code == 404


def test_consent_date(client):
    made = client.post("/api/patients", json=NEW).json()["id"]
    dated = lambda: client.get(f"/api/patients/{made}").json()["consent_date"]
    assert dated() is None
    client.post(f"/api/patients/{made}", json=NEW | {"consent": True})
    assert dated() == TODAY.isoformat()
    client.post(f"/api/patients/{made}", json=NEW)
    assert dated() is None
    first = client.get("/api/patients/1").json()
    client.post("/api/patients/1", json={k: first[k] for k in (*NEW, "consent")})
    assert client.get("/api/patients/1").json()["consent_date"] == first["consent_date"]


def test_visit_settles_the_check_up(records, db):
    records.add_visit(1, TODAY, "OPD", None, True)
    seen = records.get(1)
    assert seen["next_check"] is None and seen["last_glaucoma_check"] == TODAY.isoformat()
    records.add_visit(3, TODAY, "OPD", None, False)        # due in 9 days: too early to count
    assert records.get(3)["next_check"]["status"] == "due"
    with pytest.raises(ValueError):
        records.add_visit(1, TODAY + timedelta(days=1), "OPD", None, False)


def test_recorded_surgery_ends_the_advice_and_guards_symptoms(client):
    client.post("/api/patients/2/visits", json={"date": TODAY.isoformat(), "type": "surgery", "procedure": "cataract"})
    assert client.get("/api/patients/2").json()["surgery_advised"] == 0
    call = client.post("/api/calls", json={"phone": "9000000002"}).json()
    out = client.post(f"/api/calls/{call['id']}/say", json={"text": "aankh mein jalan hai"}).json()
    assert out["outcome"] == "transferred"
    visit = client.get("/api/patients/2").json()["visits"][0]["id"]
    client.post(f"/api/patients/1/visits/{visit}/remove")       # another patient's visit is safe
    assert len(client.get("/api/patients/2").json()["visits"]) == 2
    client.post(f"/api/patients/2/visits/{visit}/remove")
    assert len(client.get("/api/patients/2").json()["visits"]) == 1


def test_next_check_replaces_the_old_one(records):
    records.set_next_check(3, date(2027, 2, 1))
    assert records.get(3)["next_check"] == {"due_date": "2027-02-01", "status": "due"}
    records.set_next_check(3, None)
    assert records.get(3)["next_check"] is None
    with pytest.raises(ValueError):
        records.set_next_check(3, date(2026, 12, 1))


def test_cancelling_frees_the_slot_and_calls_the_patient_again(tools, db, records):
    assert queue_missed_follow_ups(db, NOW) == 1
    db.run("UPDATE outbound_calls SET status='booked'")
    slot = datetime(2026, 12, 28, 10, tzinfo=IST)
    booking = tools.book("OPD", slot, "x", "9000000001", 1)
    assert slot not in tools.get_availability("OPD")
    records.cancel(booking, "Asha")
    assert slot in tools.get_availability("OPD")
    assert db.one("SELECT status,cancelled_by FROM appointments") == {"status": "cancelled", "cancelled_by": "Asha"}
    assert records.get(1)["next_check"]["status"] == "due"
    assert queue_missed_follow_ups(db, NOW) == 1
    with pytest.raises(ValueError):
        records.cancel(booking, "Asha")


def test_check_up_stays_booked_while_another_booking_remains(tools, records):
    first, _ = (tools.book("OPD", datetime(2026, 12, 28, h, tzinfo=IST), "x", "9000000001", 1) for h in (10, 11))
    records.cancel(first, "Asha")
    assert records.get(1)["next_check"]["status"] == "booked"


def test_cancelled_surgery_can_be_booked_again(tools, records):
    slot = datetime(2026, 12, 29, 14, tzinfo=IST)
    records.cancel(tools.book("Cataract", slot, "x", "9000000002", 2), "Asha")
    tools.book("Cataract", slot, "x", "9000000002", 2)


def test_failed_booking_leaves_no_calendar_event(tools, monkeypatch):
    removed = []
    monkeypatch.setattr(tools.calendar, "remove_booking", removed.append)
    monkeypatch.setattr(tools, "_record", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        tools.book("OPD", datetime(2026, 12, 28, 10, tzinfo=IST), "x", "9000000001", 1)
    assert len(removed) == 1


def test_only_a_doctor_advises_surgery(tmp_path):
    path = str(tmp_path / "x.db")
    accounts = Accounts(Database(path), lambda: NOW)
    accounts.add("asha", "Asha", "staff", "test-only-password")
    with TestClient(create_app(path, lambda: NOW), base_url="http://localhost") as c:
        c.post("/api/login", json={"username": "asha", "password": "test-only-password"})
        assert c.post("/api/patients/1/advise-surgery", json={"on": True}).status_code == 403


def test_older_database_keeps_its_bookings(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE patients (id INTEGER PRIMARY KEY);
        CREATE TABLE calendar_events (id INTEGER PRIMARY KEY, summary TEXT NOT NULL, start TEXT NOT NULL,
          end TEXT NOT NULL, kind TEXT NOT NULL);
        INSERT INTO calendar_events VALUES (7,'OPD: x','2026-12-28T10:00:00+05:30','2026-12-28T10:15:00+05:30','booking');
        CREATE TABLE appointments (id INTEGER PRIMARY KEY, patient_id INTEGER REFERENCES patients(id),
          name TEXT NOT NULL, phone TEXT NOT NULL, type TEXT NOT NULL, start TEXT NOT NULL,
          event_id INTEGER NOT NULL REFERENCES calendar_events(id), booked_by TEXT NOT NULL DEFAULT 'agent',
          status TEXT NOT NULL DEFAULT 'booked', created_at TEXT NOT NULL);
        INSERT INTO appointments VALUES (3,NULL,'x','9111111111','OPD','2026-12-28T10:00:00+05:30',7,'agent','booked','2026-12-26');
    """)
    old.commit()
    old.close()
    for _ in range(2):      # upgrading twice changes nothing
        db = Database(path)
        row = db.one("SELECT * FROM appointments")
        assert (row["id"], row["event_id"], row["cancelled_by"]) == (3, "7", None)
    db.run("DELETE FROM calendar_events WHERE id=?", row["event_id"])       # no longer tied together
    assert not db.one("SELECT 1 FROM calendar_events")
