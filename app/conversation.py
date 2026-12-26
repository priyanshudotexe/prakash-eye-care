"""One phone call. Plain code decides every step; the model only labels sentences."""
import logging
from datetime import date, datetime, time, timedelta
from uuid import uuid4

from . import playbooks, prescriptions, safety
from .calendar import MINUTES, SlotTaken
from .config import CALLBACK_MINUTES, IST, MAX_ATTEMPTS, POST_SURGERY_DAYS, VISIT_HOURS
from .speech import say_date, say_range, say_slot, say_time
from .tools import Tools
from .understanding import Understanding, relatives
from .words import NO, SURGERY, YES, normalise, words, wordset

INTRO = "नमस्ते, मैं प्रकाश आई केयर की कंप्यूटर सहायक हूँ। यह कॉल रिकॉर्ड होती है। "
SORRY, NO_SOUND = "माफ़ कीजिए, समझ नहीं आया। ", "आवाज़ नहीं आई। "
SCREEN_Q = "क्या अभी आपकी आँख में कोई तकलीफ़ है?"
OPENING_Q = "आज मैं आपकी कैसे सहायता कर सकती हूँ?"
MENU_Q = "बताइए, मैं क्या मदद कर सकती हूँ?"
MORE_Q = "क्या और कुछ मदद चाहिए?"
VERIFY_Q = "पहचान के लिए अपने गाँव का नाम या जन्म का साल बताइए।"
BOOK_Q = "क्या मैं अपॉइंटमेंट देख दूँ?"
NAME_Q = "मरीज़ का पूरा नाम बताइए।"
SURGERY_Q = "क्या पिछले कुछ महीनों में आपकी आँख का ऑपरेशन हुआ है?"
TIME_Q = "आप किस समय आना चाहेंगे?"
CLEAR_Q, ONE_CLEAR_Q = "क्या दवाइयाँ समझ में आ गईं?", "समझ में आया?"
VISIT_NOTE = f"अपॉइंटमेंट में {VISIT_HOURS} घंटे तक लग सकते हैं, इसलिए पूरा समय निकालकर आइए।"
BYE = "धन्यवाद। नमस्ते।"
NAME_FILLER = wordset("mera meri naam name hai ji main hoon hun patient ka मेरा मेरी नाम है जी मैं हूं मरीज का")
NOT_NAME = wordset("aur mein isme isko usko yeh woh kya to phir और में इसमें इसको उसको ये यह वो वह क्या तो फिर")


