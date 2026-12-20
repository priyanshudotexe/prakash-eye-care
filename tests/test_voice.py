"""Runs a real server and WebSocket with real voice detection; only Sarvam is faked."""
import asyncio
import contextlib
import json
import wave
from pathlib import Path

import pytest
import uvicorn
import websockets

from app.server import create_app
from tests.conftest import NOW
from tests.fake_speech import fake

SPEECH = wave.open(str(Path(__file__).parent / "speech.wav")).readframes(10**9)
FRAME = 640     # 20 ms


@contextlib.asynccontextmanager
async def serving(speech, silence_secs=9.0):
    server = uvicorn.Server(uvicorn.Config(create_app(":memory:", lambda: NOW, speech, silence_secs),
                                           port=0, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    yield server.servers[0].sockets[0].getsockname()[1]
    server.should_exit = True
    await task


class Phone:
    """A caller: sends microphone audio in real time and keeps what comes back."""

    def __init__(self, ws):
        self.ws, self.speech, self.messages, self.audio = ws, b"", [], 0

    async def microphone(self):
        while True:
            chunk, self.speech = self.speech[:FRAME], self.speech[FRAME:]
            await self.ws.send(chunk.ljust(FRAME, b"\0"))
            await asyncio.sleep(0.02)

    async def listen(self):
        async for m in self.ws:
            if isinstance(m, bytes):
                self.audio += len(m)
            else:
                self.messages.append(json.loads(m))

    def updates(self):
        return [m for m in self.messages if m["type"] == "update"]

    async def until(self, ready, secs=12):
        async with asyncio.timeout(secs):
            while not ready():
                await asyncio.sleep(0.02)


@contextlib.asynccontextmanager
async def dialled(port, query="phone=9111111111"):
    async with websockets.connect(f"ws://localhost:{port}/api/voice?{query}",
                                  origin=f"http://localhost:{port}") as ws:
        phone = Phone(ws)
        mic, ear = asyncio.create_task(phone.microphone()), asyncio.create_task(phone.listen())
        phone.ear = ear
        try:
            yield phone
        finally:
            mic.cancel()
            ear.cancel()
            await asyncio.gather(mic, ear, return_exceptions=True)


def test_spoken_booking_and_typing_mixed():
    async def go():
        speech = fake(["appointment chahiye", "नहीं"])
        async with serving(speech) as port, dialled(port) as p:
            await p.until(lambda: len(p.updates()) == 1 and p.audio > 0)
            for n in (2, 3):
                p.speech = SPEECH
                await p.until(lambda: len(p.updates()) == n)
            for line in ("11 baje", "राम", "haan", "bas"):
                n = len(p.updates())
                await p.ws.send(json.dumps({"say": line}))
                await p.until(lambda: len(p.updates()) == n + 1)
            assert p.updates()[-1]["outcome"] == "booked" and p.updates()[-1]["ended"]
            await asyncio.wait_for(p.ear, 8)       # server closes the line itself
            assert speech.tts.spoken == [u["reply"] for u in p.updates()]   # spoken word for word
    asyncio.run(go())


def test_red_flag_cuts_in_while_agent_speaks():
    async def go():
        async with serving(fake(["achanak dikhai nahi de raha"], seconds=8)) as port, dialled(port) as p:
            await p.until(lambda: p.audio > 0)
            p.speech = SPEECH
            await p.until(lambda: len(p.updates()) == 2)
            assert "clear" in [m["type"] for m in p.messages]
            assert p.updates()[-1]["outcome"] == "transferred"
    asyncio.run(go())


def test_agent_stops_as_soon_as_the_caller_speaks():
    async def go():
        async with serving(fake(["appointment"], seconds=8)) as port, dialled(port) as p:
            await p.until(lambda: p.audio > 0)
            p.speech = SPEECH[27200:]       # skip "Hello" and the pause after it
            began = asyncio.get_running_loop().time()
            await p.until(lambda: any(m["type"] == "clear" for m in p.messages))
            assert asyncio.get_running_loop().time() - began < 1    # the clip lasts over 3 seconds
            assert not any(m["type"] == "heard" for m in p.messages)
            await p.until(lambda: len(p.updates()) == 2)            # and the words still arrive
    asyncio.run(go())


def test_after_noise_the_agent_says_it_again():
    async def go():
        speech = fake([""], seconds=5)
        async with serving(speech) as port, dialled(port) as p:
            await p.until(lambda: p.audio > 0)
            p.speech = SPEECH
            await p.until(lambda: len(speech.tts.spoken) == 2)
            assert speech.tts.spoken[0] == speech.tts.spoken[1]
            assert len(p.updates()) == 1
    asyncio.run(go())


def test_silence_repeats_then_reaches_a_person():
    async def go():
        async with serving(fake([]), silence_secs=0.5) as port, dialled(port) as p:
            await p.until(lambda: len(p.updates()) == 3)
            assert p.updates()[1]["reply"].startswith("आवाज़ नहीं आई")
            assert p.updates()[2]["ended"]
    asyncio.run(go())


def test_speech_failure_reaches_a_person():
    async def go():
        async with serving(fake(["ERROR"])) as port, dialled(port) as p:
            await p.until(lambda: p.audio > 0)
            p.speech = SPEECH
            await p.until(lambda: len(p.updates()) == 2)
            assert p.updates()[-1]["outcome"] == "transferred"
    asyncio.run(go())


def test_other_websites_and_missing_key_are_refused(monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)

    async def go():
        async with serving(None) as port:
            with pytest.raises(websockets.InvalidStatus):
                await websockets.connect(f"ws://localhost:{port}/api/voice?phone=9111111111",
                                         origin="http://evil.example")
            async with dialled(port) as p:
                await p.until(lambda: p.messages)
                assert "Sarvam key" in p.messages[0]["message"]
    asyncio.run(go())
