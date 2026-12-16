# Prakash Eye Care voice agent (demo)

A Hindi hospital phone agent you can try on your computer. Every outside service is
mocked and all patients are made up.

**Not for real patients.** The red-flag list and medical wording are placeholders that
no doctor has approved. The staff page has no login.

## Run

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m app

Open http://localhost:8000 to play the caller, and http://localhost:8000/staff for the
staff page. To start again with fresh data, stop the server and delete `demo.db`.

## Things to try

1. **OPD booking:** new caller, `nahi`, `appointment chahiye`, `pehla`, a name, `haan`.
2. **Surgery:** रमेश महतो, `nahi`, `motiyabind ka operation karana hai`, `Kanke`, `pehla`,
   `haan`. Any other patient is sent for a consultation first.
3. **Emergency:** say `achanak dikhai nahi de raha` at any point.
4. **Prescription:** on the staff page, read and approve the sample for सुनीता कुमारी. Then
   call as her: `nahi`, `mera parcha samjhao`, `Ormanjhi`.
5. **Outgoing call:** on the staff page, choose "Make this call and play the patient".

## Tests

    .venv/bin/python -m pytest -q

## More

- [docs/PRD.md](docs/PRD.md): what it should do
- [docs/design.md](docs/design.md): how it works, what is mocked, choices made
