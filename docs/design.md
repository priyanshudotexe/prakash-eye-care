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
      -> understanding (ADK agent with Gemini, or keyword rules without a key)
      -> conversation rules (plain code; decide the next step)
      -> tools (plain code; enforce verification, consent and surgery rules)
      -> reply (fixed templates, approved playbooks, approved prescriptions)

The model returns only a structured intent. It has no tools and its text is never
spoken, so a wrong answer can misroute a call but cannot invent advice.

## Gemini

- Gemini only labels what the caller means. It never writes anything the caller hears.
- Emergency words are caught by plain code first. Gemini can add a symptom, never remove one.
- Names, villages and birth years are matched by code and are not sent to Google.
- Gemini 3.1 and 3.5 Flash-Lite are asked at the same time and the first good reply is used,
  because either one sometimes takes over 5 seconds.
- If neither answers within 4 seconds, the keyword rules answer instead.
- If Gemini and the rules disagree on yes or no, the agent asks again.
- A bare "yes" or "no" skips Gemini. The free plan allows 15 requests a minute.
- `python -m tests.check_gemini` tries real sentences. It needs a key and uses a little quota.

## Calls for someone else

- "Meri maa ke liye" makes the agent ask about the patient's eye, name and village, not the caller's.
- If the number belongs to a patient, the verified caller is asked whether the call is about them.
  If not, nothing from that record is used: surgery approval belongs to one patient only.
- After every booking the caller is told a visit can take up to 3 hours (`VISIT_HOURS`).

## Medicines that were not understood

After reading the prescription the agent asks if it was clear. If not, it reads one medicine at a
time, twice if needed, and then hands over. It only repeats what staff approved.

## What is mocked

| Real service | Demo stand-in | Where to swap |
|---|---|---|
| Google Calendar, until it is set up | `MockGoogleCalendar`, events in SQLite | `app/google_calendar.py` |
| Gemini, until a key is added | `MockGemini`, keyword rules behind a real ADK agent | `app/understanding.py` |
| Sarvam speech | Real when a key is set, otherwise typed text | `app/voice.py` |
| Scanner, unless `SCAN_WITH_GEMINI=1` | Typed prescription text; the parser is real | `app/scanner.py` |
| Phone provider | The call page | `app/server.py` |

## Speech

    microphone -> WebSocket -> voice detection (on this computer) -> Sarvam Saaras v4
      -> the same Call rules as typing -> Sarvam Bulbul v4 (streamed) -> speaker

- Local village names are given to Sarvam as hints; without them ओरमांझी was misheard.
- A 0.9 second pause ends a sentence, because elderly callers speak slowly.
- The agent stops talking after about half a second of clear, near speech. Coughs, knocks and distant
  voices are ignored. If it stops and no words follow, it repeats itself once and then only words stop it.
- A short "yes" while the agent is talking is ignored, because speech recognition hears coughs as "yes".
- 9 seconds of silence repeats the last question; the second time, a person takes over.
- If speech fails, words may have been lost, so the call goes to a person.
- Replies are sent to Sarvam word for word. How it pronounces medicine names, doses and
  dates must be checked by ear before real use.

## Choices made while building

- SQLite instead of Postgres: the demo machine has no Postgres.
- OPD slots are 15 minutes and cataract slots 45 minutes.
- "After surgery" means within 90 days. If we cannot tell, a person takes the call.
- Glaucoma target age is 60. Listed patients are due after 3 months, others after 12.
- Outgoing calls: 10:00-18:00 India time, at most 3 attempts.
- Demo callback promise: 30 minutes.
- Trouble seeing far or near things, if not sudden, leads to a consultation, not an
  emergency transfer. The doctor must confirm this.
- Red flags and playbook wording are placeholders, **not approved by a doctor**.
- Every page needs a login. There is no HTTPS, so the server still listens only on this computer.

With the real Google Calendar the slot is checked again just before writing, but Google does not offer the
all-or-nothing booking the mock gets from the database. An event added in that moment can still clash.
See [the clinic v2 design](superpowers/specs/2026-12-26-clinic-v2-design.md) for login, records and results.
