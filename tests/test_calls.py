import asyncio
import json
from datetime import timedelta

import pytest

from app import prescriptions, scheduler
from app.conversation import Call
from app.understanding import Understander, Understanding
from tests.conftest import NOW

understand = Understander()


def talk(tools, phone, *lines, outbound=None, brain=understand):
    call = Call(tools, brain, phone, outbound)
    replies = [call.start()]

    async def run():
        for line in lines:
            replies.append(await call.hear(line))
    asyncio.run(run())
    return call, replies


def outcome(call):
    return call.db.one("SELECT * FROM call_log WHERE id=?", call.id)["outcome"]


def handovers(db):
    return db.all("SELECT * FROM handovers")


def test_new_caller_books_opd(tools, db):
    call, r = talk(tools, "9111", "appointment chahiye", "नहीं", "साढ़े दस बजे", "मेरा नाम राम लाल है")
    assert not db.all("SELECT * FROM appointments")     # nothing saved before "yes"
    assert "राम लाल जी" in r[-1] and "साढ़े 10 बजे" in r[-1]
    asyncio.run(call.hear("haan sahi hai"))
    row = db.one("SELECT * FROM appointments")
    assert (row["name"], row["start"][11:16], row["type"]) == ("राम लाल", "10:30", "OPD")
    asyncio.run(call.hear("bas, dhanyavaad"))
    assert call.ended and outcome(call) == "booked"


def test_opening_line_then_eye_question_before_anything_else(tools):
    call, r = talk(tools, "9111", "appointment chahiye", "nahi")
    assert r[0].endswith("आज मैं आपकी कैसे सहायता कर सकती हूँ?")
    assert "तकलीफ़" in r[1] and "समय ख़ाली है" in r[2]


def test_times_are_offered_as_ranges(tools, db):
    _, r = talk(tools, "9111", "appointment", "nahi")
    assert "सुबह 10 बजे से दोपहर 1 बजे तक और शाम 4 बजे से 6 बजे तक" in r[-1]
    tools.book("OPD", NOW.replace(hour=11), "x", "8")   # one short gap does not split the range
    _, r = talk(tools, "9111", "appointment", "nahi")
    assert "सुबह 10 बजे से दोपहर 1 बजे तक और" in r[-1]
    _, r = talk(tools, "9111", "appointment", "nahi", "gyarah baje", "राम")
    assert "सबसे पास सुबह पौने 11 बजे" in r[3] and "पौने 11" in r[-1]
    _, r = talk(tools, "9111", "kal ka appointment", "nahi")     # doctor away 10-11, surgery later
    assert "मंगलवार" in r[-1] and "सुबह 11 बजे से दोपहर 1 बजे तक समय" in r[-1]


@pytest.mark.parametrize("said,start", [
    ("11 baje", "11:00"), ("सवा ग्यारह बजे", "11:15"), ("पौने बारह", "11:45"), ("10:30 बजे", "10:30"),
    ("शाम को पाँच बजे", "17:00"), ("सुबह", "10:00"), ("शाम को", "16:00"), ("koi bhi samay", "10:00"),
    ("10 से 11 के बीच", "10:00"), ("ग्यारह", "11:00"), ("11 बजकर 30 मिनट", "11:30"), ("6 baje", "17:45")])
def test_caller_names_a_time(tools, db, said, start):
    talk(tools, "9111", "appointment", "nahi", said, "राम", "haan")
    assert db.one("SELECT * FROM appointments")["start"][11:16] == start


def test_time_outside_hours_repeats_the_ranges(tools):
    _, r = talk(tools, "9111", "appointment", "nahi", "2 baje")
    assert "उस समय जगह ख़ाली नहीं" in r[-1] and "सुबह 10 बजे से" in r[-1]


