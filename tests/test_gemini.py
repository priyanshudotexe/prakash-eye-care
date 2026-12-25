"""How the agent uses Gemini, with canned replies instead of the real service."""
import asyncio
import json
import logging

import pytest
from google.adk.models import BaseLlm, LlmResponse
from google.genai import types

from app.understanding import Understander, Understanding, by_rules
from tests.conftest import NOW
from tests.test_calls import talk


class Canned(BaseLlm):
    model: str = "canned"
    reply: str = "{}"
    wait: float = 0
    seen: list = []

    async def generate_content_async(self, llm_request, stream=False):
        self.seen.append(json.loads(llm_request.contents[-1].parts[0].text))
        await asyncio.sleep(self.wait)
        if self.reply == "ERROR":
            raise RuntimeError("secret words")
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=self.reply)]))


def ask(text, state="opening", timeout=3, **model):
    canned = Canned(seen=[], **model)
    return asyncio.run(Understander(canned, timeout)(text, state, NOW.date())), canned.seen


def test_gemini_understands_what_the_rules_do_not():
    text = "मेरी माँ को साहब से मिलवाना था"
    assert ask(text, reply="ERROR")[0].intent == "unknown"
    found, seen = ask(text, reply='{"intent": "opd"}')
    assert found.intent == "opd"
    assert seen[0]["hospital_asked"] == "How can I help you today?" and seen[0]["weekday"] == "Monday"


@pytest.mark.parametrize("model", [{"reply": "ERROR"}, {"reply": "not json"}, {"reply": '{"hour": 99}'},
                                   {"reply": '{"date": "soon"}'}, {"wait": 5, "timeout": 0.1}])
def test_any_failure_falls_back_to_the_rules(model, caplog):
    with caplog.at_level(logging.WARNING):
        assert ask("appointment chahiye", **model)[0].intent == "opd"
    assert "secret words" not in caplog.text


@pytest.mark.parametrize("state", ["name", "verify"])
def test_names_and_identity_answers_never_reach_gemini(state):
    assert ask("मेरा नाम रतन देवी है", state, reply='{"intent": "opd"}') == (Understanding(answer=None), [])


def test_a_disputed_yes_is_not_a_yes():
    assert ask("नहीं भैया", "confirm", reply='{"answer": "yes"}')[0].answer is None


def test_past_dates_are_dropped():
    assert ask("कल", "choose", reply='{"date": "2020-01-01"}')[0].date is None


def test_red_flags_do_not_wait_for_gemini(tools):
    canned = Canned(seen=[], reply='{"symptom": null}')
    call, _ = talk(tools, "9111", "achanak dikhai nahi de raha", brain=Understander(canned))
    assert call.ended and canned.seen == []


def test_gemini_can_add_a_red_flag_the_rules_missed(tools):
    canned = Canned(seen=[], reply='{"symptom": "red_flag"}')
    call, _ = talk(tools, "9111", "आँख के सामने पर्दा सा आ गया", brain=Understander(canned))
    assert call.ended


@pytest.mark.parametrize("text,answer", [("हाँ, सही है।", "yes"), ("जी नहीं", "no"), ("haan ji", "yes")])
def test_plain_yes_and_no_do_not_need_gemini(text, answer):
    found, seen = ask(text, "confirm", reply='{"answer": null}')
    assert found.answer == answer and seen == []


@pytest.mark.parametrize("first", [{"reply": "ERROR"}, {"wait": 5}])
def test_second_model_answers_when_the_first_fails_or_is_slow(first):
    one, two = Canned(seen=[], **first), Canned(seen=[], reply='{"intent": "surgery"}')
    understand = Understander(one, second=two, hedge_secs=0.1)
    assert asyncio.run(understand("मोतिया बनवाना है", "opening", NOW.date())).intent == "surgery"
    assert len(one.seen) == len(two.seen) == 1


def test_second_model_is_not_asked_when_the_first_is_quick():
    one, two = Canned(seen=[], reply='{"intent": "opd"}'), Canned(seen=[])
    asyncio.run(Understander(one, second=two, hedge_secs=1)("साहब हैं", "opening", NOW.date()))
    assert two.seen == []


def test_rules_read_spoken_dates_and_ignore_lengths_of_time():
    assert by_rules("दो जनवरी को", NOW.date()).date == "2027-01-02"
    assert by_rules("3 से 4 घंटे लगेंगे", NOW.date()).hour is None


@pytest.mark.parametrize("text,answer", [("नहीं, सब ठीक है", "no"), ("सब ठीक है", "no"), ("ठीक है", "no"),
                                         ("हाँ है", "yes"), ("हाँ ठीक नहीं है", "yes"), ("आँख ठीक नहीं है", "yes"),
                                         ("ठीक नहीं है", "yes")])
def test_answers_to_the_eye_question(text, answer):
    assert by_rules(text, NOW.date(), "screen").answer == answer


def test_theek_hai_still_confirms_a_booking():
    assert by_rules("ठीक है", NOW.date(), "confirm").answer == "yes"
