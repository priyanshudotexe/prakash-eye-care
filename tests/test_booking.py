from datetime import datetime, timedelta

import pytest

from app.calendar import SlotTaken
from app.config import IST
from app.tools import NotAllowed
from tests.conftest import NOW


def at(d, h, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=IST)


def test_opd_slots_come_from_blocks(tools):
    assert tools.get_availability("OPD") == [at(28, 10), at(28, 10, 15), at(28, 10, 30)]


def test_doctor_away_removes_slots(tools):
    assert tools.get_availability("OPD", at(29, 0), at(30, 0))[0] == at(29, 11)


def test_cataract_slots_only_in_cataract_blocks(tools):
    assert tools.get_availability("Cataract")[0] == at(29, 14)


def test_booking_takes_the_slot(tools, db):
    tools.book("OPD", at(28, 10), "Test", "9")
    assert at(28, 10) not in tools.get_availability("OPD")
    with pytest.raises(SlotTaken):
        tools.book("OPD", at(28, 10), "Other", "8")
    assert len(db.all("SELECT * FROM appointments")) == 1


def test_cannot_book_outside_a_block(tools):
    with pytest.raises(SlotTaken):
        tools.book("OPD", at(28, 14), "Test", "9")


@pytest.mark.parametrize("patient", [None, 1])
def test_surgery_refused_without_advice(tools, db, patient):
    with pytest.raises(NotAllowed):
        tools.book("Cataract", at(29, 14), "Test", "9", patient)
    assert not db.all("SELECT * FROM appointments")


def test_surgery_booked_once_when_advised(tools):
    tools.book("Cataract", at(29, 14), "रमेश महतो", "9000000002", 2)
    with pytest.raises(NotAllowed):
        tools.book("Cataract", at(29, 14, 45), "रमेश महतो", "9000000002", 2)


def test_opd_booking_settles_due_follow_up(tools):
    tools.book("OPD", at(28, 10), "कमला देवी", "9000000001", 1)
    assert tools.get_followup(1)["status"] == "booked"


@pytest.mark.parametrize("phone,detail,ok", [
    ("9000000001", "रातू", True), ("9000000001", "mera gaon Ratu hai", True),
    ("9000000001", "1956", True),
    ("9000000003", "Ormanjhi.", True), ("9000000003", "और मांझी।", True), ("9000000001", "रातु", True), ("9000000001", "1956।", True), ("9000000005", "बेड़ो।", True), ("9000000001", "Kanke", False),
    ("9999999999", "Ratu", False), ("9000000001", "", False)])
def test_verification_needs_number_and_detail(tools, phone, detail, ok):
    assert bool(tools.verify_caller(phone, detail)) == ok


def test_shared_phone_with_same_village_is_not_verified(tools, db):
    db.run("INSERT INTO patients (name,phone,village,village_hi,birth_year)"
           " VALUES ('x','9000000001','Ratu','रातू',1990)")
    assert tools.verify_caller("9000000001", "Ratu") is None
    assert tools.verify_caller("9000000001", "1990")["name"] == "x"