def test_sentences_from_real_demo_calls(tools, db):
    """These were wrongly handed over when the demo was first tried by voice."""
    call, r = talk(tools, "9111", "मुझे अपॉइंटमेंट चाहिए, मुझे नंबर लगाना है।", "नहीं", "10:30 बजे आ सकती हूँ मैं।", "राम", "हाँ")
    assert db.one("SELECT * FROM appointments")["start"][11:16] == "10:30"
    call, r = talk(tools, "9111", "appointment", "nahi", "मुझे 28 दिसंबर, साढ़े तीन।")
    assert not call.ended and "शाम 4 बजे" in r[-1]
    call, r = talk(tools, "9111", "मेरी आँख में अभी कोई तकलीफ़ नहीं है, लेकिन मुझे डॉक्टर साहब को दिखाना है। "
                   "मेरे को दूर का नहीं दिख रहा है।", "नहीं", "हाँ", "11 बजे", "राम", "हाँ")
    assert outcome(call) == "booked"


def test_changing_the_time_at_read_back(tools, db):
    talk(tools, "9111", "appointment", "nahi", "11 baje", "राम", "nahi, 12 baje", "haan")
    assert db.one("SELECT * FROM appointments")["start"][11:16] == "12:00"


def test_requested_day_and_time(tools):
    call, r = talk(tools, "9111", "mangalvar shaam appointment", "nahi")
    assert "ख़ाली नहीं" in r[-1]                 # Tuesday afternoon is for surgery
    call, r = talk(tools, "9111", "budhvar 5 baje appointment chahiye", "nahi", "राम")
    assert "बुधवार" in r[-1] and "शाम 5" in r[-1]


def test_saying_no_at_read_back_saves_nothing(tools, db):
    talk(tools, "9111", "appointment", "nahi", "koi bhi", "राम", "nahi")
    assert not db.all("SELECT * FROM appointments")


def test_slot_taken_during_the_call(tools, db):
    call, _ = talk(tools, "9111", "appointment", "nahi", "koi bhi", "राम")
    tools.book("OPD", call.slot, "Other", "8")
    assert "भर गया" in asyncio.run(call.hear("haan"))
    assert len(db.all("SELECT * FROM appointments")) == 1


@pytest.mark.parametrize("before", [[], ["appointment"], ["appointment", "nahi"],
                                    ["appointment", "nahi", "koi bhi"],
                                    ["appointment", "nahi", "koi bhi", "राम"],
                                    ["parcha samjhao", "nahi"], ["haan"], ["jalan hai"]])
def test_red_flag_wins_at_every_step(tools, db, before):
    call, _ = talk(tools, "9000000003", *before, "achanak dikhai nahi de raha")
    assert call.ended and outcome(call) == "transferred"
    assert handovers(db)[-1]["urgency"] == "urgent"


def test_red_flag_when_operator_is_busy(tools, db):
    db.set_flag("operator_free", False)
    call, r = talk(tools, "9111", "aankh mein chot lagi")
    assert outcome(call) == "callback" and "30 मिनट" in r[-1]
    assert handovers(db)[0]["live"] == 0


def test_symptom_after_surgery_goes_to_a_person(tools, db):
    call, r = talk(tools, "9000000001", "jalan hai")        # number of a recent surgery patient
    assert call.ended and "ऑपरेशन" not in r[-1]             # not verified, so nothing revealed
    call, _ = talk(tools, "9111", "jalan hai", "haan")
    assert call.ended
    call, _ = talk(tools, "9111", "jalan hai", "pata nahi haan shayad")
    assert call.ended
    assert all(h["urgency"] == "urgent" for h in handovers(db))


def test_ordinary_symptom_leads_to_consultation_and_alert(tools, db):
    call, r = talk(tools, "9111", "thodi khujli hai", "nahi", "haan", "koi bhi", "राम", "haan")
    assert "डॉक्टर को दिखाना" in r[2] and "बुक हो गया" in r[-1]
    assert [h["reason"] for h in handovers(db)] == ["symptom"]


def test_two_failures_reach_a_person(tools, db):
    call, r = talk(tools, "9111", "xyz", "abc")
    assert call.ended and handovers(db)[0]["reason"] == "not understood"


