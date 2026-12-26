"""Calls made for another person, and the notice after booking."""
import asyncio

import pytest

from app import prescriptions
from app.understanding import by_rules
from tests.conftest import NOW
from tests.test_calls import handovers, outcome, talk

RAMESH, KAMLA, SUNITA = "9000000002", "9000000001", "9000000003"    # Ramesh has surgery advised


def booked(db):
    return [(a["name"], a["patient_id"], a["phone"], a["type"]) for a in db.all("SELECT * FROM appointments")]


@pytest.mark.parametrize("text,who", [
    ("मुझे अपनी माँ के लिए अपॉइंटमेंट लेना है", "other"), ("बाबूजी को दिखाना है", "other"),
    ("meri patni ka number lagana hai", "other"), ("किसी और के लिए चाहिए", "other"),
    ("भाई, नंबर लगा दो", None), ("बेटा अपॉइंटमेंट चाहिए", None), ("मेरा नाम माता प्रसाद है", None),
    ("मेरे लिए चाहिए", "self"), ("अपॉइंटमेंट चाहिए", None)])
def test_who_the_call_is_for(text, who):
    assert by_rules(text, NOW.date()).for_whom == who


def test_booking_for_mother_and_the_three_hour_notice(tools, db):
    call, r = talk(tools, "9222", "मुझे अपनी माँ के लिए अपॉइंटमेंट लेना है", "नहीं", "11 बजे",
                   "मेरी माँ का नाम सीता देवी है", "हाँ")
    assert "मरीज़ की आँख में" in r[1]
    assert r[4].startswith("मरीज़ सीता देवी, ")
    assert "3 घंटे तक" in r[5]
    assert booked(db) == [("सीता देवी", None, "9222", "OPD")]


def test_notice_follows_surgery_booking_but_not_a_refusal(tools):
    _, r = talk(tools, RAMESH, "ऑपरेशन कराना है", "नहीं", "कांके", "कोई भी समय", "नहीं")
    assert "3 घंटे" not in " ".join(r)
    _, r = talk(tools, RAMESH, "ऑपरेशन कराना है", "नहीं", "कांके", "कोई भी समय", "हाँ")
    assert "3 घंटे तक" in r[-1]


def test_surgery_for_mother_never_uses_the_sons_approval(tools, db):
    _, r = talk(tools, RAMESH, "मेरी माँ का मोतियाबिंद का ऑपरेशन कराना है", "नहीं", "कांके", "नहीं",
                "हाँ", "11 बजे", "सीता महतो", "हाँ")
    assert r[3] == "क्या यह रमेश महतो जी के बारे में है?"
    assert "ऑपरेशन की तारीख़ से पहले डॉक्टर से जाँच" in r[4]
    assert booked(db) == [("सीता महतो", None, RAMESH, "OPD")]
    assert db.one("SELECT surgery_advised a FROM patients WHERE id=2")["a"] == 1


def test_son_calling_from_the_patients_own_phone(tools, db):
    _, r = talk(tools, RAMESH, "मेरे पिताजी का ऑपरेशन कराना है", "नहीं", "कांके", "हाँ", "कोई भी समय",
                "हाँ, पिताजी के लिए")
    assert r[-2].startswith("मरीज़ रमेश महतो, मोतियाबिंद ऑपरेशन")
    assert booked(db) == [("रमेश महतो", 2, RAMESH, "Cataract")]


def test_someone_else_mentioned_only_at_the_end(tools, db):
    _, r = talk(tools, RAMESH, "ऑपरेशन कराना है", "नहीं", "कांके", "कोई भी समय", "हाँ, यह मेरी माँ के लिए है")
    assert r[-1] == "क्या यह रमेश महतो जी के बारे में है?" and booked(db) == []


