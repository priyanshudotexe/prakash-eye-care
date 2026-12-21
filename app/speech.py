"""Dates and times as an elderly Hindi speaker would say them."""
from datetime import date, datetime

DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
          "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]


def say_date(d: date) -> str:
    return f"{DAYS[d.weekday()]}, {d.day} {MONTHS[d.month - 1]}"


def _part(t: datetime) -> str:
    return "सुबह" if t.hour < 12 else "दोपहर" if t.hour < 16 else "शाम"


def _clock(t: datetime) -> str:
    hour, following = (t.hour - 1) % 12 + 1, t.hour % 12 + 1
    if t.minute == 30:
        return {1: "डेढ़ बजे", 2: "ढाई बजे"}.get(hour, f"साढ़े {hour} बजे")
    return {0: f"{hour} बजे", 15: f"सवा {hour} बजे", 45: f"पौने {following} बजे"}.get(
        t.minute, f"{hour} बजकर {t.minute} मिनट")


def say_time(t: datetime) -> str:
    return f"{_part(t)} {_clock(t)}"


def say_range(start: datetime, end: datetime) -> str:
    until = _clock(end) if _part(start) == _part(end) else say_time(end)
    return f"{say_time(start)} से {until} तक"


def say_slot(t: datetime) -> str:
    return f"{say_date(t.date())}, {say_time(t)}"