class Call:
    def __init__(self, tools: Tools, understand, phone: str, outbound: dict | None = None):
        self.id, self.tools, self.db = uuid4().hex[:12], tools, tools.db
        self.understand, self.phone, self.outbound = understand, phone, outbound
        self.state, self.ended, self.failures = "opening", False, 0
        self.patient = None         # set only after number + spoken detail match
        self.booking_for = None     # patient an outgoing call reached; no record access
        self.verify_failures, self.after_verify = 0, None
        self.wanted: Understanding | None = None
        self.kind, self.slots, self.slot, self.name = "OPD", [], None, None
        self.symptom_words, self.symptom_seen = "", False
        self.other = False          # calling for someone who is not the patient on record
        self.third = False          # the patient is not the one speaking
        self.not_patient = False    # caller said it is not about the patient on record
        self.same = False           # caller said it is about the patient on record
        self.medicines, self.medicine, self.unclear = [], None, 0
        self.last_reply = ""
        self.db.run("INSERT INTO call_log (id,direction,phone,started_at) VALUES (?,?,?,?)",
                    self.id, "out" if outbound else "in", phone, tools.clock().isoformat())

    # ---- entry points

    def start(self) -> str:
        if not self.db.flag("agent_on"):
            return self._say(self._switched_off())
        if self.outbound:
            self.booking_for = self.db.one("SELECT * FROM patients WHERE id=?",
                                           self.outbound["patient_id"])
            self.state = "right_person"
            return self._say("नमस्ते, मैं प्रकाश आई केयर की कंप्यूटर सहायक बोल रही हूँ। "
                             f"क्या मेरी बात {self.booking_for['name']} जी से हो रही है?")
        return self._say(INTRO + OPENING_Q)

    async def hear(self, text: str) -> str:
        if self.ended:
            return self.last_reply
        text = text.strip()[:500]
        self.db.append(self.id, "transcript", {"who": "caller", "text": text})
        try:
            reply = await self._reply(text)
        except Exception as error:
            if not isinstance(error, playbooks.NotApproved):
                logging.exception("call %s failed", self.id)
            reply = self._handover("agent problem", f"Agent could not continue. Caller said: {text}")
        return self._say(reply)

    def silence(self) -> str:
        """Voice only: no words were heard for a while."""
        if self.ended:
            return self.last_reply
        self.failures += 1
        if self.failures >= 2:
            return self._say(self._handover("no answer", "Caller went silent and may need a call back."))
        return self._say(NO_SOUND + self._question())

    def speech_failed(self) -> str:
        """Voice only: words may have been lost, so a person must take over."""
        if self.ended:
            return self.last_reply
        return self._say(self._handover("speech problem", "The speech service failed during the call."))

    # ---- order of checks: off switch, safety, person, then the current step

    async def _reply(self, text):
        if not self.db.flag("agent_on"):
            return self._switched_off()
        level = safety.screen(text)
        if level == "red_flag":     # does not wait for the model
            return self._red_flag(text)
        u = await self.understand(text, self.state, self.tools.clock().date())
        if u.symptom == "red_flag":
            return self._red_flag(text)
        moved = self._note_whom(u)
        if self.state == "ask_surgery":
            return self._ask_surgery(text, u)
        if self.state == "symptom_detail" and u.answer != "no":
            return self._symptom(text)
        if (level or u.symptom) and not self.symptom_seen:
            return self._symptom(text)
        if moved:
            return moved
        if u.intent == "person":
            return self._handover("asked for a person", f"Caller asked for a person: {text}")
        if u.intent == "medicine_question":
            return self._handover("medicine question", f"Question about medicine: {text}")
        if u.intent == "stop_calls":
            self.db.run("UPDATE patients SET do_not_call=1 WHERE phone=?", self.phone)
            return self._end("do_not_call", f"ठीक है, अब अस्पताल से ऐसी कॉल नहीं आएगी। {BYE}")
        if u.intent == "repeat":
            return self.last_reply
        reply = getattr(self, f"_{self.state}")(text, u)
        if reply is None:
            self.failures += 1
            if self.failures >= 2:
                return self._handover("not understood", f"Not understood twice. Last words: {text}")
            return SORRY + self._question()
        self.failures = 0
        return reply

    def _question(self) -> str:
        """The last reply without its introduction or apology, for asking again."""
        said = self.last_reply
        for opener in (SORRY, NO_SOUND, INTRO):
            said = said.removeprefix(opener)
        return said

    # ---- who the call is about

    def _note_whom(self, u):
        """Returns a reply only if the booking under way turns out to be for someone else."""
        if self.state == "whose" or not u.for_whom:
            return None
        before, new_request = self._person(), u.intent != "unknown"
        if u.for_whom == "self":
            self.other = self.third = self.not_patient = self.same = False
        else:
            self.third = True
            if new_request or not self.same:
                self.other, self.not_patient, self.same = True, False, False
        if new_request:
            self.name = None
        if before and self.other and self.state in ("choose", "confirm"):
            self.name = None
            if self.kind == "Cataract":     # surgery approval belongs to one patient
                return self._act(Understanding(intent="surgery"))
            if self.state == "confirm":
                return self._ask("name", NAME_Q)
        return None

    def _person(self) -> dict | None:
        """The patient on record this call is about, if there is one."""
        return None if self.other else self.patient or self.booking_for

    def _about(self, text) -> str:
        """Speaks about the patient, not to them, when someone else is calling. Our own wording only."""
        if self.third:
            for mine, theirs in (("आपकी", "मरीज़ की"), ("आपके", "मरीज़ के"), ("आपका", "मरीज़ का"),
                                 ("अपने गाँव", "मरीज़ के गाँव")):
                text = text.replace(mine, theirs)
        return text

    def _act(self, u):
        """A request that needs the record of a verified caller."""
        if self.other and self.not_patient:
            return self._not_on_record(u.intent)
        if self.other:
            self.after_verify, self.state = u, "whose"
            return f"क्या यह {self.patient['name']} जी के बारे में है?"
        return getattr(self, f"_do_{u.intent}")(u)

    def _whose(self, text, u):
        if u.answer == "yes":
            self.other, self.same = False, True
            return self._act(self.after_verify)
        if u.answer == "no":
            self.not_patient = True
            return self._act(self.after_verify)
        return None

    def _not_on_record(self, intent):
        if intent == "surgery":
            return self._consult_first()
        self.kind, self.state = "OPD", "offer_booking"
        return f"दूसरे मरीज़ का रिकॉर्ड मैं इस नंबर से नहीं बता सकती। {BOOK_Q}"

    # ---- symptoms

    def _red_flag(self, text):
        return self._handover("red flag", f"Possible red flag: {text}", "urgent", "red_flag_handover")

    def _symptom(self, text):
        self.symptom_words = text
        if set(words(text)) & SURGERY:
            return self._post_surgery(text)
        since = (self.tools.clock().date() - timedelta(days=POST_SURGERY_DAYS)).isoformat()
        if self.db.one("SELECT 1 FROM visits v JOIN patients p ON p.id=v.patient_id WHERE"
                       " p.phone=? AND v.type='surgery' AND v.date>=?", self.phone, since):
            # General wording: the caller has not been verified.
            return self._handover("symptom after surgery", "Number matches a recent surgery patient."
                                  f" Symptom: {text}", "urgent", "red_flag_handover")
        self.state = "ask_surgery"
        return self._about(SURGERY_Q)

    def _post_surgery(self, text):
        return self._handover("symptom after surgery", f"Symptom after surgery: {text}",
                              "urgent", "post_surgery_handover")

    def _ask_surgery(self, text, u):
        if u.answer != "no":    # yes, or unclear: be safe
            return self._post_surgery(f"{self.symptom_words} / {text}")
        nudge = playbooks.get(self.db, "consultation_nudge", self.id)
        self.tools.handover(self.id, self.phone, "symptom",
                            f"Symptom, no recent surgery: {self.symptom_words}", transfer=False)
        self.symptom_seen, self.state, self.kind = True, "offer_booking", "OPD"
        self.wanted = None
        return f"{nudge} {BOOK_Q}"

    def _symptom_detail(self, text, u):
        return self._menu_again()

    # ---- steps. Each returns the reply, or None if the answer was not understood.

    def _opening(self, text, u):
        """The caller says what they need; the eye question always comes before acting on it."""
        if u.intent == "goodbye":
            return self._end("completed", BYE)
        if u.intent == "unknown":
            return MENU_Q if u.answer == "yes" else None
        self.wanted, self.state = u, "screen"
        return f"ज़रूर। पहले बताइए, {self._about(SCREEN_Q)}"

    def _screen(self, text, u):
        if u.answer == "no":
            wanted, self.wanted = (u if u.intent not in ("unknown", "goodbye") else self.wanted), None
            if self.outbound and self.db.one("SELECT 1 FROM outbound_calls WHERE id=? AND"
                                             " status='calling'", self.outbound["id"]):
                self.state = "offer_booking"
                why = ("आपकी आँख की जाँच का दिन निकल गया है।" if self.outbound["reason"] == "follow_up"
                       else "आपकी आँख की नियमित जाँच का समय हो गया है।")
                return f"{why} {BOOK_Q}"
            if wanted:
                return self._route(wanted)
            return self._menu_again()
        if u.intent not in ("unknown", "goodbye") and not self.wanted:
            self.wanted = u
            return f"ज़रूर। पहले बताइए, {self._about(SCREEN_Q)}"
        if u.answer == "yes":
            if self.symptom_seen:
                self.state = "offer_booking"
                return BOOK_Q
            self.state = "symptom_detail"
            return "क्या तकलीफ़ है, बताइए।"
        return None

    def _menu_again(self):
        self.state = "menu"
        return MENU_Q

    def _menu(self, text, u):
        if u.intent == "goodbye" or (u.answer == "no" and u.intent == "unknown"):
            return self._end("completed", BYE)
        if u.intent == "unknown":
            return MENU_Q if u.answer == "yes" else None
        if u.for_whom == "other":       # a different patient, so ask about their eye too
            self.symptom_seen, self.wanted, self.state = False, u, "screen"
            return f"ज़रूर। पहले बताइए, {self._about(SCREEN_Q)}"
        return self._route(u)

    def _route(self, u):
        self._log_intent(u.intent)
        if u.intent == "opd":
            self.kind = "OPD"
            return self._offer(u)
        if self.patient:
            return self._act(u)
        if self.verify_failures >= 2:
            return self._unverified(u.intent)
        self.after_verify, self.state = u, "verify"
        return self._about(VERIFY_Q)

    def _verify(self, text, u):
        self._log_tool("verify_caller")
        self.patient = self.tools.verify_caller(self.phone, text)
        if self.patient:
            self.db.run("UPDATE call_log SET patient_id=? WHERE id=?", self.patient["id"], self.id)
            return self._act(self.after_verify)
        self.verify_failures += 1
        if self.verify_failures >= 2:
            return self._unverified(self.after_verify.intent)
        return f"माफ़ कीजिए, यह जानकारी नहीं मिली। {self._about(VERIFY_Q)}"

    def _unverified(self, intent):
        if intent == "surgery":
            return self._consult_first()
        self.kind, self.state = "OPD", "offer_booking"
        return f"पहचान पक्की नहीं हुई, इसलिए मैं रिकॉर्ड की जानकारी नहीं दे सकती। {BOOK_Q}"

    def _do_surgery(self, u):
        if not self.patient["surgery_advised"]:
            return self._consult_first()
        self.kind = "Cataract"
        return self._offer(u)

    def _consult_first(self):
        self.kind, self.state = "OPD", "offer_booking"
        return f"{playbooks.get(self.db, 'surgery_needs_consultation', self.id)} {BOOK_Q}"

    def _do_follow_up(self, u):
        self._log_tool("get_followup")
        due, today = self.tools.get_followup(self.patient["id"]), self.tools.clock().date()
        booked = self.db.one("SELECT * FROM appointments WHERE patient_id=? AND status='booked' AND"
                             " type='OPD' AND start>=? ORDER BY start LIMIT 1", self.patient["id"],
                             self.tools.clock().isoformat())
        if booked:
            self.state = "menu"
            return self._about("आपका") + f" अपॉइंटमेंट {say_slot(datetime.fromisoformat(booked['start']))} का है। {MORE_Q}"
        self.kind, self.state = "OPD", "offer_booking"
        if not due:
            return self._about("आपकी") + f" अगली जाँच की तारीख़ दर्ज नहीं है। {BOOK_Q}"
        day = date.fromisoformat(due["due_date"])
        if day >= today:
            self.wanted = Understanding(date=day.isoformat())
            return self._about("आपकी") + f" अगली जाँच {say_date(day)} को होनी है। {BOOK_Q}"
        return self._about("आपकी") + f" जाँच {say_date(day)} को होनी थी। {BOOK_Q}"

    def _do_prescription(self, u):
        self._log_tool("get_prescription")
        found = self.tools.get_prescription(self.patient["id"])
        if not found:
            return self._handover("prescription not ready", "Caller wants a prescription explained;"
                                  " there is no approved scan.")
        self.medicines, self.medicine, self.unclear = prescriptions.explain_each(found), None, 0
        self.state = "medicines"
        return f"{self._about(prescriptions.explain(found))} {CLEAR_Q}"

    def _medicines(self, text, u):
        """If the list was not clear, reads one medicine at a time; then a person helps."""
        if u.intent not in ("unknown", "prescription", "goodbye"):      # a new request
            self.state, self.wanted = "screen", u
            return self._about(SCREEN_Q)
        if u.answer == "yes" or u.intent == "goodbye":
            if self.medicine is None or self.medicine + 1 == len(self.medicines):
                self.state, self.wanted = "screen", None
                return self._about(SCREEN_Q)
            self.medicine, self.unclear = self.medicine + 1, 0
        elif u.answer == "no" or u.intent == "prescription":
            if self.medicine is None:
                self.medicine = 0
            else:
                self.unclear += 1
                if self.unclear >= 2:
                    return self._handover("medicine not understood", "Caller did not understand this"
                                          f" after three readings: {self.medicines[self.medicine]}")
        else:
            return None
        return f"{self.medicines[self.medicine]} {ONE_CLEAR_Q}"

    def _offer_booking(self, text, u):
        timed = u.date or u.part or u.any_time or u.hour is not None
        if u.answer == "no" and not timed:
            if self.outbound:
                self._outbound_status("declined")
            if self.symptom_seen:
                return self._end("callback", "ठीक है। मैंने अस्पताल को बता दिया है, "
                                 f"वहाँ से आपको कॉल आएगी। {BYE}")
            self.state = "menu"
            return f"ठीक है। {MORE_Q}"
        if u.answer == "yes" or timed or u.intent == "opd":
            if not timed and self.wanted:
                u, self.wanted = self.wanted, None
            return self._offer(u)
        return self._route(u) if u.intent not in ("unknown", "goodbye") else None

    def _offer(self, u):
        """Says when the doctor is free on one day, as ranges. A named time goes to read-back."""
        self._log_tool("get_availability")
        after = datetime.combine(date.fromisoformat(u.date), time(), IST) if u.date else None
        free = self.tools.get_availability(self.kind, after, limit=5000)
        if not free:
            return self._handover("no free slots", f"No free {self.kind} slots to offer.")
        fits = [s for s in free if self._in_part(s, u.part) and (u.hour is None or s.hour == u.hour)
                and (not u.date or s.date().isoformat() == u.date)]
        self.state, prefix = "choose", ""
        if not fits:
            same_day = [s for s in free if s.date().isoformat() == u.date]
            fits = same_day or free
            prefix = "उस समय जगह ख़ाली नहीं है। " if same_day or not u.date else "उस दिन जगह ख़ाली नहीं है। "
        day = fits[0].date()
        self.slots = [s for s in free if s.date() == day]
        if u.hour is not None and not prefix:
            return self._nearest(u)
        listed = [s for s in fits if s.date() == day]
        who = "ऑपरेशन के लिए" if self.kind == "Cataract" else "डॉक्टर से मिलने के लिए"
        return f"{prefix}{who} {say_date(day)} को {self._ranges(listed)} समय ख़ाली है। {TIME_Q}"

    @staticmethod
    def _in_part(slot, part):
        return part is None or (slot.hour < 13) == (part == "morning")

    def _ranges(self, slots) -> str:
        """Joins free slots, ignoring gaps under an hour so the sentence stays short."""
        length, ranges = timedelta(minutes=MINUTES[self.kind]), []
        for slot in slots:
            if ranges and slot - ranges[-1][1] < timedelta(hours=1):
                ranges[-1][1] = slot + length
            else:
                ranges.append([slot, slot + length])
        return " और ".join(say_range(*r) for r in ranges)

    def _nearest(self, u):
        """The free slot closest to the time the caller named, on the day being discussed."""
        wanted = datetime.combine(self.slots[0].date(), time(u.hour, u.minute or 0), IST)
        slot = min(self.slots, key=lambda s: abs(s - wanted))
        gap = abs(slot - wanted)
        if gap > timedelta(hours=1):
            return (f"उस समय जगह ख़ाली नहीं है। {say_date(slot.date())} को {self._ranges(self.slots)} "
                    f"समय ख़ाली है। {TIME_Q}")
        near = f"ठीक उस समय जगह नहीं है, सबसे पास {say_time(slot)} का समय है। "
        return (near if gap else "") + self._chosen(slot)

    def _choose(self, text, u):
        if u.date and u.date != self.slots[0].date().isoformat():
            return self._offer(u)
        if u.hour is not None:
            return self._nearest(u)
        fits = [s for s in self.slots if self._in_part(s, u.part)]
        if u.part or u.any_time:
            return self._chosen(fits[0]) if fits else self._offer(u)
        if u.answer == "no" or "din" in words(text) or "दिन" in words(text):
            return "ठीक है। आपको कौन सा दिन या समय चाहिए?"
        if u.date:
            return self._offer(u)
        if u.answer == "yes" and len(self.slots) == 1:
            return self._chosen(self.slots[0])
        return None

    def _chosen(self, slot):
        self.slot = slot
        person = self._person()
        self.name = person["name"] if person else self.name
        return self._read_back() if self.name else self._ask("name", NAME_Q)

    def _ask(self, state, question):
        self.state = state
        return question

    def _name(self, text, u):
        if u.date or u.hour is not None:    # changing the time instead of giving a name
            self.state = "choose"
            return self._choose(text, u)
        said = text.replace("।", " ").replace(".", " ").split()
        kin = relatives([normalise(w.strip(",?!")) for w in said])
        kept = [w for i, w in enumerate(said) if i not in kin and normalise(w.strip(",?!")) not in NAME_FILLER | YES | NO]
        if not 1 <= len(kept) <= 5 or any(c.isdigit() for c in text) or u.intent != "unknown":
            return None
        plain = [normalise(w) for w in kept]
        if set(plain) & NOT_NAME or len(set(plain)) < len(plain):   # stray talk, not a name
            return None
        self.name = " ".join(kept).strip(",?! ")
        return self._read_back()

    def _read_back(self):
        self.state = "confirm"
        what = "मोतियाबिंद ऑपरेशन" if self.kind == "Cataract" else "डॉक्टर से मिलने का समय"
        who = f"मरीज़ {self.name}" if self.third else f"{self.name} जी"
        return f"{who}, {what}: {say_slot(self.slot)}। सही है?"

    def _confirm(self, text, u):
        if u.date or u.part or u.hour is not None:
            same = ((not u.date or u.date == self.slot.date().isoformat())
                    and (u.hour is None or (u.hour, u.minute or 0) == (self.slot.hour, self.slot.minute))
                    and self._in_part(self.slot, u.part))
            if not same or u.answer == "no":
                self.state = "choose"
                return self._choose(text, u)
        if u.answer == "no":
            if set(words(text)) & wordset("naam name नाम") and not self._person():
                self.name = None
                return self._ask("name", NAME_Q)
            return self._ask("choose", "ठीक है, बुक नहीं किया। आपको कौन सा दिन या समय चाहिए?")
        if set(words(text)) & wordset("naam name नाम") and not self._person():
            return self._name(text, u)      # correcting the name
        if u.answer != "yes":
            return None
        if not self.name:
            return self._ask("name", NAME_Q)
        person = self._person()
        self._log_tool("book_appointment")
        try:
            self.tools.book(self.kind, self.slot, self.name, self.phone, person and person["id"])
        except SlotTaken:
            return f"माफ़ कीजिए, वह समय अभी भर गया। {self._offer(Understanding(date=self.slot.date().isoformat()))}"
        self.db.run("UPDATE call_log SET outcome='booked' WHERE id=?", self.id)
        if self.outbound and person:
            self._outbound_status("booked")
        extra = ""
        if self.kind == "Cataract":
            self.patient["surgery_advised"] = 0
        elif person and self.patient and self.db.one("SELECT 1 FROM visits WHERE patient_id=? AND"
                                          " type='surgery'", self.patient["id"]):
            extra = playbooks.get(self.db, "post_cataract_follow_up", self.id) + " "
        self.state, self.name = "menu", None    # the next booking may be for someone else
        return f"बुक हो गया: {say_slot(self.slot)}। {VISIT_NOTE} {extra}{MORE_Q}"

    def _right_person(self, text, u):
        if u.answer == "yes":
            self.state = "screen"
            return self._about(SCREEN_Q)
        if u.answer == "no":
            return self._end("wrong_person", f"माफ़ कीजिए, हम बाद में कॉल करेंगे। {BYE}")
        return None

    # ---- ending and logging

    def _handover(self, reason, summary, urgency="normal", topic=None):
        """Never fails for lack of approved wording: reaching a person matters more."""
        said = ""
        if topic:
            try:
                said = playbooks.get(self.db, topic, self.id) + " "
            except playbooks.NotApproved:
                pass
        who = self._person()
        if self.third:
            summary = f"(Someone is calling for the patient) {summary}"
        self._log_tool("handover")
        live = self.tools.handover(self.id, self.phone, reason,
                                   f"{who['name']}: {summary}" if who else summary, urgency)
        if self.outbound:
            self._outbound_status("handed_over", only_open=True)
        if live:
            return self._end("transferred", f"{said}मैं अभी आपको अस्पताल के व्यक्ति से जोड़ रही हूँ।")
        return self._end("callback", f"{said}अभी सब व्यस्त हैं। अस्पताल से {CALLBACK_MINUTES} मिनट में "
                                     "आपको कॉल आएगी।")

    def _switched_off(self):
        self._log_tool("handover")
        self.tools.handover(self.id, self.phone, "agent switched off", "Call sent straight through.",
                            force=True)
        if self.outbound:
            self._outbound_status("handed_over", only_open=True)
        return self._end("transferred", "मैं अभी आपको अस्पताल के व्यक्ति से जोड़ रही हूँ।")

    def _end(self, outcome, reply):
        self.ended = True
        keep_booked = outcome == "completed"
        self.db.run("UPDATE call_log SET outcome=? WHERE id=?" +
                    (" AND outcome!='booked'" if keep_booked else ""), outcome, self.id)
        if self.outbound and outcome in ("wrong_person", "do_not_call"):
            self._outbound_status("retry" if outcome == "wrong_person" else "do_not_call")
        return reply

    def hang_up(self):
        if not self.ended:
            self._end("completed" if self.state == "menu" else "dropped", self.last_reply)
            if self.outbound:
                self._outbound_status("retry", only_open=True)

    def _outbound_status(self, status, only_open=False):
        if status == "retry" and self.outbound["attempts"] + 1 >= MAX_ATTEMPTS:
            status = "gave_up"      # the row was read before this attempt was counted
        self.db.run("UPDATE outbound_calls SET status=? WHERE id=?" +
                    (" AND status='calling'" if only_open else ""), status, self.outbound["id"])

    def _say(self, reply):
        self.last_reply = reply
        self.db.append(self.id, "transcript", {"who": "agent", "text": reply})
        return reply

    def _log_tool(self, name):
        self.db.append(self.id, "tools", name)

    def _log_intent(self, intent):
        self.db.run("UPDATE call_log SET intent=COALESCE(intent, ?) WHERE id=?", intent, self.id)
