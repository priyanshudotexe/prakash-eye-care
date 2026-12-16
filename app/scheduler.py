"""Finds patients to call: missed follow-ups daily, glaucoma checks monthly."""
from datetime import datetime, timedelta

from .config import (CALL_HOURS, GLAUCOMA_AGE, GLAUCOMA_AGE_DAYS, GLAUCOMA_LISTED_DAYS, MAX_ATTEMPTS)
from .db import Database

CAN_CALL = "p.consent=1 AND p.do_not_call=0"
NO_BOOKING = ("NOT EXISTS (SELECT 1 FROM appointments a WHERE a.patient_id=p.id AND"
              " a.status='booked' AND a.start>=:now)")
NOT_QUEUED = ("NOT EXISTS (SELECT 1 FROM outbound_calls o WHERE o.patient_id=p.id AND"
              " o.status IN ('queued','calling','retry'))")


def _queue(db, patient_id, reason, key, now) -> int:
    before = db.one("SELECT COUNT(*) n FROM outbound_calls")["n"]
    db.run("INSERT OR IGNORE INTO outbound_calls (patient_id,reason,dedupe_key,created_at)"
           " VALUES (?,?,?,?)", patient_id, reason, key, now.isoformat())
    return db.one("SELECT COUNT(*) n FROM outbound_calls")["n"] - before


def queue_missed_follow_ups(db: Database, now: datetime) -> int:
    rows = db.conn.execute(
        f"SELECT p.id pid, f.id fid FROM follow_ups f JOIN patients p ON p.id=f.patient_id WHERE"
        f" f.status='due' AND f.due_date<:today AND {CAN_CALL} AND {NO_BOOKING} AND {NOT_QUEUED}"
        " AND NOT EXISTS (SELECT 1 FROM visits v WHERE v.patient_id=p.id AND v.date>=f.due_date)",
        {"today": now.date().isoformat(), "now": now.isoformat()}).fetchall()
    return sum(_queue(db, r["pid"], "follow_up", f"follow_up:{r['fid']}", now) for r in rows)


def queue_glaucoma_checks(db: Database, now: datetime) -> int:
    ago = lambda days: (now.date() - timedelta(days=days)).isoformat()
    rows = db.conn.execute(
        f"SELECT p.id pid FROM patients p WHERE {CAN_CALL} AND {NO_BOOKING} AND {NOT_QUEUED} AND ("
        " (p.glaucoma_listed=1 AND COALESCE(p.last_glaucoma_check,'')<:listed) OR"
        " (p.birth_year<=:born AND COALESCE(p.last_glaucoma_check,'')<:aged))",
        {"now": now.isoformat(), "listed": ago(GLAUCOMA_LISTED_DAYS), "aged": ago(GLAUCOMA_AGE_DAYS),
         "born": now.year - GLAUCOMA_AGE}).fetchall()
    return sum(_queue(db, r["pid"], "glaucoma", f"glaucoma:{r['pid']}:{now:%Y-%m}", now) for r in rows)


def run_due_jobs(db: Database, now: datetime) -> dict:
    """Safe to call often: each job runs once per day or month."""
    done = {}
    for name, period, job in (("follow_ups", f"{now:%Y-%m-%d}", queue_missed_follow_ups),
                              ("glaucoma", f"{now:%Y-%m}", queue_glaucoma_checks)):
        last = db.one("SELECT value FROM settings WHERE key=?", f"job_{name}")
        if not last or last["value"] != period:
            done[name] = job(db, now)
            db.run("INSERT OR REPLACE INTO settings VALUES (?,?)", f"job_{name}", period)
    return done


def claim(db: Database, outbound_id: int, now: datetime) -> tuple[dict | None, str]:
    """Take a queued call to dial. Rules are checked again because things change."""
    row = db.one("SELECT o.*, p.phone, p.consent, p.do_not_call FROM outbound_calls o"
                 " JOIN patients p ON p.id=o.patient_id WHERE o.id=?", outbound_id)
    if not row or row["status"] not in ("queued", "retry"):
        return None, "This call is not waiting to be made."
    if not db.flag("agent_on"):
        return None, "The agent is switched off."
    if not row["consent"] or row["do_not_call"]:
        return None, "This patient has not agreed to calls."
    if not db.flag("any_hour") and not CALL_HOURS[0] <= now.hour < CALL_HOURS[1]:
        return None, f"Calls are made only from {CALL_HOURS[0]}:00 to {CALL_HOURS[1]}:00."
    if row["attempts"] >= MAX_ATTEMPTS:
        return None, "This patient has already been tried the maximum number of times."
    db.run("UPDATE outbound_calls SET status='calling', attempts=attempts+1 WHERE id=?", outbound_id)
    return row, ""
