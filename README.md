# Prakash Eye Care voice agent (demo)

A Hindi hospital phone agent you can try on your computer, by speaking or typing. All
patients are made up. Only speech can use a real outside service (Sarvam); the calendar,
language model, scanner and phone line are mocked.

**Not for real patients.** The red-flag list and medical wording are placeholders that
no doctor has approved. The staff page has no login.

## Run

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m app

Open http://localhost:8000 to play the caller, and http://localhost:8000/staff for the
staff page. To start again with fresh data, stop the server and delete `demo.db`.

## Speak instead of typing

1. Get an API key from https://dashboard.sarvam.ai
2. Copy `.env.example` to `.env` and put the key after `SARVAM_API_KEY=`.
3. Restart the demo, open the call page in Chrome or Edge, and allow the microphone.

Your voice and the agent's replies are sent to Sarvam and use paid credit. Do not use real
patient details. Never commit `.env` or share the key.

No key yet? `.venv/bin/python -m tests.demo_fake_voice` opens a copy on
http://localhost:8010 where anything you say counts as the next scripted line and replies
are a tone.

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
