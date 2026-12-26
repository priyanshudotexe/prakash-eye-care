"""The calendar and scanner against stand-ins for Google. Nothing here goes online."""
import json
from datetime import datetime, timedelta
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from app import google_calendar, scanner
from app.calendar import SlotTaken
from app.config import IST
from app.google_calendar import CalendarDown, GoogleCalendar
from app.records import Records
from app.server import create_app
from app.tools import Tools
from tests.conftest import NOW

PNG = b"\x89PNG\r\n\x1a\n made-up"
at = lambda h, m=0, day=28: datetime(2026, 12, day, h, m, tzinfo=IST)


class Answer:
    def __init__(self, body=None, status=200):
        self.body, self.status_code = body, status

    def json(self):
        return self.body

    def raise_for_status(self):
        if self.status_code >= 400:
            error = RuntimeError("secret patient name")
            error.response = self
            raise error


class FakeGoogle:
    """Two events a page, like a small Google."""

    def __init__(self):
        self.events, self.calls, self.down, self.lose_answer = {}, [], False, False

    def put(self, title, start, end, **more):
        key = f"e{len(self.events)}"
        self.events[key] = {"id": key, "summary": title, "start": {"dateTime": start.isoformat()},
                            "end": {"dateTime": end.isoformat()}, **more}

    def request(self, method, url, timeout, params=None, json=None):
        self.calls.append(method)
        if self.down:
            raise ConnectionError("secret patient name")
        if method == "POST":
            self.events[json["id"]] = json
            if self.lose_answer:
                raise TimeoutError
            return Answer(json)
        if method == "DELETE":
            return Answer(status=204 if self.events.pop(unquote(url.rsplit("/", 1)[1]), None) else 410)
        first = int(params.get("pageToken", 0))
        rows = list(self.events.values())
        return Answer({"items": rows[first:first + 2]} | ({"nextPageToken": str(first + 2)} if len(rows) > first + 2 else {}))


@pytest.fixture
def google():
    fake = FakeGoogle()
    fake.put("Doctor away", at(10, 30), at(11))
    fake.put(" opd ", at(10), at(12))
    fake.put("Lunch idea", at(11), at(12), transparency="transparent")
    fake.put("Old", at(11), at(12), status="cancelled")
    fake.put("Cataract", at(14), at(15, 30))
    return fake


@pytest.fixture
def calendar(google):
    return GoogleCalendar(google, "clinic@example.com", lambda: NOW)


def test_slots_from_real_events(calendar):
    slots = calendar.free_slots("OPD", at(9), at(20))
    assert slots == [at(10), at(10, 15), at(11), at(11, 15), at(11, 30), at(11, 45)]
    assert calendar.free_slots("Cataract", at(9), at(20)) == [at(14), at(14, 45)]


def test_all_day_events(calendar, google):
    google.events["h"] = {"id": "h", "summary": "Holiday", "start": {"date": "2026-12-28"}, "end": {"date": "2026-12-29"}}
    assert calendar.free_slots("OPD", at(9), at(20)) == []
    google.events["h"]["transparency"] = "transparent"
    assert calendar.free_slots("OPD", at(9), at(20))


def test_reading_ahead_answers_without_asking_google(calendar, google):
    calendar.refresh()
    google.calls.clear()
    assert at(10) in calendar.free_slots("OPD", at(9), at(20))
    assert not google.calls
    calendar.free_slots("OPD", at(9) + timedelta(days=70), at(9) + timedelta(days=80))     # too far ahead
    assert google.calls


def test_booking_during_a_reading_is_not_forgotten(calendar, google, monkeypatch):
    calendar.refresh()
    fetch = calendar._fetch

    def slow(*span):
        found = fetch(*span)
        monkeypatch.setattr(calendar, "_fetch", fetch)
        calendar.add_booking("OPD", at(10), "x")
        return found
    monkeypatch.setattr(calendar, "_fetch", slow)
    calendar.refresh()
    assert at(10) not in calendar.free_slots("OPD", at(9), at(20))


def test_old_reading_is_not_trusted(calendar, google, monkeypatch):
    calendar.refresh()
    monkeypatch.setattr(google_calendar, "MAX_AGE", 0)
    google.down = True
    with pytest.raises(CalendarDown):
        calendar.free_slots("OPD", at(9), at(20))


def test_book_and_cancel(db, calendar, google):
    tools = Tools(db, calendar, lambda: NOW)
    calendar.refresh()
    booking = tools.book("OPD", at(10), "राम", "9111111111")
    assert at(10) not in tools.get_availability("OPD")
    event = db.one("SELECT event_id FROM appointments")["event_id"]
    assert google.events[event]["summary"] == "OPD: राम"
    Records(tools).cancel(booking, "Asha")
    assert event not in google.events and at(10) in tools.get_availability("OPD")


