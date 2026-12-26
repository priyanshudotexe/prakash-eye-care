"""Made-up patients and calendar for the demo. None of these are real people."""
from datetime import datetime, time, timedelta

from . import playbooks
from .calendar import MockGoogleCalendar
from .config import IST
from .db import Database


def seed(db: Database, now: datetime, demo=True):
    if not demo:
        return playbooks.load_defaults(db, "", approved=False)
    if db.one("SELECT 1 FROM patients"):
        return
    today = now.date()
    day = lambda n: (today + timedelta(days=n)).isoformat()
    playbooks.load_defaults(db, day(0))

    people = [
        # name, phone, village, Hindi spelling, born, listed, last check, surgery advised
        ("कमला देवी", "9000000001", "Ratu", "रातू", 1956, 0, day(-30), 0),
        ("रमेश महतो", "9000000002", "Kanke", "कांके", 1961, 0, day(-20), 1),
        ("सुनीता कुमारी", "9000000003", "Ormanjhi", "ओरमांझी", 1984, 0, None, 0),
        ("अब्दुल अंसारी", "9000000004", "Mandar", "मांडर", 1951, 1, day(-120), 0),
        ("बिरसा उरांव", "9000000005", "Bero", "बेड़ो", 1959, 0, None, 0),
    ]
    for name, phone, village, village_hi, born, listed, check, advised in people:
        db.run("INSERT INTO patients (name,phone,village,village_hi,birth_year,consent,"
               "consent_date,glaucoma_listed,last_glaucoma_check,surgery_advised)"
               " VALUES (?,?,?,?,?,1,?,?,?,?)", name, phone, village, village_hi, born,
               day(-60), listed, check, advised)
    db.run("INSERT INTO visits (patient_id,date,type,procedure) VALUES"
           " (1,?,'surgery','cataract, right eye')", day(-35))
    db.run("INSERT INTO visits (patient_id,date,type) VALUES (2,?,'OPD')", day(-10))
    db.run("INSERT INTO visits (patient_id,date,type) VALUES (3,?,'OPD')", day(-5))
    db.run("INSERT INTO follow_ups (patient_id,due_date) VALUES (1,?)", day(-5))
    db.run("INSERT INTO follow_ups (patient_id,due_date) VALUES (3,?)", day(9))

    cal = MockGoogleCalendar(db)
    at = lambda d, h, m=0: datetime.combine(d, time(h, m), IST)
    for n in range(0, 45):
        d = today + timedelta(days=n)
        if d.weekday() == 6:
            continue
        cal.add_event("OPD", at(d, 10), at(d, 13), "block")
        if d.weekday() in (1, 4):
            cal.add_event("Cataract", at(d, 14), at(d, 17), "block")
        else:
            cal.add_event("OPD", at(d, 16), at(d, 18), "block")
    tomorrow = today + timedelta(days=1)
    cal.add_event("Doctor away", at(tomorrow, 10), at(tomorrow, 11), "away")
