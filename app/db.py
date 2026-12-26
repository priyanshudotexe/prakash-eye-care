"""SQLite storage. Times are ISO strings in India time, so they sort correctly."""
import json
import sqlite3
from contextlib import contextmanager

# event_id is text because Google's event ids are.
APPOINTMENTS = """
CREATE TABLE IF NOT EXISTS appointments (
  id INTEGER PRIMARY KEY, patient_id INTEGER REFERENCES patients(id),
  name TEXT NOT NULL, phone TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('OPD','Cataract')),
  start TEXT NOT NULL, event_id TEXT NOT NULL,
  booked_by TEXT NOT NULL DEFAULT 'agent', status TEXT NOT NULL DEFAULT 'booked',
  created_at TEXT NOT NULL, cancelled_by TEXT
);
"""
SCHEMA = APPOINTMENTS + """
CREATE TABLE IF NOT EXISTS patients (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL,
  village TEXT NOT NULL, village_hi TEXT NOT NULL, birth_year INTEGER NOT NULL,
  consent INTEGER NOT NULL DEFAULT 0, consent_date TEXT,
  do_not_call INTEGER NOT NULL DEFAULT 0,
  glaucoma_listed INTEGER NOT NULL DEFAULT 0, last_glaucoma_check TEXT,
  surgery_advised INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS visits (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id),
  date TEXT NOT NULL, type TEXT NOT NULL CHECK (type IN ('OPD','surgery')), procedure TEXT
);
CREATE TABLE IF NOT EXISTS follow_ups (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id),
  due_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'due' CHECK (status IN ('due','booked','done'))
);
CREATE TABLE IF NOT EXISTS calendar_events (
  id INTEGER PRIMARY KEY, summary TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('block','booking','away'))
);
CREATE TABLE IF NOT EXISTS prescriptions (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id),
  raw_text TEXT NOT NULL, items TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
  scanned_at TEXT NOT NULL, approved_by TEXT, approved_at TEXT
);
CREATE TABLE IF NOT EXISTS playbooks (
  id INTEGER PRIMARY KEY, topic TEXT NOT NULL, version INTEGER NOT NULL, text TEXT NOT NULL,
  approved_by TEXT, approved_on TEXT, written_by TEXT, UNIQUE (topic, version)
);
CREATE TABLE IF NOT EXISTS call_log (
  id TEXT PRIMARY KEY, direction TEXT NOT NULL, phone TEXT NOT NULL, patient_id INTEGER,
  started_at TEXT NOT NULL, intent TEXT, outcome TEXT NOT NULL DEFAULT 'in_progress',
  tools TEXT NOT NULL DEFAULT '[]', playbooks TEXT NOT NULL DEFAULT '[]',
  transcript TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS handovers (
  id INTEGER PRIMARY KEY, call_id TEXT, phone TEXT NOT NULL, reason TEXT NOT NULL,
  summary TEXT NOT NULL, urgency TEXT NOT NULL, live INTEGER NOT NULL,
  resolved INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbound_calls (
  id INTEGER PRIMARY KEY, patient_id INTEGER NOT NULL REFERENCES patients(id),
  reason TEXT NOT NULL CHECK (reason IN ('follow_up','glaucoma')),
  dedupe_key TEXT NOT NULL UNIQUE, status TEXT NOT NULL DEFAULT 'queued',
  attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS staff (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('staff','doctor')), password TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  key TEXT PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id), expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Database:
    def __init__(self, path=":memory:"):
        # Autocommit; anything needing several steps uses transaction().
        self.conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        self._upgrade()
        for key in ("agent_on", "operator_free", "any_hour"):
            self.run("INSERT OR IGNORE INTO settings VALUES (?, ?)", key,
                     "0" if key == "any_hour" else "1")

    def _upgrade(self):
        """Files from the first version tied each booking to a demo calendar row."""
        if not any(c["name"] == "written_by" for c in self.all("PRAGMA table_info(playbooks)")):
            self.run("ALTER TABLE playbooks ADD COLUMN written_by TEXT")
        if any(c["name"] == "cancelled_by" for c in self.all("PRAGMA table_info(appointments)")):
            return
        old = "id,patient_id,name,phone,type,start,event_id,booked_by,status,created_at"
        with self.transaction():
            self.run("ALTER TABLE appointments RENAME TO appointments_v1")
            self.run(APPOINTMENTS)
            self.run(f"INSERT INTO appointments ({old}) SELECT {old} FROM appointments_v1")
            self.run("DROP TABLE appointments_v1")

    def run(self, sql, *args) -> int:
        return self.conn.execute(sql, args).lastrowid

    def all(self, sql, *args) -> list[dict]:
        return [dict(r) for r in self.conn.execute(sql, args)]

    def one(self, sql, *args) -> dict | None:
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    @contextmanager
    def transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    def flag(self, key) -> bool:
        return self.one("SELECT value FROM settings WHERE key=?", key)["value"] == "1"

    def set_flag(self, key, on: bool):
        self.run("UPDATE settings SET value=? WHERE key=?", "1" if on else "0", key)

    def append(self, call_id, column, item):
        assert column in ("tools", "playbooks", "transcript")
        items = json.loads(self.one(f"SELECT {column} v FROM call_log WHERE id=?", call_id)["v"])
        items.append(item)
        self.run(f"UPDATE call_log SET {column}=? WHERE id=?",
                 json.dumps(items, ensure_ascii=False), call_id)
