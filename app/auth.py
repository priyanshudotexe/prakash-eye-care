"""Staff accounts. Passwords and session keys are stored only as hashes."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from .db import Database

ROLES = ("staff", "doctor")
COOKIE, SESSION_HOURS, MIN_PASSWORD = "session", 12, 10
MAX_FAILURES, LOCK_MINUTES = 5, 10
DEMO_USER = {"id": 0, "username": "demo", "name": "Demo staff", "role": "doctor"}


class TooManyTries(Exception):
    pass


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, db: Database, clock):
        self.db, self.clock, self.failures = db, clock, {}

    def add(self, username: str, name: str, role: str, password: str):
        username, name = username.strip().lower(), name.strip()
        if not username or not name or role not in ROLES:
            raise ValueError("Give a username, a name, and the role staff or doctor.")
        if self.db.one("SELECT 1 FROM staff WHERE username=?", username):
            raise ValueError(f"{username} already has an account.")
        self.db.run("INSERT INTO staff (username,name,role,password) VALUES (?,?,?,?)",
                    username, name, role, self._stored(password))

    def set_password(self, username: str, password: str):
        row, stored = self._find(username), self._stored(password)
        self.db.run("UPDATE staff SET password=? WHERE id=?", stored, row["id"])
        self.db.run("DELETE FROM sessions WHERE staff_id=?", row["id"])

    def remove(self, username: str):
        row = self._find(username)
        self.db.run("DELETE FROM sessions WHERE staff_id=?", row["id"])
        self.db.run("DELETE FROM staff WHERE id=?", row["id"])

    def sign_in(self, username: str, password: str) -> str | None:
        """Returns a session key for the cookie, or None if the details are wrong."""
        username, now = username.strip().lower(), self.clock()
        since = now - timedelta(minutes=LOCK_MINUTES)
        self.failures = {u: [t for t in times if t > since] for u, times in self.failures.items()
                         if times[-1] > since}
        if len(self.failures.get(username, [])) >= MAX_FAILURES:
            raise TooManyTries
        row = self.db.one("SELECT * FROM staff WHERE username=?", username)
        # An unknown name takes as long as a wrong password, so names cannot be guessed.
        salt, _, wanted = (row["password"] if row else "00" * 16 + ":").partition(":")
        right = hmac.compare_digest(_hash(password, bytes.fromhex(salt)).hex(), wanted)
        if not row or not right:
            self.failures.setdefault(username, []).append(now)
            return None
        self.failures.pop(username, None)
        self.db.run("DELETE FROM sessions WHERE expires<?", now.isoformat())
        token = secrets.token_urlsafe(32)
        self.db.run("INSERT INTO sessions VALUES (?,?,?)", _key(token), row["id"],
                    (now + timedelta(hours=SESSION_HOURS)).isoformat())
        return token

    def who(self, token: str | None) -> dict | None:
        return token and self.db.one(
            "SELECT s.id, s.username, s.name, s.role FROM sessions x JOIN staff s ON s.id=x.staff_id"
            " WHERE x.key=? AND x.expires>=?", _key(token), self.clock().isoformat()) or None

    def sign_out(self, token: str | None):
        if token:
            self.db.run("DELETE FROM sessions WHERE key=?", _key(token))

    def _find(self, username):
        row = self.db.one("SELECT * FROM staff WHERE username=?", username.strip().lower())
        if not row:
            raise ValueError(f"There is no account called {username}.")
        return row

    @staticmethod
    def _stored(password):
        if len(password) < MIN_PASSWORD:
            raise ValueError(f"The password needs at least {MIN_PASSWORD} characters.")
        salt = secrets.token_bytes(16)
        return f"{salt.hex()}:{_hash(password, salt).hex()}"
