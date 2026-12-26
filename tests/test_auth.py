from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import accounts as cli
from app.auth import Accounts
from app.db import Database
from app.server import create_app
from tests.conftest import NOW

PASSWORD = "test-only-password"


@pytest.fixture
def path(tmp_path):
    path = str(tmp_path / "test.db")
    accounts = Accounts(Database(path), lambda: NOW)
    accounts.add("Asha", "Asha Devi", "staff", PASSWORD)
    accounts.add("doc", "Dr Test", "doctor", PASSWORD)
    return path


@pytest.fixture
def client(path):
    with TestClient(create_app(path, lambda: NOW), base_url="http://localhost") as c:
        yield c


def sign_in(client, username="asha", password=PASSWORD):
    return client.post("/api/login", json={"username": username, "password": password})


def test_nothing_is_open_without_signing_in(client):
    for page in ("/", "/staff", "/docs"):
        assert client.get(page, follow_redirects=False).headers["location"] == "/login"
    for path in ("staff", "demo-patients", "voice", "me"):
        assert client.get(f"/api/{path}").status_code == 401
    assert client.post("/api/calls", json={"phone": "9000000001"}).status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("ws://localhost/api/voice?phone=9000000001",
                                      headers={"origin": "http://localhost"}):
            pass


def test_sign_in_and_out(client):
    assert sign_in(client, password="wrong").status_code == 401
    assert sign_in(client, "nobody").status_code == 401
    answer = sign_in(client, " ASHA ")
    assert "HttpOnly" in answer.headers["set-cookie"] and "samesite=strict" in answer.headers["set-cookie"].lower()
    assert client.get("/api/me").json() == {"name": "Asha Devi", "role": "staff", "demo": True}
    old = client.cookies["session"]
    client.post("/api/logout")
    client.cookies.set("session", old)
    assert client.get("/api/me").status_code == 401


def test_approval_records_who_made_it(client):
    sign_in(client)
    sample = client.get("/api/staff").json()["sample"]
    scan = client.post("/api/prescriptions", json={"patient_id": 3, "document": sample}).json()["id"]
    items = client.get("/api/staff").json()["prescriptions"][0]["items"]
    client.post(f"/api/prescriptions/{scan}/approve", json={"items": items})
    assert client.get("/api/staff").json()["prescriptions"][0]["approved_by"] == "Asha Devi"


def test_guessing_is_slowed_down(client):
    for _ in range(5):
        assert sign_in(client, password="wrong").status_code == 401
    assert sign_in(client).status_code == 429
    assert sign_in(client, "doc").status_code == 200


def test_other_websites_cannot_post(client):
    sign_in(client)
    for origin, status in (("http://evil.example", 403), ("http://localhost:3000", 403), ("http://localhost", 200)):
        assert client.post("/api/jobs/run", headers={"origin": origin}).status_code == status


def test_sessions_end(path):
    now = [NOW]
    accounts = Accounts(Database(path), lambda: now[0])
    token = accounts.sign_in("asha", PASSWORD)
    now[0] += timedelta(hours=13)
    assert accounts.who(token) is None
    token = accounts.sign_in("asha", PASSWORD)
    accounts.set_password("asha", PASSWORD + "2")
    assert accounts.who(token) is None and accounts.sign_in("asha", PASSWORD) is None


def test_account_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "new.db"))
    cli.main(["add", "ravi", "--name", "Ravi", "--role", "staff"], lambda: PASSWORD)
    with pytest.raises(SystemExit, match="already"):
        cli.main(["add", "Ravi", "--name", "Ravi", "--role", "staff"], lambda: PASSWORD)
    with pytest.raises(SystemExit, match="at least 10"):
        cli.main(["password", "ravi"], lambda: "short")
    cli.main(["list"])
    assert "ravi: Ravi, staff" in capsys.readouterr().out
    cli.main(["remove", "ravi"])
    with pytest.raises(SystemExit, match="no account"):
        cli.main(["remove", "ravi"])
