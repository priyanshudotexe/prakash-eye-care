# Design: mocked computer demo

## Approaches considered

- **A. Controlled pipeline + ADK (chosen).** Speech-to-text, our rules, ADK for
  understanding, approved text, text-to-speech. Approved wording is spoken exactly.
- **B. Gemini Live + ADK.** Least work, but the model produces the speech itself, so
  exact wording cannot be guaranteed.
- **C. Controlled pipeline without ADK.** Fewest parts, but drops ADK.

## How a sentence is handled

    caller's words
      -> safety screen (plain code, always first)
      -> understanding (ADK agent; mocked Gemini in the demo)
      -> conversation rules (plain code; decide the next step)
      -> tools (plain code; enforce verification, consent and surgery rules)
      -> reply (fixed templates, approved playbooks, approved prescriptions)

The model returns only a structured intent. It has no tools and its text is never
spoken, so a wrong answer can misroute a call but cannot invent advice.

## What is mocked

| Real service | Demo stand-in | Where to swap |
|---|---|---|
| Google Calendar | `MockGoogleCalendar`, events in SQLite | `app/calendar.py` |
| Gemini | `MockGemini`, keyword rules behind a real ADK agent | `app/understanding.py` |
| Sarvam speech | Typed text; the browser can read replies aloud | the call page |
| OCR | Sample prescription text; the parser is real | `app/prescriptions.py` |
| Phone provider | The call page | `app/server.py` |

Pipecat is not installed yet because there is no live audio to handle.

## Choices made while building

- SQLite instead of Postgres: the demo machine has no Postgres.
- OPD slots are 15 minutes and cataract slots 45 minutes.
- "After surgery" means within 90 days. If we cannot tell, a person takes the call.
- Glaucoma target age is 60. Listed patients are due after 3 months, others after 12.
- Outgoing calls: 10:00-18:00 India time, at most 3 attempts.
- Demo callback promise: 30 minutes.
- Red flags and playbook wording are placeholders, **not approved by a doctor**.
- The staff page has no login, so the server listens only on this computer.

With the real Google Calendar, re-check the slot just before writing: Google does not
offer the all-or-nothing booking the mock gets from the database.
