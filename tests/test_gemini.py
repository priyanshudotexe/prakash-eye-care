"""How the agent uses Gemini, with canned replies instead of the real service."""
import asyncio
import json
import logging

import pytest
from google.adk.models import BaseLlm, LlmResponse
from google.genai import types

from app.understanding import Understander, Understanding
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
    assert ask("नहीं", "confirm", reply='{"answer": "yes"}')[0].answer is None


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
