"""Prescription scans: read, checked by staff, then explained from fixed templates."""
import json
import re

SAMPLE = """PRAKASH EYE CARE (SAMPLE - NOT A REAL PRESCRIPTION)
1. Moxifloxacin 0.5% eye drops - Right eye - 1 drop - 4 times/day - 7 days
2. Prednisolone 1% eye drops - Right eye - 1 drop - 6 times/day - 14 days
"""
FIELDS = ("medicine", "eye", "drops", "times_per_day", "days")
EYES = {"right": "दाईं आँख में", "left": "बाईं आँख में", "both": "दोनों आँखों में"}


class MockOCR:
    """Stands in for the scanner. Returns the typed text it is given."""

    def read(self, document: str) -> str:
        return document


def parse(text: str) -> list[dict]:
    """One item per numbered line. Anything unreadable is left empty for staff to fill."""
    items = []
    for line in text.splitlines():
        numbered = re.match(r"\s*\d+[.)]\s*(.+)", line)
        if not numbered:
            continue
        body = numbered.group(1)

        def number(pattern):
            found = re.search(pattern, body, re.I)
            return int(found.group(1)) if found else None

        eye = re.search(r"\b(right|left|both)\s+eyes?\b", body, re.I)
        items.append({
            "medicine": re.split(r"\s+-\s+", body)[0].strip(),
            "eye": eye.group(1).lower() if eye else None,
            "drops": number(r"\b(\d+)\s*drops?\b"),
            "times_per_day": number(r"\b(\d+)\s*(?:times|x)\s*(?:/|a|per)?\s*day"),
            "days": number(r"\b(\d+)\s*days\b"),
        })
    return items


def problems(items: list[dict]) -> list[str]:
    """Why this scan cannot be approved yet."""
    if not items:
        return ["No medicines found"]
    out = []
    for n, item in enumerate(items, 1):
        if not str(item.get("medicine") or "").strip():
            out.append(f"Medicine {n}: name is missing")
        if item.get("eye") not in EYES:
            out.append(f"Medicine {n}: eye must be right, left or both")
        for field, most in (("drops", 4), ("times_per_day", 24), ("days", 365)):
            value = item.get(field)
            if type(value) is not int or not 1 <= value <= most:
                out.append(f"Medicine {n}: {field.replace('_', ' ')} must be 1 to {most}")
    return out


def add_scan(db, patient_id, document, now, ocr=MockOCR()) -> int:
    text = ocr.read(document)
    return add_items(db, patient_id, text, parse(text), now)


def add_items(db, patient_id, text, items, now) -> int:
    """Always waits for staff, whoever or whatever read it."""
    return db.run("INSERT INTO prescriptions (patient_id,raw_text,items,scanned_at)"
                  " VALUES (?,?,?,?)", patient_id, text,
                  json.dumps(items, ensure_ascii=False), now.isoformat())


def approve(db, scan_id, items, by, now) -> list[str]:
    items = [{f: item.get(f) for f in FIELDS} for item in items]
    found = problems(items)
    if not found:
        db.run("UPDATE prescriptions SET items=?, status='approved', approved_by=?, approved_at=?"
               " WHERE id=? AND status='pending'", json.dumps(items, ensure_ascii=False), by,
               now.isoformat(), scan_id)
    return found


def explain(prescription: dict) -> str:
    items = json.loads(prescription["items"])
    if prescription["status"] != "approved" or problems(items):
        raise ValueError("prescription is not approved")
    lines = [f"आपके पर्चे में {len(items)} दवा लिखी है।" if len(items) == 1
             else f"आपके पर्चे में {len(items)} दवाइयाँ लिखी हैं।"]
    return " ".join(lines + [_line(item) for item in items])


def _line(item: dict) -> str:
    return (f"{item['medicine']}: {EYES[item['eye']]}, {item['drops']} बूँद, "
            f"दिन में {item['times_per_day']} बार, {item['days']} दिन तक।")


def explain_each(prescription: dict) -> list[str]:
    """One sentence per medicine, for a caller who did not follow the whole list."""
    explain(prescription)       # refuses anything staff have not approved
    items = json.loads(prescription["items"])
    order = ["पहली दवा", "दूसरी दवा", "तीसरी दवा", "चौथी दवा"]
    return [f"{order[n] if n < len(order) else 'अगली दवा'}, {_line(item)}" for n, item in enumerate(items)]
