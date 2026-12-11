"""Doctor's calendar. The mock keeps Google-style events in the database.

"OPD" and "Cataract" blocks say when the doctor works; bookings and "away" events
take time out of them. A real Google Calendar client needs the same three methods.
"""
from datetime import datetime, timedelta
from typing import Protocol

from .config import CATARACT_MINUTES, OPD_MINUTES
from .db import Database

MINUTES = {"OPD": OPD_MINUTES, "Cataract": CATARACT_MINUTES}


class SlotTaken(Exception):
    pass


class Calendar(Protocol):
    def free_slots(self, kind: str, after: datetime, before: datetime) -> list[datetime]: ...
    def add_booking(self, kind: str, start: datetime, title: str) -> int: ...
    def remove_booking(self, event_id: int) -> None: ...


class MockGoogleCalendar:
    def __init__(self, db: Database):
        self.db = db

    def add_event(self, summary, start, end, kind) -> int:
        return self.db.run(
            "INSERT INTO calendar_events (summary,start,end,kind) VALUES (?,?,?,?)",
            summary, start.isoformat(), end.isoformat(), kind)

    def free_slots(self, kind, after, before):
        rows = self.db.all("SELECT * FROM calendar_events WHERE end>? AND start<?",
                           after.isoformat(), before.isoformat())
        for r in rows:
            r["start"] = datetime.fromisoformat(r["start"])
            r["end"] = datetime.fromisoformat(r["end"])
        busy = [r for r in rows if r["kind"] != "block"]
        length = timedelta(minutes=MINUTES[kind])
        slots = set()
        for block in rows:
            if block["kind"] != "block" or block["summary"] != kind:
                continue
            start = block["start"]
            while start + length <= block["end"]:
                clash = any(start < b["end"] and b["start"] < start + length for b in busy)
                if after <= start < before and not clash:
                    slots.add(start)
                start += length
        return sorted(slots)

    def add_booking(self, kind, start, title):
        """Call inside a transaction so the check and the write cannot be split."""
        length = timedelta(minutes=MINUTES[kind])
        if start not in self.free_slots(kind, start, start + length):
            raise SlotTaken(start.isoformat())
        return self.add_event(title, start, start + length, "booking")

    def remove_booking(self, event_id):
        self.db.run("DELETE FROM calendar_events WHERE id=? AND kind='booking'", event_id)
