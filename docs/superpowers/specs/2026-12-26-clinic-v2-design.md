# Design: from demo to something a clinic can set up

**Why.** The mocked demo covers every use case in PRD v2. A clinic still cannot use it: there
is no login, no way to enter patients, and no way for the doctor to approve wording.

**Not in scope.** A phone provider, shadow mode, and the doctor's own content. The system must
not take real patient calls until the doctor has approved the red-flag list and wording.

## Approaches

- **A. Extend the present app (chosen).** Same FastAPI server, SQLite and plain pages. Least new to run.
- **B. Separate admin app.** Cleaner split, but two programs sharing one database.
- **C. Hosted database and login service.** Needed for several sites, too much for one computer.

## The five parts

1. **Staff login.** Named accounts with the role `staff` or `doctor`, made from the command line, so
   there is never a default password. Every page needs a login, because the call page lists patients.
   Approvals record the signed-in person.
2. **Patient records.** Add and edit patients, consent, visits and the next check-up date. Cancel a booking.
3. **Doctor's wording.** Anyone signed in can draft; only a doctor can approve. An approval names the
   exact text the doctor saw. Old versions are kept.
4. **Real calendar and scanner.** Google Calendar when its two settings are present. Prescription photos
   go to Gemini only when `SCAN_WITH_GEMINI=1`: a Gemini key alone must not start sending photos.
   A scan is always pending until staff approve it. The photo is not stored.
5. **Results page.** The PRD's measures, worked out from the call log. What cannot be measured by
   the computer is listed as needing a person, not given a number.

`DEMO_DATA=0` starts with no made-up patients, and with the placeholder wording **not approved**.

## Rules

- A half-configured or unreachable calendar never falls back to demo slots.
- A visit closes check-ups due up to 7 days after it, the same rule as a booking.
- Cancelling frees the slot, reopens the check-up the booking settled, and restores surgery approval.
- Existing `demo.db` files keep working.

## Known limits

- Someone could add a calendar event in the moment between our check and our write.
- The server still listens only on this computer. Putting it on a network needs HTTPS first.
