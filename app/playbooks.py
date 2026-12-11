"""Approved wording. Medical sentences may only be spoken through get()."""
from .db import Database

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


def load_defaults(db: Database, today: str):
    for topic, text in DEFAULTS.items():
        db.run("INSERT OR IGNORE INTO playbooks (topic,version,text,approved_by,approved_on)"
               " VALUES (?,1,?,?,?)", topic, text, DEMO, today)


def get(db: Database, topic: str, call_id: str) -> str:
    """Latest approved version, word for word. Logs which version the call used."""
    row = db.one("SELECT * FROM playbooks WHERE topic=? AND approved_by IS NOT NULL"
                 " ORDER BY version DESC LIMIT 1", topic)
    if not row:
        raise NotApproved(topic)
    db.append(call_id, "playbooks", f"{topic} v{row['version']}")
    return row["text"]
