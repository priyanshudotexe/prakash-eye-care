"""Approved wording. Medical sentences may only be spoken through get()."""
from .db import Database
from .records import NotFound, Refused

DEMO = "DEMO - not a doctor"

# Placeholder text. The doctor must write and approve the real wording.
DEFAULTS = {
    "red_flag_handover": "इसके लिए अभी अस्पताल के व्यक्ति से बात करना ज़रूरी है।",
    "post_surgery_handover": "ऑपरेशन के बाद की तकलीफ़ के लिए अस्पताल के व्यक्ति से बात करना ज़रूरी है।",
    "consultation_nudge": "इसके लिए डॉक्टर को दिखाना ठीक रहेगा।",
    "surgery_needs_consultation": "ऑपरेशन की तारीख़ से पहले डॉक्टर से जाँच कराना ज़रूरी है।",
    "post_cataract_follow_up": "जाँच के लिए अपना पर्चा और दवाइयाँ साथ लाइए।",
}


class NotApproved(Exception):
    pass


def load_defaults(db: Database, today: str, approved=True):
    """approved=False leaves callers with a person until the doctor has approved something."""
    for topic, text in DEFAULTS.items():
        db.run("INSERT OR IGNORE INTO playbooks (topic,version,text,approved_by,approved_on)"
               " VALUES (?,1,?,?,?)", topic, text, DEMO if approved else None, today if approved else None)


def _waiting(db, topic) -> dict | None:
    """The newest version, if nobody has approved it yet."""
    if topic not in DEFAULTS:
        raise NotFound("There is no such wording.")
    row = db.one("SELECT * FROM playbooks WHERE topic=? ORDER BY version DESC LIMIT 1", topic)
    return row if row and not row["approved_by"] else None


def draft(db: Database, topic: str, text: str, by: str):
    """Writes a new version, or replaces the one still waiting. Nothing changes for callers yet."""
    text, waiting = " ".join(text.split()), _waiting(db, topic)
    if not 1 <= len(text) <= 500:
        raise Refused("The wording must be 1 to 500 characters.")
    if waiting:
        db.run("UPDATE playbooks SET text=?, written_by=? WHERE id=?", text, by, waiting["id"])
    else:
        db.run("INSERT INTO playbooks (topic,version,text,written_by)"
               " SELECT ?, COALESCE(MAX(version),0)+1, ?, ? FROM playbooks WHERE topic=?", topic, text, by, topic)


def approve(db: Database, topic: str, text: str, by: str, today: str):
    """text is what the doctor saw, so wording changed in the meantime cannot slip through."""
    waiting = _waiting(db, topic)
    if not waiting or waiting["text"] != text:
        raise Refused("This wording has changed. Read the new version before approving it.")
    db.run("UPDATE playbooks SET approved_by=?, approved_on=? WHERE id=?", by, today, waiting["id"])


def discard(db: Database, topic: str):
    waiting = _waiting(db, topic)
    if waiting:
        db.run("DELETE FROM playbooks WHERE id=?", waiting["id"])


def get(db: Database, topic: str, call_id: str) -> str:
    """Latest approved version, word for word. Logs which version the call used."""
    row = db.one("SELECT * FROM playbooks WHERE topic=? AND approved_by IS NOT NULL"
                 " ORDER BY version DESC LIMIT 1", topic)
    if not row:
        raise NotApproved(topic)
    db.append(call_id, "playbooks", f"{topic} v{row['version']}")
    return row["text"]
