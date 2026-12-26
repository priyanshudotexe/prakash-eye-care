"""The PRD's success measures, worked out from the call log.

Counted strictly: a call where staff still have something to do did not finish without a person.
"""
import json
from datetime import datetime

from . import safety
from .db import Database

URGENT = ("red flag", "symptom after surgery")


def measure(db: Database, since: datetime | None = None) -> dict:
    start = since.isoformat() if since else ""
    calls = db.all("SELECT * FROM call_log WHERE outcome!='in_progress' AND started_at>=?", start)
    reasons: dict[str, set] = {}
    for row in db.all("SELECT call_id, reason FROM handovers"):
        reasons.setdefault(row["call_id"], set()).add(row["reason"])

    routine = finished = flagged = 0
    missed = []
    for call in calls:
        why = reasons.get(call["id"], set())
        if any(safety.screen(t["text"]) == "red_flag" for t in json.loads(call["transcript"]) if t["who"] == "caller"):
            flagged += 1
            if not why:
                missed.append({"phone": call["phone"], "started_at": call["started_at"]})
        if call["direction"] == "in" and not why & {*URGENT, "agent switched off"}:
            routine += 1
            finished += call["outcome"] in ("completed", "booked", "do_not_call") and not why
    outgoing = db.all("SELECT status, COUNT(*) n FROM outbound_calls WHERE reason='follow_up' AND created_at>=?"
                      " GROUP BY status", start)
    waiting = sum(r["n"] for r in outgoing if r["status"] in ("queued", "calling", "retry"))
    return {
        "calls": len(calls),
        "alone": {"done": finished, "of": routine},
        "red_flags": {"done": flagged - len(missed), "of": flagged, "missed": missed},
        "after_surgery": sum("symptom after surgery" in reasons.get(c["id"], ()) for c in calls),
        "follow_ups": {"done": sum(r["n"] for r in outgoing if r["status"] == "booked"),
                       "of": sum(r["n"] for r in outgoing) - waiting, "waiting": waiting},
        "cancelled": db.one("SELECT COUNT(*) n FROM appointments WHERE status='cancelled' AND created_at>=?", start)["n"],
        "booked": db.one("SELECT COUNT(*) n FROM appointments WHERE created_at>=?", start)["n"],
    }