def test_slot_taken_in_google_after_we_looked(db, calendar, google):
    tools = Tools(db, calendar, lambda: NOW)
    calendar.refresh()
    google.put("Meeting", at(10), at(10, 15))
    with pytest.raises(SlotTaken):
        tools.book("OPD", at(10), "x", "9111111111")
    assert at(10) not in tools.get_availability("OPD")      # and it is not offered again


def test_nothing_is_half_saved(db, calendar, google, caplog):
    tools = Tools(db, calendar, lambda: NOW)
    before = len(google.events)
    google.lose_answer = True
    with pytest.raises(CalendarDown):
        tools.book("OPD", at(10), "x", "9111111111")
    assert len(google.events) == before and not db.one("SELECT 1 FROM appointments")
    google.lose_answer = False
    booking = tools.book("OPD", at(10), "x", "9111111111")
    google.down = True
    with pytest.raises(CalendarDown):
        Records(tools).cancel(booking, "Asha")
    assert db.one("SELECT status FROM appointments")["status"] == "booked"
    assert calendar.problem and "secret" not in caplog.text + calendar.problem


def test_half_a_set_up_stops_the_program(monkeypatch):
    assert google_calendar.from_settings(lambda: NOW) is None
    monkeypatch.setenv("GOOGLE_CALENDAR_ID", "x")
    with pytest.raises(SystemExit):
        google_calendar.from_settings(lambda: NOW)
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_FILE", "/no/such/file")
    with pytest.raises(SystemExit):
        google_calendar.from_settings(lambda: NOW)


def test_call_reaches_a_person_when_google_is_down(monkeypatch, calendar, google):
    google.down = True
    monkeypatch.setattr(google_calendar, "from_settings", lambda clock: calendar)
    with TestClient(create_app(":memory:", lambda: NOW, login=False), base_url="http://localhost") as c:
        call = c.post("/api/calls", json={"phone": "9111111111"}).json()
        for line in ("appointment chahiye", "nahi"):
            call = c.post(f"/api/calls/{call['id']}/say", json={"text": line}).json()
        assert call["outcome"] == "transferred"
        assert "cannot be reached" in c.get("/api/staff").json()["calendar"]


# ---- scanner

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SCAN_WITH_GEMINI", "1")
    monkeypatch.setattr(scanner, "ready", lambda: True)
    with TestClient(create_app(":memory:", lambda: NOW, login=False), base_url="http://localhost") as c:
        yield c


def answers(monkeypatch, reply):
    async def ask(photo, kind):
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(scanner, "ask_gemini", ask)


def send(client, photo=PNG, patient=3):
    return client.post("/api/prescriptions/photo", data={"patient_id": patient}, files={"photo": ("p.png", photo)})


def test_a_photo_always_waits_for_staff(client, monkeypatch):
    drug = {"medicine": "Moxifloxacin", "eye": "Right", "drops": 1, "times_per_day": 4, "days": 7}
    answers(monkeypatch, json.dumps({"transcript": "Moxi RE QID", "medicines": [drug, {"medicine": "Tab X"}]}))
    scan = send(client).json()["id"]
    row = client.get("/api/staff").json()["prescriptions"][0]
    assert row["status"] == "pending" and row["raw_text"] == "Moxi RE QID"
    assert row["items"][0]["eye"] == "right" and row["items"][1]["days"] is None
    assert client.post(f"/api/prescriptions/{scan}/approve", json={"items": row["items"]}).status_code == 422


@pytest.mark.parametrize("reply", ["", "not json", '{"medicines": 5}', RuntimeError("secret patient name")])
def test_scanner_failures_save_nothing(client, monkeypatch, reply, caplog):
    answers(monkeypatch, reply)
    answer = send(client)
    assert answer.status_code == 422 and "could not be read" in answer.json()["detail"]
    assert client.get("/api/staff").json()["prescriptions"] == [] and "secret" not in caplog.text


def test_files_that_are_not_photos(client, monkeypatch):
    answers(monkeypatch, RuntimeError("must not be asked"))
    assert "JPEG" in send(client, b"<html>").json()["detail"]
    assert "too large" in send(client, PNG + b"x" * scanner.MAX_BYTES).json()["detail"]
    assert send(client, patient=999).status_code == 404


@pytest.mark.parametrize("written, eye", [("RE", "right"), ("BE", "both"), ("Left eye", "left"), ("both eyes", "both"),
                                          ("?", None), (None, None)])
def test_eye_as_written_on_paper(client, monkeypatch, written, eye):
    answers(monkeypatch, json.dumps({"transcript": "x", "medicines": [{"medicine": "X", "eye": written}]}))
    send(client)
    assert client.get("/api/staff").json()["prescriptions"][0]["items"][0]["eye"] == eye


def test_a_key_alone_does_not_send_photos(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    assert not scanner.ready()
    monkeypatch.setenv("SCAN_WITH_GEMINI", "1")
    assert scanner.ready()
