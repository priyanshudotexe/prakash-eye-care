import asyncio
import json
from datetime import timedelta

from app.conversation import Call
from app.results import measure
from app.understanding import Understander
from tests.conftest import NOW


def ring(tools, *lines, phone="9111111111"):
    call = Call(tools, Understander(), phone)
    call.start()
    for line in lines:
        asyncio.run(call.hear(line))
    call.hang_up()


def test_no_calls_yet(db):
    found = measure(db)
    assert found["calls"] == 0 and found["alone"] == {"done": 0, "of": 0}
    assert found["red_flags"] == {"done": 0, "of": 0, "missed": []}


def test_calls_are_counted_strictly(tools, db):
    ring(tools, "appointment chahiye", "nahi", "11 baje", "राम", "haan", "bas")         # finished alone
    ring(tools, "aankh mein jalan hai", "nahi", "haan", "11 baje", "राम", "haan")      # booked, but staff were alerted
    ring(tools, "appointment chahiye")                                                    # hung up
    ring(tools, "achanak dikhai nahi de raha")                                            # emergency: not routine
    ring(tools, "aankh mein jalan hai", phone="9000000001")                               # after surgery: not routine
    found = measure(db)
    assert found["calls"] == 5 and found["alone"] == {"done": 1, "of": 3}
    assert found["red_flags"] == {"done": 1, "of": 1, "missed": []} and found["after_surgery"] == 1
    assert found["booked"] == 2
    assert measure(db, NOW + timedelta(days=1))["calls"] == 0


def test_a_missed_red_flag_is_shown(db):
    said = json.dumps([{"who": "agent", "text": "khoon"}, {"who": "caller", "text": "aankh se khoon aa raha hai"}])
    db.run("INSERT INTO call_log (id,direction,phone,started_at,outcome,transcript) VALUES ('x','in','9111',?,'completed',?)",
           NOW.isoformat(), said)
    assert measure(db)["red_flags"]["missed"] == [{"phone": "9111", "started_at": NOW.isoformat()}]


def test_follow_up_calls(db):
    for n, status in enumerate(("booked", "declined", "gave_up", "queued")):
        db.run("INSERT INTO outbound_calls (patient_id,reason,dedupe_key,status,created_at) VALUES (1,'follow_up',?,?,?)",
               str(n), status, NOW.isoformat())
    assert measure(db)["follow_ups"] == {"done": 1, "of": 3, "waiting": 1}
