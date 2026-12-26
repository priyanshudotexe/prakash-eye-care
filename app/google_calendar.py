"""The doctor's real Google Calendar, reached with a service account.

Events titled "OPD" or "Cataract" say when the doctor works. Everything else that shows as
busy, including our own bookings, takes time out of them.
"""
import asyncio
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from urllib.parse import quote
from uuid import uuid4

from .calendar import MINUTES, SlotTaken, slots_in
from .config import IST

log = logging.getLogger(__name__)
SCOPE = "https://www.googleapis.com/auth/calendar.events"
AHEAD, MAX_AGE, EVERY, TIMEOUT = timedelta(days=60), 180, 60, 5


class CalendarDown(Exception):
    pass


def from_settings(clock):
    """None if neither setting is there. Half a set-up is an error, never the demo calendar."""
    calendar_id = os.environ.get("GOOGLE_CALENDAR_ID", "").strip()
    key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    if not calendar_id and not key_file:
        return None
    if not calendar_id or not key_file or not os.path.isfile(key_file):
        raise SystemExit("Google Calendar needs both GOOGLE_CALENDAR_ID and GOOGLE_SERVICE_ACCOUNT_FILE,"
                         " and the file must exist.")
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials
    return GoogleCalendar(AuthorizedSession(Credentials.from_service_account_file(key_file, scopes=[SCOPE])),
                          calendar_id, clock)


class GoogleCalendar:
    def __init__(self, session, calendar_id, clock):
        self.session, self.clock, self.problem = session, clock, ""
        self.url = f"https://www.googleapis.com/calendar/v3/calendars/{quote(calendar_id, safe='')}/events"
        self.events, self.span, self.read_at, self.lock = [], None, 0.0, threading.RLock()
        self.changes = 0        # bookings made or removed here

    # ---- the three methods every calendar has

    def free_slots(self, kind, after, before):
        with self.lock:
            fresh = self.span and time.monotonic() - self.read_at < MAX_AGE
            if not (fresh and self.span[0] <= after and before <= self.span[1]):
                return slots_in(self._fetch(after, before), kind, after, before)
            return slots_in(self.events, kind, after, before)

    def add_booking(self, kind, start, title):
        """Looks at the calendar again just before writing. Google has no all-or-nothing booking."""
        end, event = start + timedelta(minutes=MINUTES[kind]), uuid4().hex
        with self.lock:
            if start not in slots_in(self._fetch(start, end), kind, start, end):
                self._forget()
                raise SlotTaken(start.isoformat())
            try:
                self._call("POST", json={"id": event, "summary": title, "start": {"dateTime": start.isoformat()},
                                         "end": {"dateTime": end.isoformat()},
                                         "extendedProperties": {"private": {"madeBy": "voice-agent"}}})
            except CalendarDown:
                self._undo(event)       # the answer may have been lost after Google saved it
                raise
            self.changes += 1
            self.events.append({"id": event, "summary": title, "start": start, "end": end, "kind": "busy"})
        return event

    def remove_booking(self, event_id):
        with self.lock:
            self._call("DELETE", f"/{quote(str(event_id), safe='')}", gone_is_fine=True)
            self.changes += 1
            self.events = [e for e in self.events if e["id"] != event_id]

    # ---- reading ahead

    async def keep_fresh(self):
        while True:
            try:
                await asyncio.to_thread(self.refresh)
            except CalendarDown:
                pass        # already logged, and shown on the staff page
            await asyncio.sleep(EVERY)

    def refresh(self):
        """Asks Google without holding the lock, so a slow answer never holds up a call."""
        span, changes, began = (self.clock(), self.clock() + AHEAD), self.changes, time.monotonic()
        events = self._fetch(*span)
        with self.lock:
            if changes == self.changes:     # otherwise this reading may miss a new booking
                self.events, self.span, self.read_at = events, span, began

    def _forget(self):
        self.span = None

    def _undo(self, event):
        try:
            self._call("DELETE", f"/{event}", gone_is_fine=True)
        except CalendarDown:
            log.warning("calendar: a booking may be left over, event %s", event)

    # ---- talking to Google

    def _fetch(self, after, before) -> list[dict]:
        found, page = [], None
        while True:
            answer = self._call("GET", params={
                "timeMin": after.isoformat(), "timeMax": before.isoformat(), "singleEvents": "true",
                "maxResults": 2500, **({"pageToken": page} if page else {})})
            found += [e for e in map(_event, answer.get("items", [])) if e]
            page = answer.get("nextPageToken")
            if not page:
                return found

    def _call(self, method, path="", gone_is_fine=False, **more) -> dict:
        try:
            answer = self.session.request(method, self.url + path, timeout=TIMEOUT, **more)
            if not (gone_is_fine and answer.status_code in (404, 410)):
                answer.raise_for_status()
            self.problem = ""
            return answer.json() if method != "DELETE" else {}
        except Exception as error:      # the message can hold a patient's name, so it is not logged
            status = getattr(getattr(error, "response", None), "status_code", "")
            self.problem = f"Google Calendar cannot be reached ({status or type(error).__name__})"
            log.warning("calendar: %s failed, %s %s", method, type(error).__name__, status)
            raise CalendarDown from None


def _event(raw: dict) -> dict | None:
    """None for events that do not affect the doctor's time."""
    if raw.get("status") == "cancelled":
        return None
    title = raw.get("summary", "").strip()
    kind = next((k for k in MINUTES if k.lower() == title.lower()), None)
    if "dateTime" not in raw["start"]:      # all day
        if kind or raw.get("transparency") == "transparent":
            return None
        start, end = (datetime.fromisoformat(raw[x]["date"]).replace(tzinfo=IST) for x in ("start", "end"))
    else:
        start, end = (datetime.fromisoformat(raw[x]["dateTime"]).astimezone(IST) for x in ("start", "end"))
    if not kind and raw.get("transparency") == "transparent":
        return None
    return {"id": raw["id"], "summary": kind or title, "start": start, "end": end, "kind": "block" if kind else "busy"}