def test_surgery_needs_advice(tools, db):
    _, r = talk(tools, "9000000003", "motiyabind ka operation karana hai", "nahi", "Ormanjhi")
    assert "पहले डॉक्टर से जाँच" in r[-1]
    _, r = talk(tools, "9111", "operation karana hai", "nahi", "Ranchi", "Ranchi", "haan")
    assert "डॉक्टर से मिलने" in r[-1]


def test_advised_patient_books_surgery(tools, db):
    _, r = talk(tools, "9000000002", "operation ki tarikh chahiye", "nahi", "1961", "koi bhi", "haan")
    assert db.one("SELECT * FROM appointments")["type"] == "Cataract"


def test_follow_up_date_needs_verification(tools):
    _, r = talk(tools, "9000000001", "agli jaanch kab hai", "nahi", "Ratu")
    assert "23 दिसंबर" in r[-1]
    _, r = talk(tools, "9000000001", "agli jaanch kab hai", "nahi", "Kanke", "1900")
    assert "दिसंबर" not in "".join(r)


def scan(db, patient=3, approve=True):
    sid = prescriptions.add_scan(db, patient, prescriptions.SAMPLE, NOW)
    if approve:
        items = json.loads(db.one("SELECT items FROM prescriptions WHERE id=?", sid)["items"])
        assert prescriptions.approve(db, sid, items, "staff", NOW) == []


def test_prescription_explained_then_nudge(tools, db):
    scan(db)
    _, r = talk(tools, "9000000003", "parcha samjhao", "nahi", "Ormanjhi", "haan", "abhi bhi jalan hai", "nahi")
    assert "Moxifloxacin 0.5% eye drops: दाईं आँख में, 1 बूँद, दिन में 4 बार, 7 दिन तक" in r[3]
    assert "अपॉइंटमेंट" in r[-1]


def test_unapproved_scan_is_never_read_out(tools, db):
    scan(db)
    scan(db, approve=False)     # a newer scan is waiting: the old one may be out of date
    call, r = talk(tools, "9000000003", "parcha samjhao", "nahi", "Ormanjhi")
    assert call.ended and "Moxi" not in "".join(r)


def test_incomplete_scan_cannot_be_approved(db):
    sid = prescriptions.add_scan(db, 3, "1. Something eye drops - 1 drop - 7 days", NOW)
    items = json.loads(db.one("SELECT items FROM prescriptions WHERE id=?", sid)["items"])
    assert len(prescriptions.approve(db, sid, items, "staff", NOW)) == 2
    assert db.one("SELECT status FROM prescriptions WHERE id=?", sid)["status"] == "pending"


def test_medicine_change_goes_to_a_person(tools, db):
    call, _ = talk(tools, "9000000003", "kya dawa band kar doon")
    assert call.ended and handovers(db)[0]["reason"] == "medicine question"


def test_unapproved_playbook_is_not_spoken(tools, db):
    db.run("UPDATE playbooks SET approved_by=NULL")
    call, r = talk(tools, "9111", "jalan hai", "nahi")
    assert call.ended and "दिखाना ठीक रहेगा" not in r[-1]
    call, r = talk(tools, "9111", "achanak dikhai nahi de raha")
    assert outcome(call) == "transferred"       # still reaches a person


def test_off_switch(tools, db):
    db.set_flag("agent_on", False)
    call, _ = talk(tools, "9111")
    assert call.ended and outcome(call) == "transferred"


def test_model_text_is_never_spoken_and_failures_are_safe(tools, db):
    async def broken(*_):
        raise RuntimeError("model down")
    call, _ = talk(tools, "9111", "appointment", brain=broken)
    assert call.ended and handovers(db)

    async def wrong(*_):
        return Understanding(intent="surgery", answer="no")
    call, _ = talk(tools, "9111", "dikhai nahi de raha", brain=wrong)
    assert handovers(db)[-1]["reason"] == "red flag"


# ---- outgoing calls

def test_jobs_pick_the_right_patients_once(db):
    assert scheduler.run_due_jobs(db, NOW) == {"follow_ups": 1, "glaucoma": 2}
    assert scheduler.run_due_jobs(db, NOW) == {}
    queued = {(o["patient_id"], o["reason"]) for o in db.all("SELECT * FROM outbound_calls")}
    assert queued == {(1, "follow_up"), (4, "glaucoma"), (5, "glaucoma")}


