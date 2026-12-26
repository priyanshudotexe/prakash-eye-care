"""Web server for staff and the call page. It must only listen on this computer: there is no HTTPS."""
import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile, WebSocket
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, google_calendar, playbooks, prescriptions, results, scanner, scheduler, voice
from .calendar import MockGoogleCalendar
from .google_calendar import CalendarDown
from .config import POST_SURGERY_DAYS, now_ist
from .conversation import Call
from .db import Database
from .records import NotFound, Records, Refused
from .seed import seed
from .tools import Tools
from .understanding import Understander, gemini_ready

STATIC = Path(__file__).parent / "static"


class Login(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


class NewCall(BaseModel):
    phone: str = Field(pattern=r"^\d{4,15}$")


class Say(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class Switch(BaseModel):
    on: bool


class Scan(BaseModel):
    patient_id: int
    document: str = Field(min_length=1, max_length=5000)


class Item(BaseModel):
    medicine: str
    eye: str | None = None
    drops: int | None = None
    times_per_day: int | None = None
    days: int | None = None


class Patient(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    phone: str = Field(pattern=r"^[0-9]{10}$")
    village: str = Field(min_length=1, max_length=100, pattern=r"\S")
    village_hi: str = Field(min_length=1, max_length=100, pattern=r"\S")
    birth_year: int
    consent: bool = False
    do_not_call: bool = False
    glaucoma_listed: bool = False
    last_glaucoma_check: date | None = None


class Visit(BaseModel):
    date: date
    type: Literal["OPD", "surgery"]
    procedure: str | None = Field(None, max_length=200)
    glaucoma: bool = False


class NextCheck(BaseModel):
    due_date: date | None


class Wording(BaseModel):
    text: str = Field(max_length=1000)


class Approval(BaseModel):
    items: list[Item]


def create_app(db_path=None, clock=now_ist, speech=None, silence_secs=voice.SILENCE_SECS,
               login=True) -> FastAPI:
    """speech replaces Sarvam in tests. login=False is only for tests with made-up patients."""
    db = Database(db_path or os.environ.get("DB_PATH", "demo.db"))
    demo = os.environ.get("DEMO_DATA", "").strip() != "0"
    fresh = not db.one("SELECT 1 FROM patients")
    seed(db, clock(), demo)
    if fresh and demo:
        db.set_flag("any_hour", True)   # so the demo works in the evening
    db.run("UPDATE outbound_calls SET status='retry' WHERE status='calling'")
    db.run("UPDATE call_log SET outcome='dropped' WHERE outcome='in_progress'")
    google = google_calendar.from_settings(clock)
    tools, understand = Tools(db, google or MockGoogleCalendar(db), clock), Understander()
    accounts, records = auth.Accounts(db, clock), Records(tools)
    calls: dict[str, Call] = {}
    locks: dict[str, asyncio.Lock] = {}

    async def every_hour():
        while True:
            scheduler.run_due_jobs(db, clock())
            await asyncio.sleep(3600)

    @asynccontextmanager
    async def lifespan(_):
        tasks = [asyncio.create_task(every_hour())]
        if google:      # reads ahead, so that callers do not wait for Google
            tasks.append(asyncio.create_task(google.keep_fresh()))
        yield
        for task in tasks:
            task.cancel()

    app = FastAPI(title="Prakash Eye Care", lifespan=lifespan)

    @app.exception_handler(Refused)
    async def refused(_, error):
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(CalendarDown)
    async def calendar_down(_, error):
        return JSONResponse({"detail": "Google Calendar cannot be reached. Nothing was changed."}, 502)

    @app.exception_handler(NotFound)
    async def missing(_, error):
        return JSONResponse({"detail": str(error)}, 404)

    def doctor_only(request: Request):
        if request.state.user["role"] != "doctor":
            raise HTTPException(403, "Only a doctor can do this.")

    def signed_in(connection):
        return accounts.who(connection.cookies.get(auth.COOKIE)) if login else auth.DEMO_USER

    def same_site(connection):
        origin = connection.headers.get("origin")
        return origin is None or origin.split("//")[-1] == connection.headers.get("host")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if request.method not in ("GET", "HEAD") and not same_site(request):
            return JSONResponse({"detail": "This request came from another website."}, 403)
        request.state.user = signed_in(request)
        if not request.state.user and path not in ("/login", "/api/login") and not path.startswith("/static/"):
            if path.startswith("/api/"):
                return JSONResponse({"detail": "Please sign in."}, 401)
            return RedirectResponse("/login", 303)
        response = await call_next(request)
        if not path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # Stops other websites from reaching this server through the browser.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    def begin(phone, outbound=None):
        call = Call(tools, understand, phone, outbound)
        calls[call.id], locks[call.id] = call, asyncio.Lock()
        return view(call, call.start())

    def view(call, reply):
        if call.ended:
            calls.pop(call.id, None)
            locks.pop(call.id, None)
        return snapshot(call, reply)

    def snapshot(call, reply):
        row = db.one("SELECT * FROM call_log WHERE id=?", call.id)
        return {"id": call.id, "phone": call.phone, "reply": reply, "ended": call.ended, "outcome": row["outcome"],
                "tools": json.loads(row["tools"]), "playbooks": json.loads(row["playbooks"])}

    def find(call_id):
        if call_id not in calls:
            raise HTTPException(404, "This call has ended.")
        return calls[call_id]

    # ---- signing in

    @app.get("/login")
    async def login_page():
        return FileResponse(STATIC / "login.html")

    @app.get("/api/login")
    async def any_accounts():
        return {"accounts": bool(db.one("SELECT 1 FROM staff"))}

    @app.post("/api/login")
    async def sign_in(body: Login, request: Request):
        try:
            token = accounts.sign_in(body.username, body.password)
        except auth.TooManyTries:
            raise HTTPException(429, f"Too many wrong tries. Wait {auth.LOCK_MINUTES} minutes.")
        if not token:
            raise HTTPException(401, "The username or password is wrong.")
        response = JSONResponse({"ok": True})
        response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_HOURS * 3600, httponly=True,
                            samesite="strict", secure=request.url.scheme == "https")
        return response

    @app.post("/api/logout")
    async def sign_out(request: Request):
        accounts.sign_out(request.cookies.get(auth.COOKIE))
        response = JSONResponse({"ok": True})
        response.delete_cookie(auth.COOKIE)
        return response

    @app.get("/api/me")
    async def me(request: Request):
        return {k: request.state.user[k] for k in ("name", "role")} | {"demo": demo}

    # ---- calls

    @app.post("/api/calls")
    async def new_call(body: NewCall):
        return begin(body.phone)

    @app.post("/api/calls/{call_id}/say")
    async def say(call_id: str, body: Say):
        call = find(call_id)
        async with locks[call_id]:
            return view(call, await call.hear(body.text))

    @app.post("/api/calls/{call_id}/hangup")
    async def hang_up(call_id: str):
        call = find(call_id)
        call.hang_up()
        return view(call, "")

    @app.post("/api/outbound/{outbound_id}/dial")
    async def dial(outbound_id: int):
        row, why = scheduler.claim(db, outbound_id, clock())
        if not row:
            raise HTTPException(409, why)
        return begin(row["phone"], row)

    @app.get("/api/voice")
    async def voice_status():
        return {"available": bool(speech) or voice.available(), "gemini": gemini_ready()}

    @app.websocket("/api/voice")
    async def voice_call(ws: WebSocket, phone: str = "", outbound: int | None = None):
        if ws.headers.get("origin", "").split("//")[-1] != ws.headers.get("host"):
            return await ws.close(1008)
        if not signed_in(ws):
            return await ws.close(1008)
        await ws.accept()
        row, why = None, ""
        if not (speech or voice.available()):
            why = "Voice needs a Sarvam key. See the README."
        elif outbound is not None:
            row, why = scheduler.claim(db, outbound, clock())
        elif not re.fullmatch(r"\d{4,15}", phone):
            why = "Choose who is calling."
        if why:
            await ws.send_json({"type": "error", "message": why})
            return await ws.close()
        call = Call(tools, understand, row["phone"] if row else phone, row)
        villages = [r["village_hi"] for r in db.all("SELECT DISTINCT village_hi FROM patients LIMIT 50")]
        await voice.run(ws, call, snapshot, speech or voice.sarvam, silence_secs, villages)

    # ---- staff

    @app.get("/api/demo-patients")
    async def demo_patients():
        since = (clock().date() - timedelta(days=POST_SURGERY_DAYS)).isoformat()
        return db.all("SELECT id,name,phone,village,birth_year,surgery_advised,glaucoma_listed,"
                      " EXISTS (SELECT 1 FROM visits v WHERE v.patient_id=patients.id AND"
                      " v.type='surgery' AND v.date>=?) recent_surgery FROM patients ORDER BY id", since)

    @app.get("/api/staff")
    async def staff():
        now = clock().isoformat()
        scans = db.all("SELECT r.*, p.name FROM prescriptions r JOIN patients p ON p.id=r.patient_id"
                       " ORDER BY r.id DESC LIMIT 20")
        for s in scans:
            s["items"] = json.loads(s["items"])
        log = db.all("SELECT * FROM call_log ORDER BY started_at DESC, rowid DESC LIMIT 20")
        for c in log:
            for column in ("tools", "playbooks", "transcript"):
                c[column] = json.loads(c[column])
        return {
            "switches": {k: db.flag(k) for k in ("agent_on", "operator_free", "any_hour")},
            "handovers": db.all("SELECT * FROM handovers WHERE resolved=0"
                                " ORDER BY urgency='urgent' DESC, id DESC"),
            "appointments": db.all("SELECT * FROM appointments WHERE start>=? AND"
                                   " status='booked' ORDER BY start", now),
            "outbound": db.all("SELECT o.*, p.name, p.phone FROM outbound_calls o JOIN patients p"
                               " ON p.id=o.patient_id ORDER BY o.id"),
            "prescriptions": scans, "calls": log, "sample": prescriptions.SAMPLE,
            "patients": await demo_patients(),
            "playbooks": db.all("SELECT * FROM playbooks ORDER BY topic, version DESC"), "demo": demo,
            "calendar": "demo" if not google else google.problem or "google", "scanner": scanner.ready(),
        }

    @app.get("/api/results")
    async def measures(days: int | None = Query(None, ge=1, le=3650)):
        return results.measure(db, clock() - timedelta(days=days) if days else None)

    @app.post("/api/switches/{key}")
    async def switch(key: Literal["agent_on", "operator_free", "any_hour"], body: Switch):
        db.set_flag(key, body.on)
        return {"ok": True}

    @app.post("/api/wording/{topic}")
    async def draft(topic: str, body: Wording, request: Request):
        playbooks.draft(db, topic, body.text, request.state.user["name"])
        return {"ok": True}

    @app.post("/api/wording/{topic}/approve")
    async def approve_wording(topic: str, body: Wording, request: Request):
        doctor_only(request)
        playbooks.approve(db, topic, body.text, request.state.user["name"], clock().date().isoformat())
        return {"ok": True}

    @app.post("/api/wording/{topic}/discard")
    async def discard_wording(topic: str):
        playbooks.discard(db, topic)
        return {"ok": True}

    @app.post("/api/handovers/{handover_id}/resolve")
    async def resolve(handover_id: int):
        db.run("UPDATE handovers SET resolved=1 WHERE id=?", handover_id)
        return {"ok": True}

    @app.post("/api/jobs/run")
    async def run_jobs():
        return {"follow_ups": scheduler.queue_missed_follow_ups(db, clock()),
                "glaucoma": scheduler.queue_glaucoma_checks(db, clock())}

    @app.post("/api/patients/{patient_id}/advise-surgery")
    async def advise(patient_id: int, body: Switch, request: Request):
        doctor_only(request)
        db.run("UPDATE patients SET surgery_advised=? WHERE id=?", int(body.on), patient_id)
        return {"ok": True}

    @app.get("/api/patients")
    async def patients(search: str = ""):
        return records.list(search)

    @app.get("/api/patients/{patient_id}")
    async def patient(patient_id: int):
        return records.get(patient_id)

    def values(body: Patient) -> dict:
        found = {k: v.strip() if isinstance(v, str) else v for k, v in body.model_dump(mode="json").items()}
        return {k: int(v) if isinstance(v, bool) else v for k, v in found.items()}

    @app.post("/api/patients")
    async def add_patient(body: Patient):
        return {"id": records.save(values(body))}

    @app.post("/api/patients/{patient_id}")
    async def change_patient(patient_id: int, body: Patient):
        return {"id": records.save(values(body), patient_id)}

    @app.post("/api/patients/{patient_id}/visits")
    async def add_visit(patient_id: int, body: Visit):
        records.add_visit(patient_id, body.date, body.type, body.procedure, body.glaucoma)
        return {"ok": True}

    @app.post("/api/patients/{patient_id}/visits/{visit_id}/remove")
    async def remove_visit(patient_id: int, visit_id: int):
        records.remove_visit(patient_id, visit_id)
        return {"ok": True}

    @app.post("/api/patients/{patient_id}/next-check")
    async def next_check(patient_id: int, body: NextCheck):
        records.set_next_check(patient_id, body.due_date)
        return {"ok": True}

    @app.post("/api/appointments/{appointment_id}/cancel")
    async def cancel(appointment_id: int, request: Request):
        records.cancel(appointment_id, request.state.user["name"])
        return {"ok": True}

    @app.post("/api/prescriptions")
    async def scan(body: Scan):
        if not db.one("SELECT 1 FROM patients WHERE id=?", body.patient_id):
            raise HTTPException(404, "No such patient.")
        return {"id": prescriptions.add_scan(db, body.patient_id, body.document, clock())}

    @app.post("/api/prescriptions/photo")
    async def scan_photo(patient_id: int = Form(), photo: UploadFile = File()):
        """The photo is read once and not kept."""
        if not scanner.ready():
            raise HTTPException(409, "Reading photos is switched off. The README explains how to turn it on.")
        if not db.one("SELECT 1 FROM patients WHERE id=?", patient_id):
            raise HTTPException(404, "No such patient.")
        text, items = await scanner.read(await photo.read(scanner.MAX_BYTES + 1))
        return {"id": prescriptions.add_items(db, patient_id, text, items, clock())}

    @app.post("/api/prescriptions/{scan_id}/approve")
    async def approve(scan_id: int, body: Approval, request: Request):
        found = prescriptions.approve(db, scan_id, [i.model_dump() for i in body.items],
                                      request.state.user["name"], clock())
        if found:
            raise HTTPException(422, ". ".join(found))
        return {"ok": True}

    @app.post("/api/prescriptions/{scan_id}/reject")
    async def reject(scan_id: int):
        db.run("UPDATE prescriptions SET status='rejected' WHERE id=?", scan_id)
        return {"ok": True}

    # ---- pages

    @app.get("/")
    async def call_page():
        return FileResponse(STATIC / "call.html")

    @app.get("/staff")
    async def staff_page():
        return FileResponse(STATIC / "staff.html")

    @app.get("/patients")
    async def patients_page():
        return FileResponse(STATIC / "patients.html")

    @app.get("/results")
    async def results_page():
        return FileResponse(STATIC / "results.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
