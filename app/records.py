"""What staff write in a patient's record, and cancelling a booking."""
from datetime import date, datetime, timedelta

from .config import FOLLOW_UP_MARGIN_DAYS
from .tools import Tools

FIELDS = ("name", "phone", "village", "village_hi", "birth_year", "consent", "do_not_call",
          "glaucoma_listed", "last_glaucoma_check")


class NotFound(Exception):
    pass


class Refused(ValueError):
    """The message is shown to staff."""


class Records:
    def __init__(self, tools: Tools):
        self.tools, self.db, self.clock = tools, tools.db, tools.clock

    def list(self, search="") -> list[dict]:
        like = "%" + search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        return self.db.all("SELECT * FROM patients WHERE name LIKE ? ESCAPE '\\' OR phone LIKE ? ESCAPE '\\'"
                           " OR village LIKE ? ESCAPE '\\' OR village_hi LIKE ? ESCAPE '\\'"
                           " ORDER BY name LIMIT 100", like, like, like, like)

    def get(self, patient_id: int) -> dict:
        patient = self._patient(patient_id)
        patient["visits"] = self.db.all("SELECT * FROM visits WHERE patient_id=? ORDER BY date DESC, id DESC", patient_id)
        patient["next_check"] = self.db.one("SELECT due_date,status FROM follow_ups WHERE patient_id=? AND"
                                            " status!='done' ORDER BY due_date LIMIT 1", patient_id)
        patient["appointments"] = self.db.all("SELECT * FROM appointments WHERE patient_id=?"
                                              " ORDER BY start DESC LIMIT 20", patient_id)
        return patient

    def save(self, values: dict, patient_id: int | None = None) -> int:
        """Adds a patient, or changes the one given. Consent keeps the day it was given."""
        today = self.clock().date()
        values = {f: values[f] for f in FIELDS}
        if not today.year - 120 <= values["birth_year"] <= today.year:
            raise Refused("Check the year of birth.")
        if values["last_glaucoma_check"] and values["last_glaucoma_check"] > today.isoformat():
            raise Refused("The last glaucoma check cannot be in the future.")
        before = self._patient(patient_id) if patient_id else None
        kept = before and before["consent"] and before["consent_date"]
        values["consent_date"] = (kept or today.isoformat()) if values["consent"] else None
        if before:
            self.db.run(f"UPDATE patients SET {', '.join(f + '=?' for f in values)} WHERE id=?",
                        *values.values(), patient_id)
            return patient_id
        return self.db.run(f"INSERT INTO patients ({','.join(values)}) VALUES ({','.join('?' * len(values))})",
                           *values.values())

    def add_visit(self, patient_id: int, day: date, kind: str, procedure: str | None, glaucoma: bool):
        self._patient(patient_id)
        if day > self.clock().date():
            raise Refused("A visit cannot be in the future.")
        with self.db.transaction():
            self.db.run("INSERT INTO visits (patient_id,date,type,procedure) VALUES (?,?,?,?)",
                        patient_id, day.isoformat(), kind, procedure or None)
            if kind == "OPD":
                self.db.run("UPDATE follow_ups SET status='done' WHERE patient_id=? AND status!='done'"
                            " AND due_date<=?", patient_id, self._covers(day))
            else:
                self.db.run("UPDATE patients SET surgery_advised=0 WHERE id=?", patient_id)
            if glaucoma:
                self.db.run("UPDATE patients SET last_glaucoma_check=MAX(COALESCE(last_glaucoma_check,''),?)"
                            " WHERE id=?", day.isoformat(), patient_id)

    def remove_visit(self, patient_id: int, visit_id: int):
        self.db.run("DELETE FROM visits WHERE id=? AND patient_id=?", visit_id, patient_id)

    def set_next_check(self, patient_id: int, day: date | None):
        """One open check-up at a time, so this also corrects a wrong date. None clears it."""
        self._patient(patient_id)
        if day and day < self.clock().date():
            raise Refused("The next check-up cannot be in the past.")
        with self.db.transaction():
            self.db.run("UPDATE follow_ups SET status='done' WHERE patient_id=? AND status!='done'", patient_id)
            if day:
                self.db.run("INSERT INTO follow_ups (patient_id,due_date) VALUES (?,?)", patient_id, day.isoformat())

    def cancel(self, appointment_id: int, by: str):
        """Frees the slot first: if the calendar cannot be reached, nothing changes here."""
        row = self.db.one("SELECT * FROM appointments WHERE id=?", appointment_id)
        if not row:
            raise NotFound("There is no such booking.")
        if row["status"] != "booked":
            raise Refused("This booking is already cancelled.")
        self.tools.calendar.remove_booking(row["event_id"])
        with self.db.transaction():
            self.db.run("UPDATE appointments SET status='cancelled', cancelled_by=? WHERE id=?", by, appointment_id)
            if row["type"] == "Cataract":
                self.db.run("UPDATE patients SET surgery_advised=1 WHERE id=?", row["patient_id"])
            elif row["patient_id"] and not self.db.one(
                    "SELECT 1 FROM appointments WHERE patient_id=? AND type='OPD' AND status='booked' AND start>=?",
                    row["patient_id"], self.clock().isoformat()):
                self._reopen_checks(row)

    def _reopen_checks(self, row):
        day = datetime.fromisoformat(row["start"]).date()
        for check in self.db.all("SELECT id FROM follow_ups WHERE patient_id=? AND status='booked' AND due_date<=?",
                                 row["patient_id"], self._covers(day)):
            self.db.run("UPDATE follow_ups SET status='due' WHERE id=?", check["id"])
            # Lets the daily job call again: each check-up is otherwise called about only once.
            self.db.run("UPDATE outbound_calls SET dedupe_key=dedupe_key||':'||id WHERE dedupe_key=? AND status='booked'",
                        f"follow_up:{check['id']}")

    def _patient(self, patient_id) -> dict:
        row = self.db.one("SELECT * FROM patients WHERE id=?", patient_id)
        if not row:
            raise NotFound("There is no such patient.")
        return row

    @staticmethod
    def _covers(day: date) -> str:
        return (day + timedelta(days=FOLLOW_UP_MARGIN_DAYS)).isoformat()
