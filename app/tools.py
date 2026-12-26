"""The only actions the agent can take. Each rule is enforced here, not in a prompt."""
from datetime import datetime, timedelta

from .calendar import Calendar
from .config import FOLLOW_UP_MARGIN_DAYS, now_ist
from .db import Database
from .words import says_name


class NotAllowed(Exception):
    pass


class Tools:
    def __init__(self, db: Database, calendar: Calendar, clock=now_ist):
        self.db, self.calendar, self.clock = db, calendar, clock

    def verify_caller(self, phone, detail: str) -> dict | None:
        """Number plus village or birth year must match exactly one patient."""
        found = [p for p in self.db.all("SELECT * FROM patients WHERE phone=?", phone)
                 if any(says_name(detail, str(p[f])) for f in ("village", "village_hi", "birth_year"))]
        return found[0] if len(found) == 1 else None

    def get_availability(self, kind, after=None, before=None, limit=3) -> list[datetime]:
        now = self.clock()
        after = max(after or now, now + timedelta(minutes=30))
        return self.calendar.free_slots(kind, after, before or after + timedelta(days=30))[:limit]

    def book(self, kind, start, name, phone, patient_id=None, by="agent") -> int:
        with self.db.transaction():
            if kind == "Cataract":
                patient = self.db.one("SELECT * FROM patients WHERE id=?", patient_id)
                if not patient or not patient["surgery_advised"]:
                    raise NotAllowed("surgery needs a verified patient with surgery advised")
            event = self.calendar.add_booking(kind, start, f"{kind}: {name}")
            try:
                return self._record(kind, start, name, phone, patient_id, by, event)
            except BaseException:       # an outside calendar does not undo itself
                self.calendar.remove_booking(event)
                raise

    def _record(self, kind, start, name, phone, patient_id, by, event) -> int:
        appointment = self.db.run(
            "INSERT INTO appointments (patient_id,name,phone,type,start,event_id,booked_by,"
            "created_at) VALUES (?,?,?,?,?,?,?,?)", patient_id, name, phone, kind,
            start.isoformat(), event, by, self.clock().isoformat())
        if kind == "Cataract":
            self.db.run("UPDATE patients SET surgery_advised=0 WHERE id=?", patient_id)
        elif patient_id:
            self.db.run("UPDATE follow_ups SET status='booked' WHERE patient_id=? AND"
                        " status='due' AND due_date<=?", patient_id,
                        (start.date() + timedelta(days=FOLLOW_UP_MARGIN_DAYS)).isoformat())
        return appointment

    def get_followup(self, patient_id) -> dict | None:
        return self.db.one("SELECT * FROM follow_ups WHERE patient_id=? AND status!='done'"
                           " ORDER BY due_date LIMIT 1", patient_id)

    def get_prescription(self, patient_id) -> dict | None:
        """Latest scan, but only if staff approved it: never fall back to an older one."""
        row = self.db.one("SELECT * FROM prescriptions WHERE patient_id=? AND status!='rejected'"
                          " ORDER BY scanned_at DESC, id DESC LIMIT 1", patient_id)
        return row if row and row["status"] == "approved" else None

    def handover(self, call_id, phone, reason, summary, urgency="normal", transfer=True,
                 force=False) -> bool:
        """Returns True if the operator is free and the call is forwarded now."""
        live = force or (transfer and self.db.flag("operator_free"))
        self.db.run("INSERT INTO handovers (call_id,phone,reason,summary,urgency,live,created_at)"
                    " VALUES (?,?,?,?,?,?,?)", call_id, phone, reason, summary, urgency,
                    int(live), self.clock().isoformat())
        return live
