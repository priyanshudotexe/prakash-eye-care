# Prakash Eye Care voice agent (demo)

A Hindi hospital phone agent you can try on your computer, by speaking or typing. All
patients are made up. Speech (Sarvam), understanding (Gemini), the doctor's calendar (Google) and
the prescription scanner (Gemini) can each use the real service. The phone line is always mocked.

**Not for real patients.** The red-flag list and medical wording are placeholders that
no doctor has approved.

## Run

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m app.accounts add yourname --name "Your Name" --role doctor
    .venv/bin/python -m app

The second-last command makes your sign-in and asks for a password. The role is `doctor` or `staff`;
only a doctor can approve medical wording or advise surgery. `python -m app.accounts --help` shows
how to change a password or remove someone.

Open http://localhost:8000 to play the caller, and http://localhost:8000/staff for the
staff page. To start again with fresh data, stop the server and delete `demo.db`; that also deletes
the accounts.

## Speak instead of typing

1. Get an API key from https://dashboard.sarvam.ai
2. Copy `.env.example` to `.env` and put the key after `SARVAM_API_KEY=`.
3. Restart the demo, open the call page in Chrome or Edge, and allow the microphone.

Your voice and the agent's replies are sent to Sarvam and use paid credit. Do not use real
patient details. Never commit `.env` or share the key.

No key yet? `.venv/bin/python -m tests.demo_fake_voice` opens a copy on
http://localhost:8010 where anything you say counts as the next scripted line and replies
are a tone.

## Setting up for a clinic

These go in `.env`. Restart after changing them.

| Setting | What it does |
|---|---|
| `DEMO_DATA=0` and `DB_PATH=clinic.db` | Starts with no made-up patients and no approved wording. Always use a new file: made-up patients already in `demo.db` stay there |
| `GOOGLE_CALENDAR_ID` and `GOOGLE_SERVICE_ACCOUNT_FILE` | Uses the doctor's Google Calendar |
| `SCAN_WITH_GEMINI=1` | Reads photos of prescriptions with your Gemini key. **Sends each photo to Google**, so get the clinic's agreement first |

For the calendar: in Google Cloud, turn on the Calendar API, make a service account and download its
JSON key to a place outside this folder. Then share the doctor's calendar with the service account's
email and allow it to change events. Events titled `OPD` or `Cataract` are working hours; any other busy
event blocks that time. Bookings appear with the patient's name.

Then, on the staff page, the doctor writes and approves each medical sentence. Until that is done, callers
who need one go to a person. Scans that list tablets or a changing dose cannot be approved, so those callers
also go to a person.

**Before any real patient call** you still need: the doctor's own red-flag words (`app/safety.py`), a phone
provider, a check of India's rules on automated calls and patient data, and a trial with a person listening.
Do not put this server on a network without HTTPS.

## Things to try

1. **OPD booking:** new caller, `appointment chahiye`, `nahi`, `subah 11 baje`, a name, `haan`.
2. **Surgery:** रमेश महतो, `motiyabind ka operation karana hai`, `nahi`, `Kanke`, `koi bhi samay`,
   `haan`. Any other patient is sent for a consultation first.
3. **Emergency:** say `achanak dikhai nahi de raha` at any point.
4. **Prescription:** on the staff page, read and approve the sample for सुनीता कुमारी. Then
   call as her: `mera parcha samjhao`, `nahi`, `Ormanjhi`.
5. **Outgoing call:** on the staff page, choose "Make this call and play the patient".

## Tests

    .venv/bin/python -m pytest -q

## More

- [docs/PRD.md](docs/PRD.md): what it should do
- [docs/design.md](docs/design.md): how it works, what is mocked, choices made