def test_jobs_respect_consent_and_bookings(tools, db):
    db.run("UPDATE patients SET do_not_call=1 WHERE id=1")
    db.run("UPDATE patients SET consent=0 WHERE id=4")
    tools.book("OPD", tools.get_availability("OPD")[0], "x", "9000000005", 5)
    scheduler.run_due_jobs(db, NOW)
    assert not db.all("SELECT * FROM outbound_calls")


def dial(db, patient, hour=11):
    scheduler.run_due_jobs(db, NOW)
    row = db.one("SELECT id FROM outbound_calls WHERE patient_id=?", patient)
    return scheduler.claim(db, row["id"], NOW.replace(hour=hour))


def test_no_calls_at_night_or_twice_at_once(db):
    assert dial(db, 1, hour=20)[0] is None
    assert dial(db, 1)[0] and dial(db, 1)[0] is None


def status(db, patient):
    return db.one("SELECT status FROM outbound_calls WHERE patient_id=?", patient)["status"]


def test_outgoing_call_books(tools, db):
    row, _ = dial(db, 1)
    _, r = talk(tools, row["phone"], "haan", "nahi", "haan", "koi bhi", "haan", outbound=row)
    assert "जाँच" not in r[0]       # reason not given before the person confirms
    assert status(db, 1) == "booked" and tools.get_followup(1)["status"] == "booked"


def test_outgoing_call_other_endings(tools, db):
    row, _ = dial(db, 4)
    talk(tools, row["phone"], "nahi", outbound=row)
    assert status(db, 4) == "retry"
    row, _ = dial(db, 4)
    talk(tools, row["phone"], "mujhe call mat karo", outbound=row)
    assert status(db, 4) == "do_not_call" and dial(db, 4)[0] is None
    row, _ = dial(db, 5)
    talk(tools, row["phone"], "haan", "haan bahut dard hai", outbound=row)
    assert status(db, 5) == "handed_over"


def test_outgoing_call_does_not_unlock_records(tools, db):
    scan(db, 4)
    row, _ = dial(db, 4)
    _, r = talk(tools, row["phone"], "haan", "nahi", "nahi", "mera parcha samjhao", outbound=row)
    assert "Moxi" not in r[-1] and "गाँव" in r[-1]


def test_gives_up_after_three_attempts(tools, db):
    for expected in ("retry", "retry", "gave_up"):
        row, _ = dial(db, 1)
        call, _ = talk(tools, row["phone"], outbound=row)
        call.hang_up()
        assert status(db, 1) == expected
    assert dial(db, 1)[0] is None


def test_stray_talk_is_not_saved_as_a_name(tools):
    call, r = talk(tools, "9111", "appointment chahiye", "nahi", "11 baje", "हाँ, सही है।")
    assert r[-1].endswith("मरीज़ का पूरा नाम बताइए।") and call.name is None
    call, r = talk(tools, "9111", "appointment chahiye", "nahi", "11 baje", "और और और इसमें।")
    assert r[-1].endswith("मरीज़ का पूरा नाम बताइए।") and call.name is None
    assert "रतन देवी जी" in asyncio.run(call.hear("मेरा नाम रतन देवी है"))


def test_asking_again_does_not_repeat_the_introduction(tools):
    _, r = talk(tools, "9111", "रातू।")
    assert r[-1] == "माफ़ कीजिए, समझ नहीं आया। आज मैं आपकी कैसे सहायता कर सकती हूँ?"


def test_a_time_is_not_saved_as_a_name(tools):
    call, r = talk(tools, "9111", "appointment chahiye", "nahi", "11 baje", "पाँच बजे कर दीजिए")
    assert call.name is None and call.slot.hour == 17 and r[-1].endswith("मरीज़ का पूरा नाम बताइए।")
    call, r = talk(tools, "9111", "appointment chahiye", "nahi", "11 baje", "राम", "मेरा नाम रतन देवी है")
    assert "रतन देवी जी" in r[-1] and "11 बजे" in r[-1]