def test_new_caller_confirms_and_mentions_mother(tools, db):
    talk(tools, "9222", "अपॉइंटमेंट चाहिए", "नहीं", "11 बजे", "सीता देवी", "हाँ, माँ के लिए")
    assert booked(db) == [("सीता देवी", None, "9222", "OPD")]


def test_records_of_others_are_not_shared(tools):
    _, r = talk(tools, SUNITA, "मेरे पति का पर्चा समझा दीजिए", "नहीं", "ओरमांझी", "नहीं")
    assert "दूसरे मरीज़ का रिकॉर्ड" in r[-1]


def test_second_patient_in_a_call_is_asked_about_their_eye(tools):
    _, r = talk(tools, "9222", "आँख में जलन है, अपॉइंटमेंट चाहिए", "नहीं", "हाँ", "11 बजे", "राम लाल", "हाँ",
                "मेरी पत्नी के लिए भी अपॉइंटमेंट चाहिए", "उनकी आँख में दर्द है")
    assert "मरीज़ की आँख में" in r[-2] and "मरीज़ की आँख का ऑपरेशन" in r[-1]


def test_two_bookings_in_one_call_keep_separate_names(tools, db):
    talk(tools, "9222", "अपॉइंटमेंट चाहिए", "नहीं", "11 बजे", "राम लाल", "हाँ",
         "मेरी पत्नी के लिए भी अपॉइंटमेंट चाहिए", "नहीं", "साढ़े 11 बजे", "सीता देवी", "हाँ")
    assert [b[0] for b in booked(db)] == ["राम लाल", "सीता देवी"]


def test_symptom_of_the_person_being_called_for(tools, db):
    call, r = talk(tools, "9222", "मेरी माँ को दिखाना है", "उनकी आँख में जलन है")
    assert r[-1] == "क्या पिछले कुछ महीनों में मरीज़ की आँख का ऑपरेशन हुआ है?"
    asyncio.run(call.hear("हाँ"))
    assert "Someone is calling for the patient" in handovers(db)[0]["summary"]


# ---- medicines that were not understood

@pytest.fixture
def scanned(db):
    scan = prescriptions.add_scan(db, 3, prescriptions.SAMPLE, NOW)
    items = prescriptions.parse(prescriptions.SAMPLE)
    assert prescriptions.approve(db, scan, items, "Test staff", NOW) == []


HEARD = ("मेरी दवाई समझा दीजिए", "नहीं", "ओरमांझी")


def test_understood_at_once(tools, scanned):
    _, r = talk(tools, SUNITA, *HEARD, "हाँ समझ गई")
    assert r[3].endswith("क्या दवाइयाँ समझ में आ गईं?") and "तकलीफ़" in r[4]


def test_not_understood_reads_one_medicine_at_a_time(tools, scanned):
    _, r = talk(tools, SUNITA, *HEARD, "समझ नहीं आया", "हाँ", "नहीं", "समझ गई")
    assert r[4].startswith("पहली दवा, Moxifloxacin") and "Prednisolone" not in r[4]
    assert r[5].startswith("दूसरी दवा, Prednisolone") and r[6] == r[5]
    assert "तकलीफ़" in r[7]


def test_still_not_understood_reaches_a_person(tools, db, scanned):
    call, _ = talk(tools, SUNITA, *HEARD, "समझ नहीं आया", "नहीं समझी", "नहीं समझी")
    assert outcome(call) == "transferred"
    assert handovers(db)[0]["reason"] == "medicine not understood"
    assert "Moxifloxacin" in handovers(db)[0]["summary"]


def test_asking_to_change_a_medicine_still_goes_to_a_person(tools, db, scanned):
    call, _ = talk(tools, SUNITA, *HEARD, "दवा बंद कर दूँ क्या")
    assert outcome(call) == "transferred" and handovers(db)[0]["reason"] == "medicine question"


def test_showing_the_eye_means_an_appointment():
    assert by_rules("मुझे आँख दिखानी है अपनी", NOW.date()).intent == "opd"
