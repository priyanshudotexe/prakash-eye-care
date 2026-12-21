# PRD v2: Voice AI Agent for Prakash Eye Care

26 December 2026. Replaces v1 of the same date.

## Summary

A Hindi voice agent that books OPD visits and cataract surgery, explains approved
prescriptions, calls patients who missed a follow-up or are due a glaucoma check,
and hands everything else to a person. Today every call goes to one person, the
head of operations.

The first version is a computer demo with made-up patients. Every outside service
is mocked. No real patient is called until the doctor has approved the scripts.

## What changed from v1

| Area | v1 | v2 |
|---|---|---|
| Availability | `doctor_calendar` table | Doctor's Google Calendar decides what is free |
| Surgery booking | Not handled | Handled, after a consultation |
| Follow-ups | Answers when asked | Also calls patients who are overdue |
| Prescriptions | Later | Scanned, checked by staff, then explained |
| Glaucoma checks | Later | Monthly outgoing-call list |
| Outgoing calls | Not in the pilot | In scope, with consent |
| Symptoms | Always a person | Red flags and post-surgery symptoms: a person. Others: offer a consultation and alert staff |

## Goals

1. Book OPD visits and surgeries without the head of operations.
2. Bring back patients who miss follow-ups or glaucoma checks.
3. Never leave a caller with a red-flag symptom waiting.
4. Work for elderly Hindi speakers on ordinary phones, with no keypad menus.

Non-goals: diagnosis, judging severity, suggesting medicines, changing doses, and
replacing the head of operations.

## Use cases

1. **OPD booking.** Says when the doctor is free as time ranges from the calendar's "OPD"
   blocks. The caller names a time, the agent reads it back, then saves it.
2. **Cataract surgery booking.** Offers slots inside "Cataract" blocks only to a
   verified patient whose doctor has marked surgery as advised. Everyone else is
   offered a consultation first.
3. **Follow-up date.** Tells a verified patient when their next check-up is due.
4. **Missed follow-ups.** A daily job lists patients whose follow-up date has passed
   without a visit or booking, and queues a call.
5. **Prescription explanation.** Reads the medicine, eye, dose, frequency and duration
   from a scan that staff have approved. Then asks whether there is still any trouble.
6. **Consultation nudge.** If an ordinary symptom continues, offers a consultation.
7. **Glaucoma checks.** A monthly job lists patients on the glaucoma list, or above the
   target age, who are due a check.
8. **Handover.** Forwards the call to the operator, or raises an alert and promises a
   callback when nobody is free.

## Safety rules

1. The agent opens by asking how it can help, then asks the red-flag question before
   acting on any request. Every sentence, on every kind of call, is screened.
2. A red flag, or any symptom after surgery, goes to a person at once.
3. The LLM only works out what the caller means. It never writes what the agent says.
4. Medical wording comes from versioned playbooks the doctor approved, or from
   prescription fields staff approved. Unapproved content cannot be spoken.
5. Questions about stopping, changing or missing medicine go to a person.
6. Two failed attempts to understand lead to a handover.
7. Every booking is read back before it is saved.
8. One switch sends every call to the head of operations and stops outgoing calls.

## Privacy

- Records are shared only when the number matches and the caller gives their village
  or year of birth. Otherwise the agent can still book an OPD visit.
- An outgoing call confirms who is speaking before saying why it is calling.
- Outgoing calls need recorded consent. "Do not call me" is saved and obeyed.

## Success measures

| Measure | Proposed target |
|---|---|
| Routine calls finished without a person | 60% or more |
| Red-flag and post-surgery symptom calls sent to a person | 100% |
| Unapproved medical statements | 0 |
| Bookings matching what the caller confirmed | 98% or more |
| Overdue follow-ups that end in a booking | Set after a baseline |

## Rollout

1. Computer demo, everything mocked (this version).
2. Doctor signs off the red-flag list and playbooks; real Google Calendar.
3. Dialect test: 30-50 consented calls through two or three speech-to-text options.
4. Shadow mode: the agent proposes, a person answers.
5. Live for incoming booking and follow-up calls.
6. Outgoing calls, then prescriptions, each with its own shadow period.

## Open questions

- [ ] Doctor's red-flag list, follow-up wording and callback time.
- [ ] Glaucoma target age and how often each group is checked.
- [ ] OPD and surgery slot lengths.
- [ ] Phone provider, and whether the hospital number can be forwarded.
- [ ] India's telecom rules for automated calls to patients (not checked yet).
- [ ] Consent wording and record retention under India's data protection law.
- [ ] Who receives handovers when the head of operations is away.
