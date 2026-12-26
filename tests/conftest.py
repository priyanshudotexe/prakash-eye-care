from datetime import datetime, timedelta

import pytest

from app.calendar import MockGoogleCalendar
from app.config import IST
from app.db import Database
from app.seed import seed
from app.tools import Tools

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=IST)  # a Monday


@pytest.fixture(autouse=True)
def no_real_services(monkeypatch):
    for name in ("GEMINI_API_KEY", "AGENT_MODEL", "SCAN_WITH_GEMINI", "SCAN_MODEL", "DEMO_DATA",
                 "GOOGLE_CALENDAR_ID", "GOOGLE_SERVICE_ACCOUNT_FILE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def db():
    database = Database()
    seed(database, NOW)
    return database


@pytest.fixture
def tools(db):
    return Tools(db, MockGoogleCalendar(db), lambda: NOW)
